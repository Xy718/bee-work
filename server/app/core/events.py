from __future__ import annotations

import asyncio
import json
from collections import defaultdict
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any


@dataclass
class WorkspaceEvent:
    event: str
    data: dict[str, Any]
    workspace_id: str | None = None
    timestamp: str = field(default_factory=lambda: datetime.now(UTC).isoformat())

    def to_sse(self) -> str:
        payload = {
            "event": self.event,
            "workspace_id": self.workspace_id,
            "timestamp": self.timestamp,
            "data": self.data,
        }
        return f"event: {self.event}\ndata: {json.dumps(payload, ensure_ascii=False)}\n\n"


class EventBus:
    """进程内异步事件总线，用于向 SSE 订阅者实时推送工作区与设备状态。"""

    def __init__(self) -> None:
        self._workspace_subs: dict[str, set[asyncio.Queue[WorkspaceEvent]]] = defaultdict(set)
        self._global_subs: set[asyncio.Queue[WorkspaceEvent]] = set()
        self._lock = asyncio.Lock()

    async def subscribe_workspace(self, workspace_id: str) -> asyncio.Queue[WorkspaceEvent]:
        queue: asyncio.Queue[WorkspaceEvent] = asyncio.Queue(maxsize=256)
        async with self._lock:
            self._workspace_subs[workspace_id].add(queue)
        return queue

    async def unsubscribe_workspace(self, workspace_id: str, queue: asyncio.Queue[WorkspaceEvent]) -> None:
        async with self._lock:
            subs = self._workspace_subs.get(workspace_id)
            if subs and queue in subs:
                subs.discard(queue)
            if subs is not None and len(subs) == 0:
                self._workspace_subs.pop(workspace_id, None)

    async def subscribe_global(self) -> asyncio.Queue[WorkspaceEvent]:
        queue: asyncio.Queue[WorkspaceEvent] = asyncio.Queue(maxsize=256)
        async with self._lock:
            self._global_subs.add(queue)
        return queue

    async def unsubscribe_global(self, queue: asyncio.Queue[WorkspaceEvent]) -> None:
        async with self._lock:
            self._global_subs.discard(queue)

    async def publish(self, event: str, data: dict[str, Any], workspace_id: str | None = None) -> None:
        msg = WorkspaceEvent(event=event, data=data, workspace_id=workspace_id)
        async with self._lock:
            targets = list(self._global_subs)
            if workspace_id:
                targets.extend(self._workspace_subs.get(workspace_id, ()))
        for queue in targets:
            if queue.full():
                try:
                    queue.get_nowait()
                except asyncio.QueueEmpty:
                    pass
            try:
                queue.put_nowait(msg)
            except asyncio.QueueFull:
                pass


event_bus = EventBus()
