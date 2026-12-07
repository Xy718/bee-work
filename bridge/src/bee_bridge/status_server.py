from __future__ import annotations

import asyncio
import json
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from bee_bridge.config import DEFAULT_CONFIG_PATH, BridgeConfig, save_config, serialize_config_summary
from bee_bridge.drivers.base import CapabilityDescriptor
from bee_bridge.drivers.external_worker import RegisteredExternalWorker, external_worker_registry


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
        on_refresh_probe: Callable[[], Awaitable[None]] | None = None,
        list_all_local_sessions: Callable[[], list[dict[str, Any]]] | None = None,
        list_all_local_skills: Callable[[], list[dict[str, Any]]] | None = None,
        config_path: Path = DEFAULT_CONFIG_PATH,
    ) -> None:
        self._config = config
        self._state = state
        self._on_refresh_probe = on_refresh_probe
        self._list_all_local_sessions = list_all_local_sessions
        self._list_all_local_skills = list_all_local_skills
        self._config_path = config_path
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
            "local_sessions": self.get_sessions_with_share_state(),
            "local_skills": self.get_skills_with_share_state(),
            "config": serialize_config_summary(self._config),
        }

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
