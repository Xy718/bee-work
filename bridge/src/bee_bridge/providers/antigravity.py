from __future__ import annotations

from bee_bridge.config import BridgeConfig
from bee_bridge.drivers.base import CapabilityDescriptor, TurnRequest, TurnStreamEvent
from bee_bridge.drivers.cli_stream import CliDriverSpec, CliStreamDriver
from bee_bridge.drivers.external_worker import ExternalWorkerDriver
from bee_bridge.drivers.local_rpc import LocalRpcDriver
from bee_bridge.drivers.sdk_host import SdkHostDriver
from bee_bridge.providers.base import ProviderProfile
from bee_bridge.session_store import AntigravityBrainSessionAdapter

ANTIGRAVITY_MODELS = [
    "flash",
    "pro",
    "flash_lite",
]


def _build_agy_cmd(exe: str, req: TurnRequest) -> tuple[list[str], str | None]:
    args = [exe, "run", "--prompt", req.prompt]
    if req.model:
        args.extend(["--model", req.model])
    return args, None


def _parse_agy_line(line: str, state: dict) -> list[TurnStreamEvent]:
    if not line.strip():
        return []
    state["emitted_text"] = True
    return [TurnStreamEvent(type="text_delta", content=line + "\n")]


def build_antigravity_provider(config: BridgeConfig) -> ProviderProfile:
    sdk_driver = SdkHostDriver(
        driver_id="antigravity.sdk",
        module_name="google.antigravity",
        models=ANTIGRAVITY_MODELS,
    )
    rpc_driver = LocalRpcDriver(
        driver_id="antigravity.local_rpc",
        endpoint_env_var="ANTIGRAVITY_LS_ADDRESS",
        config_endpoint_key="antigravity",
        desktop_app_paths=["/Applications/Antigravity.app"],
        models=ANTIGRAVITY_MODELS,
        config=config,
    )
    cli_driver = CliStreamDriver(
        CliDriverSpec(
            driver_id="antigravity.cli",
            executable="agy",
            version_args=["--version"],
            models=ANTIGRAVITY_MODELS,
            capabilities=CapabilityDescriptor(
                supports_streaming=True,
                supports_session_resume=False,
                supports_cancel=True,
                supports_thoughts=False,
                supports_tool_calls=False,
                supports_skill_sync=True,
                supports_usage_metrics=False,
            ),
            build_command=_build_agy_cmd,
            parse_line=_parse_agy_line,
        ),
        config,
    )
    ext_driver = ExternalWorkerDriver(driver_id="antigravity.external", provider_id="antigravity")
    return ProviderProfile(
        provider_id="antigravity",
        display_name="Antigravity",
        description="Google Antigravity (SDK / Local App / CLI / External)",
        skill_dir_rel=".agents/skills",
        global_skill_dirs=[
            "~/.gemini/config/skills",
            "~/.gemini/config/plugins",
            "~/.gemini/antigravity/builtin/skills",
            "~/.agents/skills",
        ],
        session_adapter=AntigravityBrainSessionAdapter(),
        drivers=[sdk_driver, rpc_driver, cli_driver, ext_driver],
    )
