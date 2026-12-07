from __future__ import annotations

import asyncio
import json
import logging
import platform
import ssl
from datetime import UTC, datetime
from typing import Any
from urllib.parse import urlparse

import websockets

from bee_bridge import __version__
from bee_bridge.config import BridgeConfig
from bee_bridge.drivers.base import TurnRequest
from bee_bridge.fs_tools import list_directory, read_text_file
from bee_bridge.providers.registry import ProviderRegistry
from bee_bridge.security import PathAccessError, validate_path_in_roots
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
        self._status_server = LocalStatusServer(config, self._state, on_refresh_probe=self._refresh_probe)
        self._turn_cancels: dict[str, asyncio.Event] = {}
        self._send_lock = asyncio.Lock()
        self._ws: Any = None
        self._stop_event = asyncio.Event()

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

    async def _handle_turn_start(self, msg: dict[str, Any]) -> None:
        turn_id = str(msg["turn_id"])
        agent_profile_id = str(msg["agent_profile_id"])
        provider_id = str(msg["provider_id"])
        driver_id = msg.get("driver_id")
        working_dir = str(msg.get("working_dir") or "")

        cancel_event = asyncio.Event()
        self._turn_cancels[turn_id] = cancel_event
        self._state.active_turns[turn_id] = {
            "turn_id": turn_id,
            "agent_profile_id": agent_profile_id,
            "provider_id": provider_id,
            "working_dir": working_dir,
            "state": "starting",
        }

        try:
            if working_dir:
                validate_path_in_roots(working_dir, self._config.allowed_roots)
            elif self._config.allowed_roots:
                working_dir = self._config.allowed_roots[0]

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
            req = TurnRequest(
                turn_id=turn_id,
                agent_profile_id=agent_profile_id,
                provider_id=provider_id,
                driver_id=driver.driver_id,
                model=str(msg.get("model") or ""),
                working_dir=working_dir,
                prompt=str(msg.get("prompt") or ""),
                system_prompt=str(msg.get("system_prompt") or ""),
                external_session_id=msg.get("external_session_id"),
                permission_mode=str(msg.get("permission_mode") or "default"),
            )

            async for ev in driver.run_turn(req, cancel_event):
                if ev.type == "state":
                    self._state.active_turns[turn_id]["state"] = ev.data.get("state", "running")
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
        elif msg_type == "fs.read":
            req_id = str(msg.get("request_id") or "")
            try:
                res = read_text_file(self._config, str(msg.get("path") or ""))
                await self._send_json({"type": "fs.response", "request_id": req_id, "ok": True, "result": res})
            except Exception as exc:
                await self._send_json({"type": "fs.response", "request_id": req_id, "ok": False, "error": str(exc)})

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
        await self._status_server.start()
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
                except Exception as exc:
                    self._ws = None
                    self._state.connected = False
                    self._state.last_error = str(exc)
                    logger.warning("Bridge connection closed (%s), retrying in %ss...", exc, backoff)
                    await asyncio.sleep(backoff)
                    backoff = min(backoff * 2, 30)
        finally:
            await self._status_server.stop()
