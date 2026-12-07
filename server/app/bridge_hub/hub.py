from __future__ import annotations

import asyncio
import json
import logging
import uuid
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any

from fastapi import WebSocket

logger = logging.getLogger(__name__)


@dataclass
class BridgeConnection:
    device_id: str
    websocket: WebSocket
    connected_at: datetime = field(default_factory=lambda: datetime.now(UTC))
    send_lock: asyncio.Lock = field(default_factory=asyncio.Lock)


class BridgeHub:
    """管理所有在线个人电脑 Bridge 连接、RPC 请求匹配与流式 turn 事件分发。"""

    def __init__(self) -> None:
        self._connections: dict[str, BridgeConnection] = {}
        self._pending_rpc: dict[str, asyncio.Future[dict[str, Any]]] = {}
        self._turn_queues: dict[str, asyncio.Queue[dict[str, Any]]] = {}
        self._lock = asyncio.Lock()

    async def register(self, device_id: str, websocket: WebSocket) -> BridgeConnection:
        conn = BridgeConnection(device_id=device_id, websocket=websocket)
        async with self._lock:
            old = self._connections.get(device_id)
            self._connections[device_id] = conn
        if old is not None and old.websocket is not websocket:
            try:
                await old.websocket.close(code=1000, reason="Replaced by newer bridge connection")
            except Exception:
                pass
        return conn

    async def unregister(self, device_id: str, conn: BridgeConnection) -> bool:
        async with self._lock:
            current = self._connections.get(device_id)
            if current is conn:
                self._connections.pop(device_id, None)
                return True
        return False

    def is_online(self, device_id: str) -> bool:
        return device_id in self._connections

    def online_device_ids(self) -> list[str]:
        return list(self._connections.keys())

    async def send_json(self, device_id: str, payload: dict[str, Any]) -> bool:
        conn = self._connections.get(device_id)
        if not conn:
            return False
        raw = json.dumps(payload, ensure_ascii=False)
        async with conn.send_lock:
            try:
                await conn.websocket.send_text(raw)
                return True
            except Exception:
                return False

    def open_turn_stream(self, turn_id: str) -> asyncio.Queue[dict[str, Any]]:
        q: asyncio.Queue[dict[str, Any]] = asyncio.Queue(maxsize=512)
        self._turn_queues[turn_id] = q
        return q

    def close_turn_stream(self, turn_id: str) -> None:
        self._turn_queues.pop(turn_id, None)

    async def dispatch_turn_event(self, payload: dict[str, Any]) -> None:
        turn_id = str(payload.get("turn_id") or "")
        q = self._turn_queues.get(turn_id)
        if q is not None:
            await q.put(payload)

    async def call_rpc(self, device_id: str, msg_type: str, payload: dict[str, Any], timeout: float = 15.0) -> dict[str, Any]:
        req_id = str(uuid.uuid4())
        loop = asyncio.get_running_loop()
        fut: asyncio.Future[dict[str, Any]] = loop.create_future()
        self._pending_rpc[req_id] = fut

        ok = await self.send_json(device_id, {"type": msg_type, "request_id": req_id, **payload})
        if not ok:
            self._pending_rpc.pop(req_id, None)
            raise RuntimeError("Bridge device is offline")

        try:
            return await asyncio.wait_for(fut, timeout=timeout)
        finally:
            self._pending_rpc.pop(req_id, None)

    def resolve_rpc(self, payload: dict[str, Any]) -> None:
        req_id = str(payload.get("request_id") or "")
        fut = self._pending_rpc.get(req_id)
        if fut and not fut.done():
            fut.set_result(payload)


bridge_hub = BridgeHub()
