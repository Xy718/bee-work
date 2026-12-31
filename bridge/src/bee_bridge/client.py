from __future__ import annotations

import asyncio
import json
import logging
import platform
import ssl
import uuid
from contextlib import AsyncExitStack
from datetime import UTC, datetime
from typing import Any
from urllib.parse import urlparse

import websockets

from bee_bridge import __version__
from bee_bridge.config import BridgeConfig
from bee_bridge.drivers.base import TurnRequest
from bee_bridge.fs_tools import (
    git_diff,
    git_status,
    list_directory,
    make_directory,
    read_text_file,
    write_attachment,
)
from bee_bridge.mailbox import (
    build_ephemeral_mcp_configs,
    extract_session_digest,
    sync_corridor_mailbox,
)
from bee_bridge.providers.registry import ProviderRegistry
from bee_bridge.security import PathAccessError, validate_path_in_roots
from bee_bridge.session_watcher import SessionWatchManager
from bee_bridge.skill_store import (
    augment_prompt_with_invoked_skills,
    discover_local_skills,
    ensure_builtin_skills_installed,
)
from bee_bridge.skill_sync import sync_skills_to_working_dir
from bee_bridge.status_server import BridgeRuntimeStatus, LocalStatusServer

logger = logging.getLogger(__name__)


def build_ws_target(server_url: str, connect_host: str | None = None) -> tuple[str, dict[str, Any]]:
    """构造 WebSocket 目标地址；当指定 connect_host 时保持原域名 URI/Host/SNI，底层 TCP 直连 connect_host。"""
    parsed = urlparse(server_url.rstrip("/"))
    scheme = "wss" if parsed.scheme == "https" else "ws"
    orig_host = parsed.hostname or "127.0.0.1"
    port = parsed.port or (443 if scheme == "wss" else 80)
    base_path = parsed.path.rstrip("/")
    ws_path = f"{base_path}/api/v1/bridge/ws"

    default_port = (scheme == "wss" and port == 443) or (scheme == "ws" and port == 80)
    host_header = orig_host if default_port else f"{orig_host}:{port}"
    ws_uri = f"{scheme}://{host_header}{ws_path}"

    kwargs: dict[str, Any] = {}
    if scheme == "wss":
        kwargs["ssl"] = ssl.create_default_context()
    if connect_host:
        kwargs["host"] = connect_host
        kwargs["port"] = port
        kwargs["proxy"] = None
        if scheme == "wss":
            kwargs["server_hostname"] = orig_host
    return ws_uri, kwargs


