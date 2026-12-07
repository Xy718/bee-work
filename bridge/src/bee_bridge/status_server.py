from __future__ import annotations

import asyncio
import json
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from typing import Any

from bee_bridge.config import BridgeConfig, serialize_config_summary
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


def _render_status_html(status: dict[str, Any]) -> str:
    conn = "已连接" if status["connected"] else "未连接"
    conn_color = "#16a34a" if status["connected"] else "#dc2626"
    rows = []
    for p in status.get("providers_report") or []:
        drivers_desc = ", ".join(
            f"{d['driver_id']} ({d['status']})" for d in p.get("drivers", [])
        )
        rows.append(
            f"<tr><td>{p['display_name']}</td><td>{'就绪' if p['available'] else '未就绪'}</td><td>{drivers_desc}</td></tr>"
        )
    turns_html = "".join(
        f"<li>{t.get('provider_id')} - {t.get('working_dir')} ({t.get('state')})</li>"
        for t in (status.get("active_turns") or {}).values()
    ) or "<li>暂无运行中任务</li>"

    return f"""<!doctype html>
<html lang="zh-CN">
<head>
<meta charset="utf-8" />
<meta http-equiv="refresh" content="5" />
<title>bee-bridge 状态</title>
<style>
  body {{ font-family: -apple-system, BlinkMacSystemFont, sans-serif; max-width: 820px; margin: 32px auto; padding: 0 16px; color: #111827; }}
  .badge {{ display: inline-block; padding: 3px 10px; border-radius: 999px; color: #fff; font-size: 12px; background: {conn_color}; }}
  table {{ width: 100%; border-collapse: collapse; margin-top: 12px; }}
  th, td {{ text-align: left; border-bottom: 1px solid #e5e7eb; padding: 8px; font-size: 13px; }}
  code {{ background: #f3f4f6; padding: 2px 6px; border-radius: 4px; }}
</style>
</head>
<body>
  <h2>bee-bridge 本地状态面板 <span class="badge">{conn}</span></h2>
  <p>服务端：<code>{status['config']['server_url']}</code></p>
  <p>设备名：<code>{status['config']['device_name']}</code></p>
  <p>授权目录：<code>{', '.join(status['config']['allowed_roots'])}</code></p>
  <p>最近心跳：{status.get('last_heartbeat_at') or '-'} {(' | 错误: ' + status['last_error']) if status.get('last_error') else ''}</p>
  <h3>个人 Agent 通道探测</h3>
  <table>
    <thead><tr><th>产品</th><th>状态</th><th>可用 Driver 通道</th></tr></thead>
    <tbody>{''.join(rows)}</tbody>
  </table>
  <h3>当前活跃任务</h3>
  <ul>{turns_html}</ul>
</body>
</html>"""


class LocalStatusServer:
    def __init__(
        self,
        config: BridgeConfig,
        state: BridgeRuntimeStatus,
        on_refresh_probe: Callable[[], Awaitable[None]] | None = None,
    ) -> None:
        self._config = config
        self._state = state
        self._on_refresh_probe = on_refresh_probe
        self._server: asyncio.Server | None = None

    def snapshot(self) -> dict[str, Any]:
        return {
            "connected": self._state.connected,
            "last_error": self._state.last_error,
            "last_heartbeat_at": self._state.last_heartbeat_at,
            "active_turns": self._state.active_turns,
            "providers_report": self._state.providers_report,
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
        if content_length > 0 and content_length < 1_000_000:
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
                    capabilities=CapabilityDescriptor(**{k: bool(v) for k, v in caps_raw.items() if hasattr(CapabilityDescriptor, k)}),
                )
                external_worker_registry.register(worker)
                resp_body = json.dumps({"ok": True, "worker_id": worker.worker_id}).encode("utf-8")
                await self._write_http(writer, "200 OK", "application/json", resp_body)
            except Exception as exc:
                resp_body = json.dumps({"error": str(exc)}).encode("utf-8")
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

        html = _render_status_html(self.snapshot()).encode("utf-8")
        await self._write_http(writer, "200 OK", "text/html; charset=utf-8", html)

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
