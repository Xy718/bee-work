from __future__ import annotations

import json
from pathlib import Path

from bee_bridge.config import BridgeConfig
from bee_bridge.drivers.base import CapabilityDescriptor, TurnRequest, TurnStreamEvent
from bee_bridge.drivers.cli_stream import CliDriverSpec, CliStreamDriver
from bee_bridge.providers.base import ProviderProfile
from bee_bridge.session_store import CodexJsonlSessionAdapter

CODEX_MODELS = [
    "gpt-6-luna",
    "gpt-5.6-luna",
    "gpt-5.4",
    "gpt-5.3-codex",
    "gpt-5",
    "o3",
    "o4-mini",
]


def _discover_codex_models() -> list[str]:
    cache_file = Path.home() / ".codex" / "models_cache.json"
    if cache_file.exists():
        try:
            raw = json.loads(cache_file.read_text(encoding="utf-8"))
            dynamic = [
                str(m["slug"])
                for m in (raw.get("models") or [])
                if isinstance(m, dict) and m.get("slug") and m.get("visibility") == "list"
            ]
            if dynamic:
                return list(dict.fromkeys([*dynamic, *CODEX_MODELS]))
        except Exception:
            pass
    return list(CODEX_MODELS)


def _build_codex_cmd(exe: str, req: TurnRequest) -> tuple[list[str], str | None]:
    prompt_text = req.prompt
    if req.system_prompt and not req.external_session_id:
        prompt_text = f"[System Instructions]\n{req.system_prompt}\n\n[User Request]\n{req.prompt}"

    mcp_args = ["-c", req.codex_mcp_override] if req.codex_mcp_override else []
    model_args = ["-m", req.model] if req.model else []

    if req.execution_mode == "shadow_fork":
        if req.external_session_id:
            args = [
                exe,
                "exec",
                "fork",
                "--ephemeral",
                "--json",
                "--skip-git-repo-check",
                "-c",
                'sandbox_mode="read-only"',
                *mcp_args,
                *model_args,
                req.external_session_id,
                "-",
            ]
            return args, prompt_text
        args = [
            exe,
            "exec",
            "--ephemeral",
            "--json",
            "--skip-git-repo-check",
            "-s",
            "read-only",
            *mcp_args,
            *model_args,
            "-",
        ]
        return args, prompt_text

    if req.external_session_id:
        args = [exe, "exec", "resume", req.external_session_id, "--json", "--skip-git-repo-check"]
        if req.permission_mode == "bypassPermissions":
            args.append("--dangerously-bypass-approvals-and-sandbox")
        elif req.permission_mode == "plan":
            args.extend(["-c", 'sandbox_mode="read-only"'])
        elif req.permission_mode == "acceptEdits":
            args.extend(["-c", 'sandbox_mode="workspace-write"'])
        args.extend(mcp_args)
        args.extend(model_args)
        args.append("-")
        return args, prompt_text

    args = [exe, "exec", "--json", "--skip-git-repo-check"]
    if req.permission_mode == "bypassPermissions":
        args.append("--dangerously-bypass-approvals-and-sandbox")
    elif req.permission_mode == "plan":
        args.extend(["-s", "read-only"])
    elif req.permission_mode == "acceptEdits":
        #codex-cli的--approve-for-me已内置workspace-write沙箱，不可与-s重复传入
        args.append("--approve-for-me")
    args.extend(mcp_args)
    args.extend(model_args)
    args.append("-")
    return args, prompt_text


