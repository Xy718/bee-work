from __future__ import annotations

import asyncio
import importlib.util
from collections.abc import AsyncIterator

from bee_bridge.drivers.base import CapabilityDescriptor, DriverProbeResult, TurnRequest, TurnStreamEvent


class SdkHostDriver:
    """通用进程内 Python SDK 驱动（如可选安装的 google.antigravity SDK）。"""

    driver_kind = "sdk_host"

    def __init__(
        self,
        *,
        driver_id: str,
        module_name: str,
        models: list[str] | None = None,
    ) -> None:
        self.driver_id = driver_id
        self._module_name = module_name
        self._models = models or []
        self._capabilities = CapabilityDescriptor(
            supports_streaming=True,
            supports_session_resume=True,
            supports_cancel=True,
            supports_thoughts=True,
            supports_tool_calls=True,
            supports_skill_sync=True,
            supports_usage_metrics=False,
        )

    async def probe(self) -> DriverProbeResult:
        try:
            spec = importlib.util.find_spec(self._module_name)
        except (ModuleNotFoundError, ValueError):
            spec = None
        if spec is None:
            return DriverProbeResult(
                driver_id=self.driver_id,
                driver_kind=self.driver_kind,
                available=False,
                status="not_installed",
                detail=f"Python module '{self._module_name}' not installed",
                models=list(self._models),
                capabilities=self._capabilities,
            )
        return DriverProbeResult(
            driver_id=self.driver_id,
            driver_kind=self.driver_kind,
            available=True,
            status="ready",
            detail=f"Python SDK '{self._module_name}' available",
            models=list(self._models),
            capabilities=self._capabilities,
        )

    async def run_turn(
        self,
        request: TurnRequest,
        cancel_event: asyncio.Event,
    ) -> AsyncIterator[TurnStreamEvent]:
        if self._module_name != "google.antigravity":
            yield TurnStreamEvent(type="error", content=f"Unsupported SDK module: {self._module_name}")
            return
        try:
            from google.antigravity import Agent, CapabilitiesConfig, LocalAgentConfig
        except ImportError as exc:
            yield TurnStreamEvent(type="error", content=f"SDK import failed: {exc}")
            return

        yield TurnStreamEvent(type="state", data={"state": "thinking"})
        cfg = LocalAgentConfig(
            system_instructions=request.system_prompt or None,
            capabilities=CapabilitiesConfig(),
        )
        async with Agent(cfg) as agent:
            response = await agent.chat(request.prompt)
            async for token in response:
                if cancel_event.is_set():
                    yield TurnStreamEvent(type="error", content="Turn cancelled")
                    return
                yield TurnStreamEvent(type="text_delta", content=str(token))
        yield TurnStreamEvent(type="done")
