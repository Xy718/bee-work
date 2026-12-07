from __future__ import annotations

import asyncio
import os
from collections.abc import AsyncIterator
from pathlib import Path

import httpx

from bee_bridge.config import BridgeConfig
from bee_bridge.drivers.base import CapabilityDescriptor, DriverProbeResult, TurnRequest, TurnStreamEvent


class LocalRpcDriver:
    """通用本地 RPC / 桌面应用本地服务驱动（支持 HTTP+JSON / Connect 等本地端点）。"""

    driver_kind = "local_rpc"

    def __init__(
        self,
        *,
        driver_id: str,
        endpoint_env_var: str = "",
        config_endpoint_key: str = "",
        desktop_app_paths: list[str] | None = None,
        models: list[str] | None = None,
        config: BridgeConfig,
    ) -> None:
        self.driver_id = driver_id
        self._endpoint_env_var = endpoint_env_var
        self._config_endpoint_key = config_endpoint_key
        self._desktop_app_paths = desktop_app_paths or []
        self._models = models or []
        self._config = config
        self._capabilities = CapabilityDescriptor(
            supports_streaming=True,
            supports_session_resume=True,
            supports_cancel=True,
            supports_thoughts=False,
            supports_tool_calls=False,
            supports_skill_sync=True,
            supports_usage_metrics=False,
        )

    def _resolve_endpoint(self) -> str:
        if self._config_endpoint_key and self._config.rpc_endpoints.get(self._config_endpoint_key):
            return self._config.rpc_endpoints[self._config_endpoint_key].strip()
        if self._endpoint_env_var and os.environ.get(self._endpoint_env_var):
            return os.environ[self._endpoint_env_var].strip()
        return ""

    async def probe(self) -> DriverProbeResult:
        endpoint = self._resolve_endpoint()
        if endpoint:
            url = endpoint if endpoint.startswith(("http://", "https://")) else f"http://{endpoint}"
            try:
                async with httpx.AsyncClient(timeout=3.0) as client:
                    resp = await client.get(url)
                if resp.status_code < 500:
                    return DriverProbeResult(
                        driver_id=self.driver_id,
                        driver_kind=self.driver_kind,
                        available=True,
                        status="ready",
                        detail=f"RPC reachable at {url}",
                        models=list(self._models),
                        capabilities=self._capabilities,
                    )
            except Exception as exc:
                return DriverProbeResult(
                    driver_id=self.driver_id,
                    driver_kind=self.driver_kind,
                    available=False,
                    status="error",
                    detail=f"RPC unreachable at {url}: {exc}",
                    models=list(self._models),
                    capabilities=self._capabilities,
                )

        installed_apps = [p for p in self._desktop_app_paths if Path(p).exists()]
        if installed_apps:
            return DriverProbeResult(
                driver_id=self.driver_id,
                driver_kind=self.driver_kind,
                available=False,
                status="installed_no_rpc",
                detail=f"Desktop app detected ({installed_apps[0]}), no local RPC endpoint configured",
                models=list(self._models),
                capabilities=self._capabilities,
            )

        return DriverProbeResult(
            driver_id=self.driver_id,
            driver_kind=self.driver_kind,
            available=False,
            status="not_installed",
            detail="No local RPC endpoint or desktop app detected",
            models=list(self._models),
            capabilities=self._capabilities,
        )

    async def run_turn(
        self,
        request: TurnRequest,
        cancel_event: asyncio.Event,
    ) -> AsyncIterator[TurnStreamEvent]:
        endpoint = self._resolve_endpoint()
        if not endpoint:
            yield TurnStreamEvent(type="error", content=f"No RPC endpoint configured for '{self.driver_id}'")
            return
        url = endpoint if endpoint.startswith(("http://", "https://")) else f"http://{endpoint}"
        yield TurnStreamEvent(type="state", data={"state": "thinking"})
        try:
            async with httpx.AsyncClient(timeout=120.0) as client:
                resp = await client.post(
                    f"{url.rstrip('/')}/turn",
                    json={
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