def parse_codex_stream_line(line: str, state: dict) -> list[TurnStreamEvent]:
    line = line.strip()
    if not line:
        return []
    try:
        ev = json.loads(line)
    except json.JSONDecodeError:
        return []

    events: list[TurnStreamEvent] = []
    ev_type = str(ev.get("type") or "")

    if ev_type == "thread.started" and ev.get("thread_id"):
        events.append(TurnStreamEvent(type="session_ref", content=str(ev["thread_id"])))
        return events

    if ev_type == "item.completed":
        item = ev.get("item") or {}
        if not isinstance(item, dict):
            return events
        item_type = str(item.get("type") or "")
        if item_type == "agent_message" and item.get("text"):
            state["emitted_text"] = True
            events.append(TurnStreamEvent(type="text_delta", content=str(item["text"])))
        elif item_type == "reasoning" and item.get("text"):
            events.append(TurnStreamEvent(type="thought_delta", content=str(item["text"])))
        elif item_type in ("command_execution", "mcp_tool_call", "file_change"):
            events.append(
                TurnStreamEvent(
                    type="tool_call",
                    content=str(item.get("command") or item.get("tool") or item_type),
                    data=item,
                )
            )
        elif item_type == "error" and item.get("message"):
            # codex CLI 会在 turn.started 前以 item.type=error 输出非致命告警，暂存而不中断流
            state["last_warning"] = str(item["message"])
        return events

    if ev_type == "turn.completed":
        usage = ev.get("usage") or {}
        if isinstance(usage, dict):
            events.append(
                TurnStreamEvent(
                    type="usage",
                    data={
                        "prompt_tokens": int(usage.get("input_tokens") or 0),
                        "completion_tokens": int(usage.get("output_tokens") or 0),
                        "cached_tokens": int(usage.get("cached_input_tokens") or 0),
                    },
                )
            )
        state["reported_done"] = True
        events.append(TurnStreamEvent(type="done"))
        return events

    if ev_type == "turn.failed":
        err = ev.get("error") or {}
        msg = err.get("message") if isinstance(err, dict) else str(err)
        state["reported_error"] = True
        events.append(TurnStreamEvent(type="error", content=str(msg or state.get("last_warning") or "Codex turn failed")))
        return events

    if ev_type == "error" and ev.get("message"):
        msg_str = str(ev["message"])
        if msg_str.startswith("Reconnecting..."):
            state["last_warning"] = msg_str
            return events
        state["reported_error"] = True
        events.append(TurnStreamEvent(type="error", content=msg_str))
    return events


def build_codex_provider(config: BridgeConfig) -> ProviderProfile:
    cli_driver = CliStreamDriver(
        CliDriverSpec(
            driver_id="codex.cli",
            executable="codex",
            version_args=["--version"],
            models=_discover_codex_models(),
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
            build_command=_build_codex_cmd,
            parse_line=parse_codex_stream_line,
        ),
        config,
    )
    return ProviderProfile(
        provider_id="codex",
        display_name="Codex",
        description="OpenAI Codex CLI",
        skill_dir_rel=".agents/skills",
        global_skill_dirs=["~/.codex/skills", "~/.agents/skills"],
        resume_cmd_template="codex resume {session_id}",
        cli_label="Codex CLI",
        cli_install_cmd=(
            "set -euo pipefail\n"
            "export HOMEBREW_NO_AUTO_UPDATE=1\n"
            "if command -v brew >/dev/null 2>&1 && brew list --cask codex >/dev/null 2>&1; then\n"
            "  brew upgrade --cask codex || true\n"
            "elif command -v npm >/dev/null 2>&1 && npm list -g @openai/codex >/dev/null 2>&1; then\n"
            "  npm install -g @openai/codex@latest\n"
            "elif command -v brew >/dev/null 2>&1; then\n"
            "  brew install --cask codex\n"
            "elif command -v npm >/dev/null 2>&1; then\n"
            "  npm install -g @openai/codex@latest\n"
            "else\n"
            '  echo "未检测到 Homebrew (brew) 或 Node.js (npm)，无法自动安装 Codex CLI" >&2\n'
            "  exit 1\n"
            "fi\n"
            "codex --version"
        ),
        cli_auth_cmd="codex",
        session_adapter=CodexJsonlSessionAdapter(),
        drivers=[cli_driver],
    )
