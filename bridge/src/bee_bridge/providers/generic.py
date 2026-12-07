from __future__ import annotations

from bee_bridge.config import BridgeConfig, CustomProviderConfig
from bee_bridge.drivers.base import CapabilityDescriptor, TurnRequest, TurnStreamEvent
from bee_bridge.drivers.cli_stream import CliDriverSpec, CliStreamDriver
from bee_bridge.drivers.external_worker import ExternalWorkerDriver
from bee_bridge.drivers.local_rpc import LocalRpcDriver
from bee_bridge.providers.base import ProviderProfile


def build_custom_provider(custom: CustomProviderConfig, config: BridgeConfig) -> ProviderProfile:
    drivers = []
    if custom.driver_kind == "cli_stream" and custom.command:
        def _build(exe: str, req: TurnRequest) -> tuple[list[str], str | None]:
            return [exe, *custom.args, req.prompt], None

        def _parse(line: str, state: dict) -> list[TurnStreamEvent]:
            if not line.strip():
                return []
            state["emitted_text"] = True
            return [TurnStreamEvent(type="text_delta", content=line + "\n")]

        drivers.append(
            CliStreamDriver(
                CliDriverSpec(
                    driver_id=f"{custom.provider_id}.cli",
                    executable=custom.command,
                    models=custom.models,
                    capabilities=CapabilityDescriptor(supports_streaming=True, supports_cancel=True, supports_skill_sync=True),
                    build_command=_build,
                    parse_line=_parse,
                ),
                config,
            )
        )
    elif custom.driver_kind == "local_rpc" and custom.endpoint:
        config.rpc_endpoints.setdefault(custom.provider_id, custom.endpoint)
        drivers.append(
            LocalRpcDriver(
                driver_id=f"{custom.provider_id}.local_rpc",
                config_endpoint_key=custom.provider_id,
                models=custom.models,
                config=config,
            )
        )
    drivers.append(ExternalWorkerDriver(driver_id=f"{custom.provider_id}.external", provider_id=custom.provider_id))
    return ProviderProfile(
        provider_id=custom.provider_id,
        display_name=custom.display_name,
        description="Custom Personal Agent Provider",
        skill_dir_rel=custom.skill_dir_rel,
        global_skill_dirs=list(custom.global_skill_dirs),
        cli_label=custom.cli_label,
        cli_install_cmd=custom.cli_install_cmd,
        drivers=drivers,
    )
