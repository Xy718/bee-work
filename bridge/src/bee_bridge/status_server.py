from __future__ import annotations

import asyncio
import json
import re
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import TYPE_CHECKING, Any

from bee_bridge.config import (
    DEFAULT_CONFIG_PATH,
    BridgeConfig,
    build_enhanced_env,
    save_config,
    serialize_config_summary,
)
from bee_bridge.drivers.base import CapabilityDescriptor
from bee_bridge.drivers.external_worker import RegisteredExternalWorker, external_worker_registry

if TYPE_CHECKING:
    from bee_bridge.providers.registry import ProviderRegistry

_ANSI_ESCAPE_RE = re.compile(r"\x1b\[[0-9;?]*[A-Za-z]|\x1b\][^\x07]*\x07")


@dataclass
class BridgeRuntimeStatus:
    connected: bool = False
    server_url: str = ""
    last_error: str = ""
    last_heartbeat_at: str = ""
    active_turns: dict[str, dict[str, Any]] = field(default_factory=dict)
    providers_report: list[dict[str, Any]] = field(default_factory=list)


class LocalStatusServer:
    """本地环回 JSON IPC 服务（仅供原生桌面端 BeeBridge.app 与本机 Worker 通信，不提供 Web 页面）。"""

    def __init__(
        self,
        config: BridgeConfig,
        state: BridgeRuntimeStatus,
        registry: ProviderRegistry | None = None,
        on_refresh_probe: Callable[[], Awaitable[None]] | None = None,
        list_all_local_sessions: Callable[[], list[dict[str, Any]]] | None = None,
        list_all_local_skills: Callable[[], list[dict[str, Any]]] | None = None,
        config_path: Path = DEFAULT_CONFIG_PATH,
    ) -> None:
        self._config = config
        self._state = state
        self._registry = registry
        self._on_refresh_probe = on_refresh_probe
        self._list_all_local_sessions = list_all_local_sessions
        self._list_all_local_skills = list_all_local_skills
        self._config_path = config_path
        self._cli_install_jobs: dict[str, dict[str, Any]] = {}
        self._cli_install_tasks: dict[str, asyncio.Task[None]] = {}
        self._server: asyncio.Server | None = None

    def get_sessions_with_share_state(self) -> list[dict[str, Any]]:
        if self._list_all_local_sessions is None:
            return []
        out: list[dict[str, Any]] = []
        for item in self._list_all_local_sessions():
            pid = str(item.get("provider_id") or "")
            sid = str(item.get("external_session_id") or "")
            out.append({**item, "shared": self._config.is_session_shared(pid, sid)})
        return out

    def get_skills_with_share_state(self) -> list[dict[str, Any]]:
        if self._list_all_local_skills is None:
            return []
        out: list[dict[str, Any]] = []
        for item in self._list_all_local_skills():
            slug = str(item.get("slug") or "")
            out.append({**item, "shared": self._config.is_skill_shared(slug)})
        return out

    def snapshot(self) -> dict[str, Any]:
        return {
            "connected": self._state.connected,
            "last_error": self._state.last_error,
            "last_heartbeat_at": self._state.last_heartbeat_at,
            "active_turns": self._state.active_turns,
            "providers_report": self._state.providers_report,
            "cli_install_jobs": self._cli_install_jobs,
            "local_sessions": self.get_sessions_with_share_state(),
            "local_skills": self.get_skills_with_share_state(),
            "config": serialize_config_summary(self._config),
        }

    async def _run_cli_install_job(self, provider_id: str, cli_label: str, script: str) -> None:
        job = self._cli_install_jobs[provider_id]
        env = build_enhanced_env(self._config.extra_paths, self._config.extra_env)
        env["NONINTERACTIVE"] = "1"

        def _append_log(chunk: str) -> None:
            cleaned = _ANSI_ESCAPE_RE.sub("", chunk).replace("\r\n", "\n").replace("\r", "\n")
            if not cleaned:
                return
            combined = str(job.get("log") or "") + cleaned
            job["log"] = combined[-16_000:]
            job["updated_at"] = datetime.now(UTC).isoformat()

        try:
            proc = await asyncio.create_subprocess_exec(
                "/bin/bash",
                "-c",
                script,
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.STDOUT,
                env=env,
            )
            assert proc.stdout is not None
            while True:
                raw_line = await proc.stdout.readline()
                if not raw_line:
                    break
                _append_log(raw_line.decode("utf-8", errors="replace"))

            rc = await proc.wait()
            job["exit_code"] = rc
            if rc == 0:
                if self._on_refresh_probe is not None:
                    await self._on_refresh_probe()
                _append_log(f"\n[{cli_label}] 安装/更新成功，通道状态已自动刷新。\n")
                job["status"] = "succeeded"
            else:
                _append_log(f"\n[{cli_label}] 安装/更新失败 (退出码 {rc})。\n")
                job["status"] = "failed"
        except Exception as exc:
            _append_log(f"\n[{cli_label}] 执行异常: {exc}\n")
            job["status"] = "failed"
            job["exit_code"] = -1

    async def _handle_client(self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        try:
            raw_head = await asyncio.wait_for(reader.readuntil(b"\r\n\r\n"), timeout=5)
        except Exception:
            writer.close()
            return

        head_text = raw_head.decode("utf-8", errors="replace")
        lines = head_text.split("\r\n")
        if not lines:
            writer.close()
            return
        parts = lines[0].split(" ")
        method = parts[0] if len(parts) > 0 else "GET"
        path = parts[1].split("?")[0] if len(parts) > 1 else "/"

        content_length = 0
        for line in lines[1:]:
            if line.lower().startswith("content-length:"):
                try:
                    content_length = int(line.split(":", 1)[1].strip())
                except ValueError:
                    content_length = 0

        body_bytes = b""
        if 0 < content_length < 1_000_000:
            body_bytes = await reader.readexactly(content_length)

        if method == "POST" and path == "/api/local/workers/register":
            try:
                payload = json.loads(body_bytes.decode("utf-8"))
                caps_raw = payload.get("capabilities") or {}
                worker = RegisteredExternalWorker(
                    worker_id=str(payload["worker_id"]),
                    provider_id=str(payload["provider_id"]),
                    callback_url=str(payload["callback_url"]),
                    models=list(payload.get("models") or []),
                    capabilities=CapabilityDescriptor(
                        **{k: bool(v) for k, v in caps_raw.items() if hasattr(CapabilityDescriptor, k)}
                    ),
                )
                external_worker_registry.register(worker)
                resp_body = json.dumps({"ok": True, "worker_id": worker.worker_id}).encode("utf-8")
                await self._write_http(writer, "200 OK", "application/json", resp_body)
            except Exception as exc:
                resp_body = json.dumps({"error": str(exc)}).encode("utf-8")
                await self._write_http(writer, "400 Bad Request", "application/json", resp_body)
            return

        if method == "GET" and path == "/api/local/sessions":
            resp_body = json.dumps(
                {"mode": self._config.session_share_mode, "items": self.get_sessions_with_share_state()},
                ensure_ascii=False,
            ).encode("utf-8")
            await self._write_http(writer, "200 OK", "application/json; charset=utf-8", resp_body)
            return

        if method == "POST" and path == "/api/local/sessions/share":
            try:
                payload = json.loads(body_bytes.decode("utf-8") or "{}")
                if payload.get("mode") in ("all", "allowlist"):
                    self._config.session_share_mode = str(payload["mode"])
                if payload.get("external_session_id"):
                    self._config.set_session_shared(
                        str(payload.get("provider_id") or ""),
                        str(payload["external_session_id"]),
                        bool(payload.get("shared", True)),
                    )
                for entry in payload.get("items") or []:
                    if isinstance(entry, dict) and entry.get("external_session_id"):
                        self._config.set_session_shared(
                            str(entry.get("provider_id") or ""),
                            str(entry["external_session_id"]),
                            bool(entry.get("shared", True)),
                        )
                save_config(self._config, self._config_path)
                resp_body = json.dumps(
                    {
                        "ok": True,
                        "mode": self._config.session_share_mode,
                        "items": self.get_sessions_with_share_state(),
                    },
                    ensure_ascii=False,
                ).encode("utf-8")
                await self._write_http(writer, "200 OK", "application/json; charset=utf-8", resp_body)
            except Exception as exc:
                resp_body = json.dumps({"ok": False, "error": str(exc)}).encode("utf-8")
                await self._write_http(writer, "400 Bad Request", "application/json", resp_body)
            return

        if method == "GET" and path == "/api/local/skills":
            resp_body = json.dumps(
                {"mode": self._config.skill_share_mode, "items": self.get_skills_with_share_state()},
                ensure_ascii=False,
            ).encode("utf-8")
            await self._write_http(writer, "200 OK", "application/json; charset=utf-8", resp_body)
            return

        if method == "POST" and path == "/api/local/skills/share":
            try:
                payload = json.loads(body_bytes.decode("utf-8") or "{}")
                if payload.get("mode") in ("all", "allowlist"):
                    self._config.skill_share_mode = str(payload["mode"])
                if payload.get("slug"):
                    self._config.set_skill_shared(
                        str(payload["slug"]),
                        bool(payload.get("shared", True)),
                    )
                for entry in payload.get("items") or []:
                    if isinstance(entry, dict) and entry.get("slug"):
                        self._config.set_skill_shared(
                            str(entry["slug"]),
                            bool(entry.get("shared", True)),
                        )
                save_config(self._config, self._config_path)
                resp_body = json.dumps(
                    {
                        "ok": True,
                        "mode": self._config.skill_share_mode,
                        "items": self.get_skills_with_share_state(),
                    },
                    ensure_ascii=False,
                ).encode("utf-8")
                await self._write_http(writer, "200 OK", "application/json; charset=utf-8", resp_body)
            except Exception as exc:
                resp_body = json.dumps({"ok": False, "error": str(exc)}).encode("utf-8")
                await self._write_http(writer, "400 Bad Request", "application/json", resp_body)
            return

        if method == "POST" and path == "/api/local/config":
            try:
                payload = json.loads(body_bytes.decode("utf-8") or "{}")
                if isinstance(payload.get("device_name"), str):
                    name = payload["device_name"].strip()
                    if name:
                        self._config.device_name = name
                if isinstance(payload.get("server_url"), str):
                    srv = payload["server_url"].strip().rstrip("/")
                    if srv:
                        self._config.server_url = srv
                if isinstance(payload.get("token"), str) and payload["token"].strip():
                    self._config.token = payload["token"].strip()
                if isinstance(payload.get("allowed_roots"), list):
                    roots = [
                        str(Path(str(p).strip()).expanduser())
                        for p in payload["allowed_roots"]
                        if str(p).strip()
                    ]
                    if roots:
                        self._config.allowed_roots = list(dict.fromkeys(roots))
                if isinstance(payload.get("extra_skill_dirs"), list):
                    sdirs = [
                        str(Path(str(p).strip()).expanduser())
                        for p in payload["extra_skill_dirs"]
                        if str(p).strip()
                    ]
                    self._config.extra_skill_dirs = list(dict.fromkeys(sdirs))
                save_config(self._config, self._config_path)
                resp_body = json.dumps(
                    {"ok": True, "config": serialize_config_summary(self._config)},
                    ensure_ascii=False,
                ).encode("utf-8")
                await self._write_http(writer, "200 OK", "application/json; charset=utf-8", resp_body)
            except Exception as exc:
                resp_body = json.dumps({"ok": False, "error": str(exc)}).encode("utf-8")
                await self._write_http(writer, "400 Bad Request", "application/json", resp_body)
            return

        if method == "POST" and path == "/api/local/cli/install":
            try:
                payload = json.loads(body_bytes.decode("utf-8") or "{}")
                provider_id = str(payload.get("provider_id") or "").strip()
                provider = self._registry.get_provider(provider_id) if self._registry else None
                if provider is None or not provider.cli_install_cmd:
                    resp_body = json.dumps(
                        {"ok": False, "error": f"Provider '{provider_id}' does not support automated CLI install"},
                        ensure_ascii=False,
                    ).encode("utf-8")
                    await self._write_http(writer, "400 Bad Request", "application/json; charset=utf-8", resp_body)
                    return

                existing = self._cli_install_tasks.get(provider_id)
                if existing is not None and not existing.done():
                    resp_body = json.dumps(
                        {"ok": True, "already_running": True, "job": self._cli_install_jobs[provider_id]},
                        ensure_ascii=False,
                    ).encode("utf-8")
                    await self._write_http(writer, "200 OK", "application/json; charset=utf-8", resp_body)
                    return

                label = provider.cli_label or f"{provider.display_name} CLI"
                self._cli_install_jobs[provider_id] = {
                    "provider_id": provider_id,
                    "cli_label": label,
                    "status": "running",
                    "log": f"正在安装或更新最新 {label}...\n",
                    "exit_code": None,
                    "updated_at": datetime.now(UTC).isoformat(),
                }
                self._cli_install_tasks[provider_id] = asyncio.create_task(
                    self._run_cli_install_job(provider_id, label, provider.cli_install_cmd)
                )
                resp_body = json.dumps(
                    {"ok": True, "job": self._cli_install_jobs[provider_id]},
                    ensure_ascii=False,
                ).encode("utf-8")
                await self._write_http(writer, "200 OK", "application/json; charset=utf-8", resp_body)
            except Exception as exc:
                resp_body = json.dumps({"ok": False, "error": str(exc)}).encode("utf-8")
                await self._write_http(writer, "400 Bad Request", "application/json", resp_body)
            return

        if method == "POST" and path == "/api/local/probe-refresh":
            if self._on_refresh_probe is not None:
                try:
                    await self._on_refresh_probe()
                except Exception as exc:
                    resp_body = json.dumps({"ok": False, "error": str(exc)}).encode("utf-8")
                    await self._write_http(writer, "500 Internal Server Error", "application/json", resp_body)
                    return
            resp_body = json.dumps({"ok": True}).encode("utf-8")
            await self._write_http(writer, "200 OK", "application/json", resp_body)
            return

        if path == "/status":
            resp_body = json.dumps(self.snapshot(), ensure_ascii=False, indent=2).encode("utf-8")
            await self._write_http(writer, "200 OK", "application/json; charset=utf-8", resp_body)
            return

        resp_body = json.dumps(
            {"ok": True, "service": "bee-bridge-local-ipc", "ui": "BeeBridge.app"},
            ensure_ascii=False,
        ).encode("utf-8")
        await self._write_http(writer, "200 OK", "application/json; charset=utf-8", resp_body)

    async def _write_http(
        self,
        writer: asyncio.StreamWriter,
        status_line: str,
        content_type: str,
        body: bytes,
    ) -> None:
        headers = (
            f"HTTP/1.1 {status_line}\r\n"
            f"Content-Type: {content_type}\r\n"
            f"Content-Length: {len(body)}\r\n"
            f"Connection: close\r\n\r\n"
        ).encode()
        writer.write(headers + body)
        await writer.drain()
        writer.close()

    async def start(self) -> None:
        self._server = await asyncio.start_server(
            self._handle_client,
            host="127.0.0.1",
            port=self._config.local_status_port,
        )

    async def stop(self) -> None:
        if self._server:
            self._server.close()
            await self._server.wait_closed()
