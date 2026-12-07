from __future__ import annotations

import asyncio
from collections.abc import AsyncIterator
from dataclasses import dataclass, field

import httpx

from bee_bridge.drivers.base import CapabilityDescriptor, DriverProbeResult, TurnRequest, TurnStreamEvent


@dataclass
class RegisteredExternalWorker:
    worker_id: str
    provider_id: str
    callback_url: str
    models: list[str] = field(default_factory=list)
    capabilities: CapabilityDescriptor = field(default_factory=CapabilityDescriptor)


class ExternalWorkerRegistry:
    """允许外部桌面自动化、浏览器桥接器或自定义脚本动态注册接入。"""

    def __init__(self) -> None:
        self._workers: dict[str, RegisteredExternalWorker] = {}

    def register(self, worker: RegisteredExternalWorker) -> None:
        self._workers[worker.worker_id] = worker

    def unregister(self, worker_id: str) -> None:
        self._workers.pop(worker_id, None)

    def get_for_provider(self, provider_id: str) -> list[RegisteredExternalWorker]:
        return [w for w in self._workers.values() if w.provider_id == provider_id]


external_worker_registry = ExternalWorkerRegistry()


class ExternalWorkerDriver:
    driver_kind = "external_worker"

    def __init__(self, *, driver_id: str, provider_id: str) -> None:
        self.driver_id = driver_id
        self._provider_id = provider_id

    async def probe(self) -> DriverProbeResult:
        workers = external_worker_registry.get_for_provider(self._provider_id)
        if not workers:
            return DriverProbeResult(
                driver_id=self.driver_id,
                driver_kind=self.driver_kind,
                available=False,
                status="not_installed",
                detail="No external worker registered",
            )
        w = workers[0]
        return DriverProbeResult(
            driver_id=self.driver_id,
            driver_kind=self.driver_kind,
            available=True,
            status="ready",
            detail=f"External worker '{w.worker_id}' at {w.callback_url}",
            models=list(w.models),
            capabilities=w.capabilities,
        )

    async def run_turn(
        self,
        request: TurnRequest,
        cancel_event: asyncio.Event,
    ) -> AsyncIterator[TurnStreamEvent]:
        workers = external_worker_registry.get_for_provider(self._provider_id)
        if not workers:
            yield TurnStreamEvent(type="error", content="No external worker available")
            return
        w = workers[0]
        yield TurnStreamEvent(type="state", data={"state": "thinking"})
        try:
            async with httpx.AsyncClient(timeout=180.0) as client:
                resp = await client.post(
                    w.callback_url,
                    json={
                        "turn_id": request.turn_id,
                        "prompt": request.prompt,
                        "system_prompt": request.system_prompt,
                        "model": request.model,
                        "working_dir": request.working_dir,
                        "session_id": request.external_session_id,
                    },
                )
                resp.raise_for_status()
                body = resp.json()
        except Exception as exc:
            yield TurnStreamEvent(type="error", content=str(exc))
            return

        if cancel_event.is_set():
            yield TurnStreamEvent(type="error", content="Turn cancelled")
            return
        if body.get("session_id"):
            yield TurnStreamEvent(type="session_ref", content=str(body["session_id"]))
        if body.get("text"):
            yield TurnStreamEvent(type="text_delta", content=str(body["text"]))
        yield TurnStreamEvent(type="done")
