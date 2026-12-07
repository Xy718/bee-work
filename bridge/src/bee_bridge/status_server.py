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


def _escape_html(raw: str) -> str:
    return (raw or "").replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")


def _render_status_html(
    status: dict[str, Any],
    sessions: list[dict[str, Any]],
    skills: list[dict[str, Any]],
) -> str:
    conn = "在线" if status["connected"] else "离线"
    conn_color = "#10b981" if status["connected"] else "#ef4444"
    sess_mode = status["config"].get("session_share_mode") or "all"
    skill_mode = status["config"].get("skill_share_mode") or "all"
    shared_sess_count = sum(1 for s in sessions if s.get("shared"))
    shared_skill_count = sum(1 for sk in skills if sk.get("shared"))

    session_rows = []
    for s in sessions:
        sid = str(s.get("external_session_id") or "")
        prov = _escape_html(str(s.get("provider_id") or ""))
        title = _escape_html(str(s.get("title") or sid[:8]))
        cwd = _escape_html(str(s.get("working_dir") or ""))
        checked = "checked" if s.get("shared") else ""
        session_rows.append(
            f"""<tr>
              <td><input type="checkbox" {checked} onchange="toggleSession('{prov}', '{sid}', this.checked)" /></td>
              <td><span class="tag">{prov}</span></td>
              <td><div class="title">{title}</div><div class="sub">{cwd}</div></td>
              <td class="mono">#{sid[:8]}</td>
            </tr>"""
        )
    sessions_body = "".join(session_rows) or '<tr><td colspan="4" class="empty">白名单目录下暂无本地会话</td></tr>'

    skill_rows = []
    for sk in skills:
        slug = _escape_html(str(sk.get("slug") or ""))
        name = _escape_html(str(sk.get("name") or slug))
        desc = _escape_html(str(sk.get("description") or ""))
        scopes = ", ".join(_escape_html(str(x)) for x in (sk.get("scopes") or []))
        checked = "checked" if sk.get("shared") else ""
        skill_rows.append(
            f"""<tr>
              <td><input type="checkbox" {checked} onchange="toggleSkill('{slug}', this.checked)" /></td>
              <td><span class="tag">{scopes or 'local'}</span></td>
              <td><div class="title">{name} <span class="mono" style="color:#71717a;">({slug})</span></div><div class="sub">{desc}</div></td>
            </tr>"""
        )
    skills_body = "".join(skill_rows) or '<tr><td colspan="3" class="empty">未扫描到本机 SKILL.md 技能</td></tr>'

    return f"""<!doctype html>
<html lang="zh-CN">
<head>
<meta charset="utf-8" />
<title>bee-bridge 本地控制面板</title>
<style>
  body {{ font-family: -apple-system, BlinkMacSystemFont, sans-serif; background: #0a0a0b; color: #f4f4f5; max-width: 880px; margin: 32px auto; padding: 0 18px 48px; }}
  .header {{ display: flex; align-items: center; justify-content: space-between; border-bottom: 1px solid #27272a; padding-bottom: 14px; }}
  .badge {{ display: inline-block; padding: 2px 10px; border-radius: 6px; color: #0a0a0b; font-weight: 600; font-size: 12px; background: {conn_color}; }}
  .card {{ background: #141416; border: 1px solid #27272a; border-radius: 8px; padding: 16px; margin-top: 16px; }}
  .meta {{ font-size: 12px; color: #a1a1aa; display: flex; gap: 18px; flex-wrap: wrap; }}
  code, .mono {{ font-family: ui-monospace, SFMono-Regular, monospace; font-size: 12px; color: #d4d4d8; }}
  .toolbar {{ display: flex; align-items: center; justify-content: space-between; margin-bottom: 12px; gap: 12px; flex-wrap: wrap; }}
  select {{ background: #18181b; color: #f4f4f5; border: 1px solid #3f3f46; border-radius: 6px; padding: 5px 10px; font-size: 12px; }}
  table {{ width: 100%; border-collapse: collapse; }}
  th, td {{ text-align: left; border-bottom: 1px solid #222226; padding: 9px 6px; font-size: 13px; vertical-align: top; }}
  th {{ color: #71717a; font-size: 11px; font-weight: 500; }}
  .tag {{ background: #27272a; color: #fbbf24; padding: 2px 7px; border-radius: 4px; font-family: monospace; font-size: 11px; }}
  .title {{ color: #f4f4f5; font-weight: 500; }}
  .sub {{ color: #71717a; font-size: 12px; margin-top: 2px; line-height: 1.4; }}
  .empty {{ text-align: center; color: #71717a; padding: 24px; }}
  input[type="checkbox"] {{ accent-color: #f59e0b; width: 15px; height: 15px; cursor: pointer; margin-top: 2px; }}
</style>
</head>
<body>
  <div class="header">
    <div style="display:flex;align-items:center;gap:10px;">
      <strong style="font-size:16px;">bee-bridge</strong>
      <span class="badge">{conn}</span>
    </div>
    <span class="mono">{status['config']['server_url']}</span>
  </div>

  <div class="card">
    <div class="meta">
      <span>节点: <code>{status['config']['device_name']}</code></span>
      <span>授权目录: <code>{', '.join(status['config']['allowed_roots'])}</code></span>
    </div>
  </div>

  <div class="card">
    <div class="toolbar">
      <div>
        <strong style="font-size:14px;">允许作为工蜂分享到蜂巢的本机 Session</strong>
        <span class="mono" style="color:#fbbf24;margin-left:8px;">{shared_sess_count} / {len(sessions)} 已分享</span>
      </div>
      <select onchange="setSessionShareMode(this.value)">
        <option value="all" {'selected' if sess_mode == 'all' else ''}>默认分享白名单目录下全部会话</option>
        <option value="allowlist" {'selected' if sess_mode == 'allowlist' else ''}>仅分享手动勾选的会话</option>
      </select>
    </div>
    <table>
      <thead><tr><th style="width:42px;">分享</th><th style="width:90px;">Agent</th><th>会话摘要与目录</th><th style="width:95px;">ID</th></tr></thead>
      <tbody>{sessions_body}</tbody>
    </table>
  </div>

  <div class="card">
    <div class="toolbar">
      <div>
        <strong style="font-size:14px;">允许共享到蜂巢的本机 Skill</strong>
        <span class="mono" style="color:#fbbf24;margin-left:8px;">{shared_skill_count} / {len(skills)} 已共享</span>
      </div>
      <select onchange="setSkillShareMode(this.value)">
        <option value="all" {'selected' if skill_mode == 'all' else ''}>默认共享本机全部技能</option>
        <option value="allowlist" {'selected' if skill_mode == 'allowlist' else ''}>仅共享手动勾选的技能</option>
      </select>
    </div>
    <table>
      <thead><tr><th style="width:42px;">共享</th><th style="width:120px;">归属环境</th><th>技能名称与说明</th></tr></thead>
      <tbody>{skills_body}</tbody>
    </table>
  </div>

<script>
async function toggleSession(provider_id, external_session_id, shared) {{
  await fetch('/api/local/sessions/share', {{
    method: 'POST',
    headers: {{ 'Content-Type': 'application/json' }},
    body: JSON.stringify({{ provider_id, external_session_id, shared }})
  }});
  location.reload();
}}
async function setSessionShareMode(mode) {{
  await fetch('/api/local/sessions/share', {{
    method: 'POST',
    headers: {{ 'Content-Type': 'application/json' }},
    body: JSON.stringify({{ mode }})
  }});
  location.reload();
}}
async function toggleSkill(slug, shared) {{
  await fetch('/api/local/skills/share', {{
    method: 'POST',
    headers: {{ 'Content-Type': 'application/json' }},
    body: JSON.stringify({{ slug, shared }})
  }});
  location.reload();
}}
async function setSkillShareMode(mode) {{
  await fetch('/api/local/skills/share', {{
    method: 'POST',
    headers: {{ 'Content-Type': 'application/json' }},
    body: JSON.stringify({{ mode }})
  }});
  location.reload();
}}
</script>
</body>
</html>"""


class LocalStatusServer:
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
            "local_sessions": self.get_sessions_with_share_state()[:20],
            "local_skills": self.get_skills_with_share_state()[:40],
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
                save_config(self._config, self._config_path)
                resp_body = json.dumps(
                    {"ok": True, "mode": self._config.session_share_mode, "items": self.get_sessions_with_share_state()},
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
                save_config(self._config, self._config_path)
                resp_body = json.dumps(
                    {"ok": True, "mode": self._config.skill_share_mode, "items": self.get_skills_with_share_state()},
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

        html = _render_status_html(
            self.snapshot(),
            self.get_sessions_with_share_state(),
            self.get_skills_with_share_state(),
        ).encode("utf-8")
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
