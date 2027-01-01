from __future__ import annotations

import json

from bee_bridge.config import BridgeConfig
from bee_bridge.drivers.base import CapabilityDescriptor, TurnRequest, TurnStreamEvent
from bee_bridge.drivers.cli_stream import CliDriverSpec, CliStreamDriver
from bee_bridge.providers.base import ProviderProfile
from bee_bridge.session_store import AntigravityBrainSessionAdapter

ANTIGRAVITY_MODELS = [
    "flash",
    "pro",
    "flash_lite",
]


def _build_agy_cmd(exe: str, req: TurnRequest) -> tuple[list[str], str | None]:
    prompt_text = req.prompt
    if req.execution_mode == "shadow_fork":
        digest = str(req.extra.get("session_digest") or "").strip()
        if digest:
            prompt_text = (
                "[Read-Only Shadow Fork of Your Ongoing Session Memory]\n"
                f"{digest}\n\n"
                "[Current Request]\n"
                f"{prompt_text}"
            )
        elif req.system_prompt:
            prompt_text = f"[System Instructions]\n{req.system_prompt}\n\n[User Request]\n{prompt_text}"

        args = [exe, "-p", prompt_text, "--mode", "plan", "--output-format", "stream-json"]
        if req.model:
            args.extend(["--model", req.model])
        return args, None

    if req.system_prompt and not req.external_session_id:
        prompt_text = f"[System Instructions]\n{req.system_prompt}\n\n[User Request]\n{prompt_text}"

    args = [exe, "-p", prompt_text, "--output-format", "stream-json"]
    if req.permission_mode == "plan":
        args.extend(["--mode", "plan"])
    elif req.permission_mode == "acceptEdits":
        args.extend(["--mode", "accept-edits"])
    elif req.permission_mode == "bypassPermissions":
        args.extend(["--mode", "auto", "--dangerously-skip-permissions"])
    if req.external_session_id:
        args.extend(["--conversation", req.external_session_id])
    if req.model:
        args.extend(["--model", req.model])
    return args, None


def parse_agy_stream_line(line: str, state: dict) -> list[TurnStreamEvent]:
    line = line.strip()
    if not line:
        return []
    try:
        ev = json.loads(line)
    except json.JSONDecodeError:
        return []
    if not isinstance(ev, dict):
        return []

    events: list[TurnStreamEvent] = []
    ev_type = str(ev.get("event") or "")

    top_cid = ev.get("conversation_id")
    if top_cid and not state.get("session_emitted"):
        state["session_emitted"] = True
        events.append(TurnStreamEvent(type="session_ref", content=str(top_cid)))

    top_model = str(ev.get("model") or "").strip()
    if top_model and state.get("model") != top_model:
        state["model"] = top_model
        events.append(TurnStreamEvent(type="state", data={"state": "model_resolved", "model": top_model}))

    if ev_type == "step_update":
        su = ev.get("step_update") or {}
        if not isinstance(su, dict):
            return events
        cid = su.get("conversation_id")
        if cid and not state.get("session_emitted"):
            state["session_emitted"] = True
            events.append(TurnStreamEvent(type="session_ref", content=str(cid)))

        step_type = str(su.get("step_type") or "")
        step_state = str(su.get("state") or "")
        step_idx = su.get("step_index")
        streamed_steps: set = state.setdefault("streamed_steps", set())

        if step_type == "agent_response" and su.get("text_delta"):
            if step_state == "ACTIVE":
                if step_idx is not None:
                    streamed_steps.add(step_idx)
                state["emitted_text"] = True
                events.append(TurnStreamEvent(type="text_delta", content=str(su["text_delta"])))
            elif step_state == "DONE" and step_idx not in streamed_steps:
                state["emitted_text"] = True
                events.append(TurnStreamEvent(type="text_delta", content=str(su["text_delta"])))
        elif step_type == "tool" and step_state == "ACTIVE":
            tool_name = str(su.get("tool_name") or "tool")
            events.append(
                TurnStreamEvent(
                    type="tool_call",
                    content=tool_name,
                    data=su.get("tool_info") if isinstance(su.get("tool_info"), dict) else {"name": tool_name},
                )
            )
        return events

    if ev_type == "result":
        res = ev.get("result") or {}
        if not isinstance(res, dict):
            return events
        cid = res.get("conversation_id")
        if cid and not state.get("session_emitted"):
            state["session_emitted"] = True
            events.append(TurnStreamEvent(type="session_ref", content=str(cid)))

        status = str(res.get("status") or "SUCCESS")
        if status != "SUCCESS":
            state["reported_error"] = True
            events.append(
                TurnStreamEvent(
                    type="error",
                    content=str(res.get("error") or f"Antigravity CLI exited with status {status}"),
                )
            )
            return events

        if res.get("response") and not state.get("emitted_text"):
            state["emitted_text"] = True
            events.append(TurnStreamEvent(type="text_delta", content=str(res["response"])))

        usage = res.get("usage") or {}
        res_model = str(res.get("model") or state.get("model") or "").strip()
        if res_model:
            state["model"] = res_model
        if isinstance(usage, dict) or res_model:
            u_dict = usage if isinstance(usage, dict) else {}
            u_payload: dict = {
                "prompt_tokens": int(u_dict.get("input_tokens") or 0),
                "completion_tokens": int(u_dict.get("output_tokens") or 0),
                "cached_tokens": int(u_dict.get("cache_read_tokens") or 0),
                "latency_ms": int(float(res.get("duration_seconds") or 0.0) * 1000),
            }
            if res_model:
                u_payload["model"] = res_model
            events.append(TurnStreamEvent(type="usage", data=u_payload))
        state["reported_done"] = True
        events.append(TurnStreamEvent(type="done"))
    return events


def build_antigravity_provider(config: BridgeConfig) -> ProviderProfile:
    cli_driver = CliStreamDriver(
        CliDriverSpec(
            driver_id="antigravity.cli",
            executable="agy",
            version_args=["--version"],
            models=ANTIGRAVITY_MODELS,
            capabilities=CapabilityDescriptor(
                supports_streaming=True,
                supports_session_resume=True,
                supports_session_discovery=True,
                supports_cancel=True,
                supports_thoughts=False,
                supports_tool_calls=True,
                supports_skill_sync=True,
                supports_usage_metrics=True,
                fork_tier="sidecar_digest",
            ),
            build_command=_build_agy_cmd,
            parse_line=parse_agy_stream_line,
        ),
        config,
    )
    return ProviderProfile(
        provider_id="antigravity",
        display_name="Antigravity",
        description="Google Antigravity CLI",
        skill_dir_rel=".agents/skills",
        global_skill_dirs=[
            "~/.gemini/config/skills",
            "~/.gemini/config/plugins",
            "~/.gemini/antigravity/builtin/skills",
            "~/.agents/skills",
        ],
        resume_cmd_template="agy --conversation {session_id}",
        cli_label="Antigravity CLI",
        cli_install_cmd=(
            "set -euo pipefail\n"
            "curl -fsSL https://antigravity.google/cli/install.sh | bash\n"
            'export PATH="$HOME/.local/bin:$PATH"\n'
            "agy --version"
        ),
        cli_auth_cmd="agy",
        session_adapter=AntigravityBrainSessionAdapter(),
        drivers=[cli_driver],
    )
