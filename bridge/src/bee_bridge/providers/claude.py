from __future__ import annotations

import json

from bee_bridge.config import BridgeConfig
from bee_bridge.drivers.base import CapabilityDescriptor, TurnRequest, TurnStreamEvent
from bee_bridge.drivers.cli_stream import CliDriverSpec, CliStreamDriver
from bee_bridge.providers.base import ProviderProfile
from bee_bridge.session_store import ClaudeJsonlSessionAdapter

CLAUDE_MODELS = [
    "sonnet",
    "opus",
    "haiku",
    "claude-sonnet-4-6",
    "claude-opus-4-6",
]


def _build_claude_cmd(exe: str, req: TurnRequest) -> tuple[list[str], str | None]:
    args = [
        exe,
        "-p",
        "--verbose",
        "--output-format",
        "stream-json",
        "--include-partial-messages",
    ]
    if req.execution_mode == "shadow_fork":
        if req.external_session_id:
            args.extend(["--resume", req.external_session_id, "--fork-session", "--no-session-persistence"])
        else:
            args.append("--no-session-persistence")
            if req.system_prompt:
                args.extend(["--append-system-prompt", req.system_prompt])
        args.extend(["--permission-mode", "plan"])
    else:
        if req.external_session_id:
            args.extend(["--resume", req.external_session_id])
        elif req.system_prompt:
            args.extend(["--append-system-prompt", req.system_prompt])
        if req.permission_mode and req.permission_mode in (
            "acceptEdits",
            "bypassPermissions",
            "default",
            "dontAsk",
            "plan",
        ):
            args.extend(["--permission-mode", req.permission_mode])

    if req.ephemeral_mcp_json:
        args.extend(["--mcp-config", req.ephemeral_mcp_json])
    if req.model:
        args.extend(["--model", req.model])
    return args, req.prompt


def parse_claude_stream_line(line: str, state: dict) -> list[TurnStreamEvent]:
    line = line.strip()
    if not line:
        return []
    try:
        ev = json.loads(line)
    except json.JSONDecodeError:
        return []

    events: list[TurnStreamEvent] = []
    ev_type = str(ev.get("type") or "")

    session_id = ev.get("session_id")
    if session_id and not state.get("session_emitted"):
        state["session_emitted"] = True
        events.append(TurnStreamEvent(type="session_ref", content=str(session_id)))

    top_model = str(ev.get("model") or "").strip()
    if top_model and state.get("model") != top_model:
        state["model"] = top_model
        events.append(TurnStreamEvent(type="state", data={"state": "model_resolved", "model": top_model}))

    if ev_type == "stream_event":
        inner = ev.get("event") or {}
        inner_type = str(inner.get("type") or "")
        if inner_type == "content_block_delta":
            delta = inner.get("delta") or {}
            delta_type = str(delta.get("type") or "")
            if delta_type == "text_delta" and delta.get("text"):
                state["emitted_text"] = True
                events.append(TurnStreamEvent(type="text_delta", content=str(delta["text"])))
            elif delta_type == "thinking_delta" and delta.get("thinking"):
                events.append(TurnStreamEvent(type="thought_delta", content=str(delta["thinking"])))
        elif inner_type == "content_block_start":
            block = inner.get("content_block") or {}
            if block.get("type") == "tool_use":
                events.append(
                    TurnStreamEvent(
                        type="tool_call",
                        content=str(block.get("name") or "tool"),
                        data={"id": block.get("id", ""), "name": block.get("name", "")},
                    )
                )
        return events

    if ev_type == "assistant":
        msg = ev.get("message") or {}
        msg_model = str(msg.get("model") or "").strip() if isinstance(msg, dict) else ""
        if msg_model and state.get("model") != msg_model:
            state["model"] = msg_model
            events.append(TurnStreamEvent(type="state", data={"state": "model_resolved", "model": msg_model}))
        for block in msg.get("content") or []:
            if not isinstance(block, dict):
                continue
            b_type = block.get("type")
            if b_type == "tool_use":
                events.append(
                    TurnStreamEvent(
                        type="tool_call",
                        content=str(block.get("name") or "tool"),
                        data={"id": block.get("id", ""), "name": block.get("name", ""), "input": block.get("input", {})},
                    )
                )
            elif b_type == "text" and block.get("text") and not state.get("emitted_text"):
                state["emitted_text"] = True
                events.append(TurnStreamEvent(type="text_delta", content=str(block["text"])))
        return events

    if ev_type == "result":
        if ev.get("is_error"):
            state["reported_error"] = True
            events.append(TurnStreamEvent(type="error", content=str(ev.get("result") or "Claude execution error")))
            return events

        if ev.get("result") and not state.get("emitted_text"):
            state["emitted_text"] = True
            events.append(TurnStreamEvent(type="text_delta", content=str(ev["result"])))

        usage = ev.get("usage") or {}
        model_usage = ev.get("modelUsage") if isinstance(ev.get("modelUsage"), dict) else {}
        if not state.get("model") and model_usage:
            first_model = str(next(iter(model_usage.keys()), "")).strip()
            if first_model:
                state["model"] = first_model
        prompt_tokens = int(usage.get("input_tokens") or 0) + int(usage.get("cache_creation_input_tokens") or 0)
        completion_tokens = int(usage.get("output_tokens") or 0)
        cached_tokens = int(usage.get("cache_read_input_tokens") or 0)
        cost = float(ev.get("total_cost_usd") or 0.0)
        u_payload: dict = {
            "prompt_tokens": prompt_tokens,
            "completion_tokens": completion_tokens,
            "cached_tokens": cached_tokens,
            "estimated_cost_usd": cost,
            "latency_ms": int(ev.get("duration_ms") or 0),
        }
        if state.get("model"):
            u_payload["model"] = str(state["model"])
        events.append(
            TurnStreamEvent(
                type="usage",
                data=u_payload,
            )
        )
        state["reported_done"] = True
        events.append(TurnStreamEvent(type="done"))
    return events


def build_claude_provider(config: BridgeConfig) -> ProviderProfile:
    cli_driver = CliStreamDriver(
        CliDriverSpec(
            driver_id="claude.cli",
            executable="claude",
            version_args=["--version"],
            models=CLAUDE_MODELS,
            capabilities=CapabilityDescriptor(
                supports_streaming=True,
                supports_session_resume=True,
                supports_session_discovery=True,
                supports_session_watch=True,
                supports_cancel=True,
                supports_thoughts=True,
                supports_tool_calls=True,
                supports_skill_sync=True,
                supports_usage_metrics=True,
                fork_tier="native_cow",
                supports_ephemeral_mcp=True,
            ),
            build_command=_build_claude_cmd,
            parse_line=parse_claude_stream_line,
        ),
        config,
    )
    return ProviderProfile(
        provider_id="claude",
        display_name="Claude",
        description="Anthropic Claude Code CLI",
        skill_dir_rel=".claude/skills",
        global_skill_dirs=["~/.claude/skills"],
        resume_cmd_template="claude --resume {session_id}",
        cli_label="Claude Code",
        cli_install_cmd=(
            "set -euo pipefail\n"
            "if command -v claude >/dev/null 2>&1; then\n"
            "  claude update || (curl -fsSL https://claude.ai/install.sh | bash)\n"
            "else\n"
            "  curl -fsSL https://claude.ai/install.sh | bash\n"
            "fi\n"
            'export PATH="$HOME/.local/bin:$PATH"\n'
            "claude --version"
        ),
        cli_auth_cmd="claude",
        session_adapter=ClaudeJsonlSessionAdapter(),
        drivers=[cli_driver],
    )
