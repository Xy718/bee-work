from __future__ import annotations

import asyncio
from typing import Any

from bee_bridge.config import BridgeConfig
from bee_bridge.drivers.base import AgentDriver, DriverProbeResult
from bee_bridge.providers.antigravity import build_antigravity_provider
from bee_bridge.providers.base import ProviderProfile
from bee_bridge.providers.claude import build_claude_provider
from bee_bridge.providers.codex import build_codex_provider
from bee_bridge.providers.generic import build_custom_provider


class ProviderRegistry:
    def __init__(self, config: BridgeConfig) -> None:
        self._config = config
        self._providers: dict[str, ProviderProfile] = {}
        self.reload(config)

    def reload(self, config: BridgeConfig) -> None:
        self._config = config
        profiles = [
            build_claude_provider(config),
            build_codex_provider(config),
            build_antigravity_provider(config),
            *(build_custom_provider(custom, config) for custom in config.custom_providers),
        ]
        self._providers = {p.provider_id: p for p in profiles}

    def get_provider(self, provider_id: str) -> ProviderProfile | None:
        return self._providers.get(provider_id)

    def list_providers(self) -> list[ProviderProfile]:
        return list(self._providers.values())

    async def probe_all(self) -> list[dict[str, Any]]:
        reports: list[dict[str, Any]] = []
        for provider in self._providers.values():
            results: list[DriverProbeResult] = await asyncio.gather(
                *(driver.probe() for driver in provider.drivers)
            )
            ready_drivers = [r for r in results if r.available]
            cli_driver = next((r for r in results if r.driver_kind == "cli_stream"), None)
            adapter = provider.session_adapter
            reports.append(
                {
                    "provider_id": provider.provider_id,
                    "display_name": provider.display_name,
                    "description": provider.description,
                    "skill_dir_rel": provider.skill_dir_rel,
                    "resume_cmd_template": provider.resume_cmd_template,
                    "cli_label": provider.cli_label or f"{provider.display_name} CLI",
                    "cli_installed": bool(cli_driver and cli_driver.available),
                    "cli_version": (cli_driver.version if cli_driver else "") or "",
                    "can_install_cli": bool(provider.cli_install_cmd),
                    "cli_auth_cmd": provider.cli_auth_cmd,
                    "supports_session_discovery": bool(adapter and adapter.supports_discovery),
                    "supports_session_watch": bool(adapter and adapter.supports_watch),
                    "available": len(ready_drivers) > 0,
                    "preferred_driver_id": ready_drivers[0].driver_id if ready_drivers else None,
                    "drivers": [r.to_dict() for r in results],
                }
            )
        return reports

    async def select_driver(self, provider_id: str, driver_id: str | None = None) -> tuple[ProviderProfile, AgentDriver] | None:
        provider = self.get_provider(provider_id)
        if not provider:
            return None
        if driver_id:
            for d in provider.drivers:
                if d.driver_id == driver_id:
                    return provider, d
        for d in provider.drivers:
            probe = await d.probe()
            if probe.available:
                return provider, d
        return None
