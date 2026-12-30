from __future__ import annotations

import asyncio
import json
import logging
from datetime import UTC, datetime

from fastapi import APIRouter, WebSocket, WebSocketDisconnect
from sqlalchemy import select

from app.bridge_hub.hub import bridge_hub
from app.core.auth import hash_bridge_token
from app.core.database import get_session_factory
from app.core.events import event_bus
from app.models.device import BridgeDevice
from app.services.orchestrator import orchestrator
from app.services.session_watch_service import sync_device_watched_sessions

logger = logging.getLogger(__name__)
router = APIRouter(tags=["bridge"])


def _extract_ws_token(ws: WebSocket) -> str:
    auth = ws.headers.get("authorization") or ""
    if auth.lower().startswith("bearer "):
        return auth[7:].strip()
    return (ws.query_params.get("token") or "").strip()


async def _dispatch_corridor_call(device_id: str, msg: dict) -> None:
    req_id = str(msg.get("request_id") or "")
    try:
        res = await orchestrator.handle_corridor_mcp_call(device_id, msg)
    except Exception as exc:
        logger.exception("Corridor MCP call failed for device %s", device_id)
        res = {"ok": False, "error": str(exc)}
    await bridge_hub.send_json(
        device_id,
        {"type": "corridor.call_result", "request_id": req_id, **res},
    )


@router.websocket("/bridge/ws")
async def bridge_websocket(websocket: WebSocket):
    raw_token = _extract_ws_token(websocket)
    if not raw_token:
        await websocket.close(code=4001, reason="Missing bridge token")
        return

    token_hash = hash_bridge_token(raw_token)
    factory = get_session_factory()
    async with factory() as db:
        stmt = select(BridgeDevice).where(
            BridgeDevice.token_hash == token_hash,
            BridgeDevice.deleted_at.is_(None),
        )
        device = (await db.execute(stmt)).scalar_one_or_none()
        if not device:
            await websocket.close(code=4003, reason="Invalid bridge token")
            return
        device_id = device.id
        device_name = device.name

    await websocket.accept()
    conn = await bridge_hub.register(device_id, websocket)
    logger.info("Bridge connected: device=%s (%s)", device_name, device_id)

    try:
        while True:
            raw = await websocket.receive_text()
            msg = json.loads(raw)
            msg_type = str(msg.get("type") or "")

            if msg_type == "bridge.hello":
                async with factory() as db:
                    dev = (
                        await db.execute(
                            select(BridgeDevice).where(BridgeDevice.id == device_id, BridgeDevice.deleted_at.is_(None))
                        )
                    ).scalar_one_or_none()
                    if dev:
                        dev.hostname = str(msg.get("hostname") or dev.hostname)
                        dev.os_type = str(msg.get("os_type") or dev.os_type)
                        dev.arch = str(msg.get("arch") or dev.arch)
                        dev.bridge_version = str(msg.get("bridge_version") or dev.bridge_version)
                        dev.allowed_roots = list(msg.get("allowed_roots") or [])
                        dev.providers_report = list(msg.get("providers") or [])
                        dev.status = "online"
                        dev.last_seen_at = datetime.now(UTC)
                        await db.commit()
                    await sync_device_watched_sessions(db, device_id)
                await event_bus.publish(
                    "device.updated",
                    {"device_id": device_id, "status": "online", "providers": msg.get("providers") or []},
                )

            elif msg_type == "bridge.heartbeat":
                async with factory() as db:
                    dev = (
                        await db.execute(
                            select(BridgeDevice).where(BridgeDevice.id == device_id, BridgeDevice.deleted_at.is_(None))
                        )
                    ).scalar_one_or_none()
                    if dev:
                        dev.status = "online"
                        dev.last_seen_at = datetime.now(UTC)
                        await db.commit()

            elif msg_type == "turn.event":
                await bridge_hub.dispatch_turn_event(msg)

            elif msg_type == "session.external_turn":
                asyncio.create_task(orchestrator.handle_external_session_turn(device_id, msg))

            elif msg_type == "corridor.call":
                asyncio.create_task(_dispatch_corridor_call(device_id, msg))

            elif msg_type in ("fs.response", "skill.sync_result", "session.list_result", "skill.list_result"):
                bridge_hub.resolve_rpc(msg)

    except WebSocketDisconnect:
        pass
    except Exception as exc:
        logger.warning("Bridge ws error for %s: %s", device_id, exc)
    finally:
        removed = await bridge_hub.unregister(device_id, conn)
        if removed:
            async with factory() as db:
                dev = (
                    await db.execute(
                        select(BridgeDevice).where(BridgeDevice.id == device_id, BridgeDevice.deleted_at.is_(None))
                    )
                ).scalar_one_or_none()
                if dev:
                    dev.status = "offline"
                    await db.commit()
            await event_bus.publish("device.updated", {"device_id": device_id, "status": "offline"})
            logger.info("Bridge disconnected: device=%s (%s)", device_name, device_id)