class BridgeClient:
    def __init__(self, config: BridgeConfig) -> None:
        self._config = config
        self._registry = ProviderRegistry(config)
        self._state = BridgeRuntimeStatus(server_url=config.server_url)
        self._status_server = LocalStatusServer(
            config,
            self._state,
            registry=self._registry,
            on_refresh_probe=self._refresh_probe,
            on_corridor_call=self._handle_local_corridor_call,
            list_all_local_sessions=lambda: self._list_local_sessions("", "", 40, shared_only=False),
            list_all_local_skills=lambda: [
                s.to_dict(include_content=False)
                for s in discover_local_skills(self._config, self._registry, shared_only=False, include_content=False)
            ],
        )
        self._watch_manager = SessionWatchManager(config, self._registry, on_external_turn=self._send_json)
        self._turn_cancels: dict[str, asyncio.Event] = {}
        self._session_locks: dict[tuple[str, str], asyncio.Lock] = {}
        self._pending_server_rpc: dict[str, asyncio.Future[dict[str, Any]]] = {}
        self._send_lock = asyncio.Lock()
        self._ws: Any = None
        self._stop_event = asyncio.Event()

    async def call_server_rpc(
        self,
        msg_type: str,
        payload: dict[str, Any],
        timeout: float = 180.0,
    ) -> dict[str, Any]:
        if self._ws is None or not self._state.connected:
            return {"ok": False, "error": "Bridge is not connected to bee-work server"}
        req_id = str(uuid.uuid4())
        loop = asyncio.get_running_loop()
        fut: asyncio.Future[dict[str, Any]] = loop.create_future()
        self._pending_server_rpc[req_id] = fut
        try:
            await self._send_json({"type": msg_type, "request_id": req_id, **payload})
            return await asyncio.wait_for(fut, timeout=timeout)
        except TimeoutError:
            return {"ok": False, "error": "Timed out waiting for corridor response from server"}
        except Exception as exc:
            return {"ok": False, "error": str(exc)}
        finally:
            self._pending_server_rpc.pop(req_id, None)

    async def _handle_local_corridor_call(self, payload: dict[str, Any]) -> dict[str, Any]:
        return await self.call_server_rpc("corridor.call", payload, timeout=180.0)

    def _get_session_lock(self, provider_id: str, external_session_id: str) -> asyncio.Lock:
        key = (provider_id, external_session_id)
        if key not in self._session_locks:
            self._session_locks[key] = asyncio.Lock()
        return self._session_locks[key]

    async def _send_json(self, payload: dict[str, Any]) -> None:
        if self._ws is None:
            return
        raw = json.dumps(payload, ensure_ascii=False)
        async with self._send_lock:
            if self._ws is not None:
                await self._ws.send(raw)

    async def _refresh_probe(self) -> None:
        if self._ws is not None:
            await self._send_hello()
        else:
            self._state.providers_report = await self._registry.probe_all()

    async def _send_hello(self) -> None:
        providers = await self._registry.probe_all()
        self._state.providers_report = providers
        await self._send_json(
            {
                "type": "bridge.hello",
                "device_name": self._config.device_name or platform.node(),
                "hostname": platform.node(),
                "os_type": platform.system().lower(),
                "arch": platform.machine(),
                "bridge_version": __version__,
                "allowed_roots": self._config.allowed_roots,
                "providers": providers,
            }
        )

    def _list_local_sessions(
        self,
        provider_id: str,
        working_dir: str,
        limit: int,
        *,
        shared_only: bool = True,
    ) -> list[dict[str, Any]]:
        items: list[dict[str, Any]] = []
        providers = (
            [p for p in [self._registry.get_provider(provider_id)] if p is not None]
            if provider_id
            else self._registry.list_providers()
        )
        for prov in providers:
            adapter = prov.session_adapter
            if not adapter or not adapter.supports_discovery:
                continue
            discovered = adapter.list_sessions(
                allowed_roots=self._config.allowed_roots,
                working_dir=working_dir,
                limit=limit,
            )
            for s in discovered:
                if shared_only and not self._config.is_session_shared(s.provider_id, s.external_session_id):
                    continue
                items.append(s.to_dict())
        items.sort(key=lambda x: str(x.get("updated_at") or ""), reverse=True)
        return items[:limit]

    async def _handle_turn_start(self, msg: dict[str, Any]) -> None:
        turn_id = str(msg["turn_id"])
        agent_profile_id = str(msg["agent_profile_id"])
        workspace_id = str(msg.get("workspace_id") or "")
        provider_id = str(msg["provider_id"])
        driver_id = msg.get("driver_id")
        working_dir = str(msg.get("working_dir") or "")
        ext_sid: str | None = str(msg.get("external_session_id") or "").strip() or None
        prompt_text = str(msg.get("prompt") or "")
        execution_mode = str(msg.get("execution_mode") or "trunk")
        is_shadow = execution_mode == "shadow_fork"
        corridor_context = msg.get("corridor_context") if isinstance(msg.get("corridor_context"), dict) else {}

        cancel_event = asyncio.Event()
        self._turn_cancels[turn_id] = cancel_event
        self._state.active_turns[turn_id] = {
            "turn_id": turn_id,
            "agent_profile_id": agent_profile_id,
            "provider_id": provider_id,
            "external_session_id": ext_sid,
            "working_dir": working_dir,
            "execution_mode": execution_mode,
            "state": "starting",
        }

        reply_parts: list[str] = []
        managed_started = False

        try:
            if ext_sid and not self._config.is_session_shared(provider_id, ext_sid):
                await self._send_json(
                    {
                        "type": "turn.event",
                        "turn_id": turn_id,
                        "agent_profile_id": agent_profile_id,
                        "event": {
                            "type": "error",
                            "content": f"Session '{ext_sid[:12]}' is not shared on this bridge client",
                            "data": {},
                        },
                    }
                )
                return

            if working_dir:
                target_dir = validate_path_in_roots(working_dir, self._config.allowed_roots)
                target_dir.mkdir(parents=True, exist_ok=True)
                working_dir = str(target_dir)
            elif self._config.allowed_roots:
                working_dir = self._config.allowed_roots[0]

            if working_dir and corridor_context:
                try:
                    sync_corridor_mailbox(
                        self._config,
                        working_dir,
                        {
                            **corridor_context,
                            "agent_profile_id": agent_profile_id,
                            "workspace_id": workspace_id,
                            "local_status_port": self._config.local_status_port,
                        },
                    )
                except Exception:
                    logger.debug("Failed to sync corridor mailbox for %s", working_dir, exc_info=True)

            selected = await self._registry.select_driver(provider_id, driver_id)
            if not selected:
                await self._send_json(
                    {
                        "type": "turn.event",
                        "turn_id": turn_id,
                        "agent_profile_id": agent_profile_id,
                        "event": {
                            "type": "error",
                            "content": f"No ready driver for provider '{provider_id}' on this device",
                            "data": {},
                        },
                    }
                )
                return

            _, driver = selected
            claude_mcp_json, codex_mcp_override = build_ephemeral_mcp_configs(
                agent_profile_id=agent_profile_id,
                workspace_id=workspace_id,
                working_dir=working_dir,
                local_status_port=self._config.local_status_port,
                execution_mode=execution_mode,
            )
            extra: dict[str, Any] = {}
            if is_shadow:
                digest = extract_session_digest(provider_id, ext_sid)
                if digest:
                    extra["session_digest"] = digest

            if "/" in prompt_text or "$" in prompt_text:
                try:
                    worker_skills = discover_local_skills(
                        self._config,
                        self._registry,
                        shared_only=False,
                        include_content=True,
                        provider_id=provider_id,
                        working_dir=working_dir,
                        include_builtins=True,
                    )
                    prompt_text = augment_prompt_with_invoked_skills(prompt_text, worker_skills)
                except Exception:
                    logger.debug("Skill prompt augmentation skipped", exc_info=True)

            req = TurnRequest(
                turn_id=turn_id,
                agent_profile_id=agent_profile_id,
                provider_id=provider_id,
                driver_id=driver.driver_id,
                model=str(msg.get("model") or ""),
                working_dir=working_dir,
                prompt=prompt_text,
                system_prompt=str(msg.get("system_prompt") or ""),
                external_session_id=ext_sid,
                permission_mode=str(msg.get("permission_mode") or "default"),
                execution_mode=execution_mode,
                ephemeral_mcp_json=claude_mcp_json,
                codex_mcp_override=codex_mcp_override,
                corridor_context=corridor_context,
                extra=extra,
            )

            async with AsyncExitStack() as stack:
                if not is_shadow:
                    if ext_sid:
                        await stack.enter_async_context(self._get_session_lock(provider_id, ext_sid))
                    self._watch_manager.begin_managed_turn(provider_id, ext_sid, prompt_text)
                    managed_started = bool(ext_sid)

                async for ev in driver.run_turn(req, cancel_event):
                    if ev.type == "state":
                        self._state.active_turns[turn_id]["state"] = ev.data.get("state", "running")
                    elif ev.type == "session_ref" and ev.content:
                        # 严守分身不变量：Shadow Fork 产生的临时会话 ID 绝不覆盖主工位的 external_session_id
                        if is_shadow:
                            continue
                        if not ext_sid:
                            ext_sid = ev.content
                            self._watch_manager.bind_managed_session_ref(provider_id, ext_sid, prompt_text)
                            managed_started = True
                    elif ev.type == "text_delta" and ev.content:
                        reply_parts.append(ev.content)

                    await self._send_json(
                        {
                            "type": "turn.event",
                            "turn_id": turn_id,
                            "agent_profile_id": agent_profile_id,
                            "driver_id": driver.driver_id,
                            "event": ev.to_dict(),
                        }
                    )
        except PathAccessError as exc:
            await self._send_json(
                {
                    "type": "turn.event",
                    "turn_id": turn_id,
                    "agent_profile_id": agent_profile_id,
                    "event": {"type": "error", "content": str(exc), "data": {}},
                }
            )
        except Exception as exc:
            logger.exception("Turn %s failed", turn_id)
            await self._send_json(
                {
                    "type": "turn.event",
                    "turn_id": turn_id,
                    "agent_profile_id": agent_profile_id,
                    "event": {"type": "error", "content": str(exc), "data": {}},
                }
            )
        finally:
            if managed_started and ext_sid:
                self._watch_manager.end_managed_turn(provider_id, ext_sid, "".join(reply_parts))
            self._turn_cancels.pop(turn_id, None)
            self._state.active_turns.pop(turn_id, None)

    async def _handle_message(self, raw: str) -> None:
        msg = json.loads(raw)
        msg_type = str(msg.get("type") or "")

        if msg_type == "turn.start":
            asyncio.create_task(self._handle_turn_start(msg))
        elif msg_type == "turn.cancel":
            turn_id = str(msg.get("turn_id") or "")
            ev = self._turn_cancels.get(turn_id)
            if ev:
                ev.set()
        elif msg_type == "probe.refresh":
            await self._send_hello()
        elif msg_type == "session.list":
            req_id = str(msg.get("request_id") or "")
            try:
                items = self._list_local_sessions(
                    provider_id=str(msg.get("provider_id") or ""),
                    working_dir=str(msg.get("working_dir") or ""),
                    limit=int(msg.get("limit") or 30),
                )
                await self._send_json({"type": "session.list_result", "request_id": req_id, "ok": True, "items": items})
            except Exception as exc:
                await self._send_json(
                    {"type": "session.list_result", "request_id": req_id, "ok": False, "error": str(exc)}
                )
        elif msg_type == "session.watch.sync":
            self._watch_manager.sync_bindings(list(msg.get("bindings") or []))
        elif msg_type == "skill.list":
            req_id = str(msg.get("request_id") or "")
            try:
                include_content = bool(msg.get("include_content", True))
                found_skills = discover_local_skills(
                    self._config,
                    self._registry,
                    shared_only=True,
                    include_content=include_content,
                    provider_id=str(msg.get("provider_id") or ""),
                    working_dir=str(msg.get("working_dir") or ""),
                    include_builtins=True,
                )
                slug_filter = str(msg.get("slug") or "").strip()
                if slug_filter:
                    found_skills = [s for s in found_skills if s.slug == slug_filter]
                await self._send_json(
                    {
                        "type": "skill.list_result",
                        "request_id": req_id,
                        "ok": True,
                        "items": [s.to_dict(include_content=include_content) for s in found_skills],
                    }
                )
            except Exception as exc:
                await self._send_json(
                    {"type": "skill.list_result", "request_id": req_id, "ok": False, "error": str(exc)}
                )
        elif msg_type == "skill.sync":
            req_id = str(msg.get("request_id") or "")
            try:
                res = sync_skills_to_working_dir(
                    config=self._config,
                    registry=self._registry,
                    provider_id=str(msg.get("provider_id") or "generic"),
                    working_dir=str(msg.get("working_dir") or ""),
                    skills=list(msg.get("skills") or []),
                    remove_slugs=list(msg.get("remove_slugs") or []),
                )
                await self._send_json({"type": "skill.sync_result", "request_id": req_id, "ok": True, "result": res})
            except Exception as exc:
                await self._send_json(
                    {"type": "skill.sync_result", "request_id": req_id, "ok": False, "error": str(exc)}
                )
        elif msg_type == "fs.list":
            req_id = str(msg.get("request_id") or "")
            try:
                res = list_directory(self._config, str(msg.get("path") or ""))
                await self._send_json({"type": "fs.response", "request_id": req_id, "ok": True, "result": res})
            except Exception as exc:
                await self._send_json({"type": "fs.response", "request_id": req_id, "ok": False, "error": str(exc)})
        elif msg_type == "fs.mkdir":
            req_id = str(msg.get("request_id") or "")
            try:
                res = make_directory(self._config, str(msg.get("path") or ""))
                await self._send_json({"type": "fs.response", "request_id": req_id, "ok": True, "result": res})
            except Exception as exc:
                await self._send_json({"type": "fs.response", "request_id": req_id, "ok": False, "error": str(exc)})
        elif msg_type == "fs.read":
            req_id = str(msg.get("request_id") or "")
            try:
                res = read_text_file(self._config, str(msg.get("path") or ""))
                await self._send_json({"type": "fs.response", "request_id": req_id, "ok": True, "result": res})
            except Exception as exc:
                await self._send_json({"type": "fs.response", "request_id": req_id, "ok": False, "error": str(exc)})
        elif msg_type == "fs.write_attachment":
            req_id = str(msg.get("request_id") or "")
            try:
                res = write_attachment(
                    self._config,
                    str(msg.get("working_dir") or ""),
                    str(msg.get("filename") or "clipboard.png"),
                    str(msg.get("content_base64") or ""),
                )
                await self._send_json({"type": "fs.response", "request_id": req_id, "ok": True, "result": res})
            except Exception as exc:
                await self._send_json({"type": "fs.response", "request_id": req_id, "ok": False, "error": str(exc)})
        elif msg_type == "fs.git_status":
            req_id = str(msg.get("request_id") or "")
            try:
                res = git_status(self._config, str(msg.get("path") or ""))
                await self._send_json({"type": "fs.response", "request_id": req_id, "ok": True, "result": res})
            except Exception as exc:
                await self._send_json({"type": "fs.response", "request_id": req_id, "ok": False, "error": str(exc)})
        elif msg_type == "fs.git_diff":
            req_id = str(msg.get("request_id") or "")
            try:
                res = git_diff(
                    self._config,
                    str(msg.get("path") or ""),
                    str(msg.get("file_path") or ""),
                )
                await self._send_json({"type": "fs.response", "request_id": req_id, "ok": True, "result": res})
            except Exception as exc:
                await self._send_json({"type": "fs.response", "request_id": req_id, "ok": False, "error": str(exc)})
        elif msg_type == "corridor.call_result":
            req_id = str(msg.get("request_id") or "")
            fut = self._pending_server_rpc.get(req_id)
            if fut and not fut.done():
                fut.set_result(msg)
        elif msg_type == "corridor.sync_context":
            try:
                sync_corridor_mailbox(
                    self._config,
                    str(msg.get("working_dir") or ""),
                    {
                        **(msg.get("corridor_context") if isinstance(msg.get("corridor_context"), dict) else {}),
                        "agent_profile_id": str(msg.get("agent_profile_id") or ""),
                        "workspace_id": str(msg.get("workspace_id") or ""),
                        "local_status_port": self._config.local_status_port,
                    },
                )
            except Exception:
                logger.debug("Failed to handle corridor.sync_context", exc_info=True)

    async def _heartbeat_loop(self) -> None:
        while not self._stop_event.is_set() and self._ws is not None:
            await asyncio.sleep(self._config.heartbeat_interval_s)
            if self._ws is None:
                break
            now_iso = datetime.now(UTC).isoformat()
            self._state.last_heartbeat_at = now_iso
            await self._send_json(
                {
                    "type": "bridge.heartbeat",
                    "timestamp": now_iso,
                    "active_turns": list(self._state.active_turns.values()),
                }
            )

    async def run_forever(self) -> None:
        ensure_builtin_skills_installed()
        await self._status_server.start()
        self._watch_manager.start()
        backoff = 1
        ws_uri, connect_kwargs = build_ws_target(self._config.server_url, self._config.connect_host)
        headers = dict(connect_kwargs.pop("additional_headers", {}))
        headers["Authorization"] = f"Bearer {self._config.token}"
        connect_kwargs["additional_headers"] = headers

        try:
            while not self._stop_event.is_set():
                try:
                    logger.info("Connecting to %s (connect_host=%s)", ws_uri, self._config.connect_host or "-")
                    async with websockets.connect(ws_uri, ping_interval=20, ping_timeout=20, **connect_kwargs) as ws:
                        self._ws = ws
                        self._state.connected = True
                        self._state.last_error = ""
                        backoff = 1
                        await self._send_hello()
                        hb_task = asyncio.create_task(self._heartbeat_loop())
                        try:
                            async for raw in ws:
                                if isinstance(raw, str):
                                    await self._handle_message(raw)
                        finally:
                            hb_task.cancel()
                            self._ws = None
                            self._state.connected = False
                            for pending_fut in list(self._pending_server_rpc.values()):
                                if not pending_fut.done():
                                    pending_fut.set_result({"ok": False, "error": "Bridge WebSocket disconnected"})
                            self._pending_server_rpc.clear()
                except Exception as exc:
                    self._ws = None
                    self._state.connected = False
                    self._state.last_error = str(exc)
                    logger.warning("Bridge connection closed (%s), retrying in %ss...", exc, backoff)
                    await asyncio.sleep(backoff)
                    backoff = min(backoff * 2, 30)
        finally:
            await self._watch_manager.stop()
            await self._status_server.stop()
