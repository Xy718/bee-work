from __future__ import annotations

import asyncio
import json
import os
import signal
from collections.abc import AsyncIterator
from pathlib import Path

from bee_bridge import __version__
from bee_bridge.config import BridgeConfig, build_enhanced_env, resolve_executable
from bee_bridge.drivers.base import CapabilityDescriptor, DriverProbeResult, TurnRequest, TurnStreamEvent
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

    raw_model = str(ev.get("model") or "").strip()
    if raw_model and state.get("model") != raw_model:
        state["model"] = raw_model
        events.append(TurnStreamEvent(type="state", data={"state": "model_resolved", "model": raw_model}))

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
        if isinstance(usage, dict) or state.get("model"):
            u_dict = usage if isinstance(usage, dict) else {}
            u_payload: dict = {
                "prompt_tokens": int(u_dict.get("input_tokens") or 0),
                "completion_tokens": int(u_dict.get("output_tokens") or 0),
                "cached_tokens": int(u_dict.get("cached_input_tokens") or 0),
            }
            if state.get("model"):
                u_payload["model"] = str(state["model"])
            events.append(TurnStreamEvent(type="usage", data=u_payload))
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


class CodexAppServerDriver:
    """基于 codex app-server --stdio 的原生逐 Token 流式驱动，异常时自动回退至 codex exec --json。"""

    driver_kind = "cli_stream"

    def __init__(self, fallback_driver: CliStreamDriver, config: BridgeConfig) -> None:
        self.driver_id = fallback_driver.driver_id
        self._fallback = fallback_driver
        self._config = config

    async def probe(self) -> DriverProbeResult:
        return await self._fallback.probe()

    @staticmethod
    def _resolve_sandbox_mode(req: TurnRequest) -> str:
        if req.execution_mode == "shadow_fork" or req.permission_mode == "plan":
            return "read-only"
        if req.permission_mode == "bypassPermissions":
            return "danger-full-access"
        return "workspace-write"

    async def run_turn(self, req: TurnRequest, cancel_event: asyncio.Event) -> AsyncIterator[TurnStreamEvent]:
        exe = resolve_executable("codex", self._config.extra_paths)
        if not exe:
            yield TurnStreamEvent(type="error", content="Executable 'codex' is not installed on this device")
            return

        cwd = Path(req.working_dir).expanduser().resolve() if req.working_dir else Path.cwd()
        if not cwd.exists():
            yield TurnStreamEvent(type="error", content=f"Working directory does not exist: {cwd}")
            return

        mcp_args = ["-c", req.codex_mcp_override] if req.codex_mcp_override else []
        cmd = [exe, "app-server", "--stdio", *mcp_args]

        yield TurnStreamEvent(type="state", data={"state": "starting", "cmd": cmd[0]})

        try:
            proc = await asyncio.create_subprocess_exec(
                *cmd,
                cwd=str(cwd),
                stdin=asyncio.subprocess.PIPE,
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.PIPE,
                env=build_enhanced_env(self._config.extra_paths),
                start_new_session=True,
                limit=8 * 1024 * 1024,
            )
        except Exception:
            async for fb_ev in self._fallback.run_turn(req, cancel_event):
                yield fb_ev
            return

        async def _kill_group() -> None:
            if proc.returncode is not None:
                return
            try:
                os.killpg(proc.pid, signal.SIGTERM)
            except ProcessLookupError:
                pass
            except Exception:
                proc.kill()

        async def _send_rpc(payload: dict) -> None:
            assert proc.stdin is not None
            proc.stdin.write((json.dumps(payload, ensure_ascii=False) + "\n").encode("utf-8"))
            await proc.stdin.drain()

        async def _read_json_line(timeout_s: float = 15.0) -> dict | None:
            assert proc.stdout is not None
            while True:
                raw = await asyncio.wait_for(proc.stdout.readline(), timeout=timeout_s)
                if not raw:
                    return None
                txt = raw.decode("utf-8", errors="replace").strip()
                if not txt:
                    continue
                try:
                    parsed = json.loads(txt)
                    if isinstance(parsed, dict):
                        return parsed
                except json.JSONDecodeError:
                    continue

        sandbox_mode = self._resolve_sandbox_mode(req)
        prompt_text = req.prompt
        if req.system_prompt and not req.external_session_id:
            prompt_text = f"[System Instructions]\n{req.system_prompt}\n\n[User Request]\n{req.prompt}"

        try:
            # 1. JSON-RPC initialize 握手；若旧版 CLI 不支持 app-server 则无感回退至 codex exec
            try:
                await _send_rpc(
                    {
                        "jsonrpc": "2.0",
                        "id": 1,
                        "method": "initialize",
                        "params": {
                            "clientInfo": {
                                "name": "bee-bridge",
                                "title": "bee-bridge",
                                "version": __version__,
                            },
                            "capabilities": None,
                        },
                    }
                )
                init_resp = await _read_json_line(timeout_s=8.0)
                if not init_resp or "error" in init_resp or init_resp.get("id") != 1:
                    await _kill_group()
                    await proc.wait()
                    async for fb_ev in self._fallback.run_turn(req, cancel_event):
                        yield fb_ev
                    return
                await _send_rpc({"jsonrpc": "2.0", "method": "initialized"})
            except Exception:
                await _kill_group()
                await proc.wait()
                async for fb_ev in self._fallback.run_turn(req, cancel_event):
                    yield fb_ev
                return

            yield TurnStreamEvent(type="state", data={"state": "thinking"})

            # 2. 启动 / 续接 / 分叉 Thread
            if req.execution_mode == "shadow_fork":
                if req.external_session_id:
                    thread_method = "thread/fork"
                    thread_params: dict = {
                        "threadId": req.external_session_id,
                        "ephemeral": True,
                        "cwd": str(cwd),
                        "approvalPolicy": "never",
                        "sandbox": "read-only",
                        "excludeTurns": True,
                    }
                else:
                    thread_method = "thread/start"
                    thread_params = {
                        "ephemeral": True,
                        "cwd": str(cwd),
                        "approvalPolicy": "never",
                        "sandbox": "read-only",
                    }
            elif req.external_session_id:
                thread_method = "thread/resume"
                thread_params = {
                    "threadId": req.external_session_id,
                    "cwd": str(cwd),
                    "approvalPolicy": "never",
                    "sandbox": sandbox_mode,
                    "excludeTurns": True,
                }
            else:
                thread_method = "thread/start"
                thread_params = {
                    "ephemeral": False,
                    "cwd": str(cwd),
                    "approvalPolicy": "never",
                    "sandbox": sandbox_mode,
                }
            if req.model:
                thread_params["model"] = req.model

            await _send_rpc({"jsonrpc": "2.0", "id": 2, "method": thread_method, "params": thread_params})

            thread_id: str | None = None
            resolved_model: str = (req.model or "").strip()
            while thread_id is None:
                if cancel_event.is_set():
                    await _kill_group()
                    yield TurnStreamEvent(type="error", content="Turn cancelled by user")
                    return
                msg = await _read_json_line(timeout_s=20.0)
                if msg is None:
                    await _kill_group()
                    await proc.wait()
                    async for fb_ev in self._fallback.run_turn(req, cancel_event):
                        yield fb_ev
                    return
                if msg.get("id") == 2:
                    if "error" in msg:
                        await _kill_group()
                        await proc.wait()
                        async for fb_ev in self._fallback.run_turn(req, cancel_event):
                            yield fb_ev
                        return
                    res = msg.get("result") or {}
                    t_obj = res.get("thread") if isinstance(res, dict) else None
                    thread_id = str((t_obj or {}).get("id") or res.get("threadId") or "")
                    rep_model = str(
                        (res.get("model") if isinstance(res, dict) else "")
                        or ((t_obj or {}).get("model") if isinstance(t_obj, dict) else "")
                        or ""
                    ).strip()
                    if rep_model:
                        resolved_model = rep_model
                    if not thread_id:
                        await _kill_group()
                        await proc.wait()
                        async for fb_ev in self._fallback.run_turn(req, cancel_event):
                            yield fb_ev
                        return

            yield TurnStreamEvent(type="session_ref", content=thread_id)
            if resolved_model:
                yield TurnStreamEvent(type="state", data={"state": "model_resolved", "model": resolved_model})

            # 3. 发起 Turn 并实时消费逐 Token 增量事件
            turn_params: dict = {
                "threadId": thread_id,
                "cwd": str(cwd),
                "approvalPolicy": "never",
                "input": [{"type": "text", "text": prompt_text, "text_elements": []}],
            }
            if req.model:
                turn_params["model"] = req.model

            await _send_rpc({"jsonrpc": "2.0", "id": 3, "method": "turn/start", "params": turn_params})

            streamed_item_ids: set[str] = set()
            streamed_thought_ids: set[str] = set()
            emitted_tool_ids: set[str] = set()
            latest_usage: dict[str, int] = {}

            while True:
                if cancel_event.is_set():
                    await _send_rpc(
                        {"jsonrpc": "2.0", "id": 99, "method": "turn/interrupt", "params": {"threadId": thread_id}}
                    )
                    await _kill_group()
                    yield TurnStreamEvent(type="error", content="Turn cancelled by user")
                    return

                assert proc.stdout is not None
                try:
                    raw = await asyncio.wait_for(proc.stdout.readline(), timeout=1.0)
                except TimeoutError:
                    if proc.returncode is not None:
                        break
                    continue

                if not raw:
                    break
                txt = raw.decode("utf-8", errors="replace").strip()
                if not txt:
                    continue
                try:
                    msg = json.loads(txt)
                except json.JSONDecodeError:
                    continue
                if not isinstance(msg, dict):
                    continue

                # 自动响应审批请求，防止 stdio 挂起
                if "id" in msg and "method" in msg:
                    req_method = str(msg.get("method") or "")
                    decision = "decline" if sandbox_mode == "read-only" else "accept"
                    if "Approval" in req_method or "requestApproval" in req_method:
                        await _send_rpc({"jsonrpc": "2.0", "id": msg["id"], "result": {"decision": decision}})
                    else:
                        await _send_rpc({"jsonrpc": "2.0", "id": msg["id"], "result": {}})
                    continue

                if msg.get("id") == 3 and "error" in msg:
                    err_obj = msg.get("error") or {}
                    err_txt = err_obj.get("message") if isinstance(err_obj, dict) else str(err_obj)
                    yield TurnStreamEvent(type="error", content=str(err_txt or "Codex turn failed"))
                    return

                method = str(msg.get("method") or "")
                params = msg.get("params") if isinstance(msg.get("params"), dict) else {}

                if method == "item/agentMessage/delta":
                    delta = str(params.get("delta") or "")
                    item_id = str(params.get("itemId") or "")
                    if delta:
                        if item_id:
                            streamed_item_ids.add(item_id)
                        yield TurnStreamEvent(type="text_delta", content=delta)

                elif method in ("item/reasoning/summaryTextDelta", "item/reasoning/textDelta"):
                    delta = str(params.get("delta") or "")
                    item_id = str(params.get("itemId") or "")
                    if delta:
                        if item_id:
                            streamed_thought_ids.add(item_id)
                        yield TurnStreamEvent(type="thought_delta", content=delta)

                elif method in ("item/started", "item/completed"):
                    item = params.get("item") if isinstance(params.get("item"), dict) else {}
                    i_type = str(item.get("type") or "")
                    i_id = str(item.get("id") or "")
                    if i_type in ("commandExecution", "mcpToolCall", "fileChange", "dynamicToolCall"):
                        if not i_id or i_id not in emitted_tool_ids:
                            if i_id:
                                emitted_tool_ids.add(i_id)
                            label = str(item.get("command") or item.get("tool") or i_type)
                            yield TurnStreamEvent(type="tool_call", content=label, data=item)
                    elif method == "item/completed" and i_type == "agentMessage":
                        full_txt = str(item.get("text") or "")
                        if full_txt and i_id not in streamed_item_ids:
                            streamed_item_ids.add(i_id)
                            yield TurnStreamEvent(type="text_delta", content=full_txt)
                    elif method == "item/completed" and i_type == "reasoning":
                        if i_id not in streamed_thought_ids:
                            summary_arr = item.get("summary") or []
                            joined = "\n".join(str(s) for s in summary_arr if s).strip()
                            if joined:
                                streamed_thought_ids.add(i_id)
                                yield TurnStreamEvent(type="thought_delta", content=joined)

                elif method == "thread/tokenUsage/updated":
                    tu = params.get("tokenUsage") if isinstance(params.get("tokenUsage"), dict) else {}
                    bucket = tu.get("last") if isinstance(tu.get("last"), dict) else (tu.get("total") or {})
                    if isinstance(bucket, dict):
                        latest_usage = {
                            "prompt_tokens": int(bucket.get("inputTokens") or 0),
                            "completion_tokens": int(bucket.get("outputTokens") or 0),
                            "cached_tokens": int(bucket.get("cachedInputTokens") or 0),
                        }

                elif method == "turn/completed":
                    turn_obj = params.get("turn") if isinstance(params.get("turn"), dict) else {}
                    t_status = str(turn_obj.get("status") or "")
                    if t_status == "failed":
                        t_err = turn_obj.get("error") or {}
                        err_msg = t_err.get("message") if isinstance(t_err, dict) else str(t_err)
                        yield TurnStreamEvent(type="error", content=str(err_msg or "Codex turn failed"))
                        return
                    if latest_usage or resolved_model:
                        u_out: dict = dict(latest_usage)
                        if resolved_model:
                            u_out["model"] = resolved_model
                        yield TurnStreamEvent(type="usage", data=u_out)
                    yield TurnStreamEvent(type="done")
                    return
        finally:
            await _kill_group()
            try:
                await asyncio.wait_for(proc.wait(), timeout=3.0)
            except Exception:
                pass


def build_codex_provider(config: BridgeConfig) -> ProviderProfile:
    fallback_cli_driver = CliStreamDriver(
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
    app_server_driver = CodexAppServerDriver(fallback_cli_driver, config)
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
        drivers=[app_server_driver],
    )
