from __future__ import annotations

import hashlib
import json
import re
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Protocol

from bee_bridge.security import PathAccessError, validate_path_in_roots


def _is_path_allowed(raw_path: str, allowed_roots: list[str], filter_dir: str = "") -> bool:
    if not raw_path:
        return False
    try:
        resolved = validate_path_in_roots(raw_path, allowed_roots)
    except PathAccessError:
        return False
    if filter_dir and filter_dir.strip():
        try:
            f_path = Path(filter_dir).expanduser().resolve()
            if resolved != f_path and not resolved.is_relative_to(f_path) and not f_path.is_relative_to(resolved):
                return False
        except Exception:
            return False
    return True


def _clean_summary(text: str, max_len: int = 72) -> str:
    compact = " ".join((text or "").strip().split())
    if len(compact) <= max_len:
        return compact
    return compact[: max_len - 1] + "…"


def _is_codex_system_wrapper(text: str) -> bool:
    stripped = (text or "").lstrip()
    if not stripped:
        return True
    prefixes = (
        "<environment_context",
        "<permissions",
        "<AGENTS.md",
        "# AGENTS.md",
        "<subagent_notification",
        "<turn_aborted",
        "[System Instructions]",
    )
    return stripped.startswith(prefixes)


def _is_claude_internal_command(text: str) -> bool:
    stripped = (text or "").lstrip()
    if not stripped:
        return True
    prefixes = (
        "<local-command-",
        "<command-name>",
        "<command-message>",
        "<system-reminder>",
    )
    return stripped.startswith(prefixes)


@dataclass
class DiscoveredSession:
    external_session_id: str
    provider_id: str
    title: str
    working_dir: str
    updated_at: str
    git_branch: str = ""

    def to_dict(self) -> dict[str, Any]:
        return {
            "external_session_id": self.external_session_id,
            "provider_id": self.provider_id,
            "title": self.title,
            "working_dir": self.working_dir,
            "updated_at": self.updated_at,
            "git_branch": self.git_branch,
        }


@dataclass
class ExternalSessionRecord:
    record_id: str
    role: str  # "human" | "agent"
    content: str
    timestamp: str = ""
    model: str = ""


class SessionStoreAdapter(Protocol):
    supports_discovery: bool
    supports_watch: bool

    def list_sessions(
        self,
        allowed_roots: list[str],
        working_dir: str = "",
        limit: int = 30,
    ) -> list[DiscoveredSession]: ...

    def resolve_watch_file(
        self,
        external_session_id: str,
        allowed_roots: list[str],
        working_dir: str = "",
    ) -> Path | None: ...

    def parse_incremental_lines(
        self,
        lines: list[str],
        seen_ids: set[str],
    ) -> list[ExternalSessionRecord]: ...


class ClaudeJsonlSessionAdapter:
    """扫描与增量解析 ~/.claude/projects 下的原生 Claude Code JSONL 会话。"""

    supports_discovery = True
    supports_watch = True

    def __init__(self, base_dir: Path | None = None) -> None:
        self._base_dir = base_dir or (Path.home() / ".claude" / "projects")

    def _iter_session_files(self) -> list[Path]:
        if not self._base_dir.exists():
            return []
        candidates = [
            p
            for p in self._base_dir.rglob("*.jsonl")
            if p.is_file() and "subagents" not in p.parts
        ]
        candidates.sort(key=lambda p: p.stat().st_mtime, reverse=True)
        return candidates

    @staticmethod
    def _extract_claude_user_text(msg_obj: dict[str, Any]) -> str:
        content = msg_obj.get("content")
        if isinstance(content, str):
            text = content.strip()
            return "" if _is_claude_internal_command(text) else text
        if isinstance(content, list):
            if any(isinstance(b, dict) and b.get("type") == "tool_result" for b in content):
                return ""
            parts = [
                str(b.get("text") or "").strip()
                for b in content
                if isinstance(b, dict) and b.get("type") == "text" and b.get("text")
            ]
            joined = "\n".join(p for p in parts if p and not _is_claude_internal_command(p)).strip()
            return joined
        return ""

    def list_sessions(
        self,
        allowed_roots: list[str],
        working_dir: str = "",
        limit: int = 30,
    ) -> list[DiscoveredSession]:
        results: list[DiscoveredSession] = []
        for path in self._iter_session_files():
            if len(results) >= limit:
                break
            session_id = path.stem
            cwd = ""
            git_branch = ""
            custom_title = ""
            first_user_prompt = ""
            last_prompt = ""

            try:
                with path.open("r", encoding="utf-8", errors="ignore") as fp:
                    for idx, raw in enumerate(fp):
                        if idx > 250 and cwd and (custom_title or first_user_prompt):
                            break
                        raw = raw.strip()
                        if not raw:
                            continue
                        try:
                            ev = json.loads(raw)
                        except json.JSONDecodeError:
                            continue

                        if ev.get("sessionId") and not session_id:
                            session_id = str(ev["sessionId"])
                        if ev.get("cwd") and not cwd:
                            cwd = str(ev["cwd"])
                        if ev.get("gitBranch") and not git_branch:
                            git_branch = str(ev["gitBranch"])

                        ev_type = ev.get("type")
                        if ev_type == "custom-title" and ev.get("customTitle"):
                            custom_title = str(ev["customTitle"]).strip()
                        elif ev_type == "last-prompt" and ev.get("lastPrompt"):
                            last_prompt = str(ev["lastPrompt"]).strip()
                        elif ev_type == "user" and not ev.get("isSidechain") and not first_user_prompt:
                            txt = self._extract_claude_user_text(ev.get("message") or {})
                            if txt:
                                first_user_prompt = txt
            except OSError:
                continue

            if not _is_path_allowed(cwd, allowed_roots, working_dir):
                continue

            title_src = custom_title or last_prompt or first_user_prompt or Path(cwd).name or session_id[:8]
            mtime_iso = datetime.fromtimestamp(path.stat().st_mtime, tz=UTC).isoformat()
            results.append(
                DiscoveredSession(
                    external_session_id=session_id,
                    provider_id="claude",
                    title=_clean_summary(title_src),
                    working_dir=cwd,
                    updated_at=mtime_iso,
                    git_branch=git_branch,
                )
            )
        return results

    def resolve_watch_file(
        self,
        external_session_id: str,
        allowed_roots: list[str],
        working_dir: str = "",
    ) -> Path | None:
        if not external_session_id or not self._base_dir.exists():
            return None
        target_name = f"{external_session_id}.jsonl"
        for path in self._base_dir.rglob(target_name):
            if not path.is_file() or "subagents" in path.parts:
                continue
            cwd = working_dir
            try:
                with path.open("r", encoding="utf-8", errors="ignore") as fp:
                    for _ in range(60):
                        line = fp.readline()
                        if not line:
                            break
                        try:
                            ev = json.loads(line)
                            if ev.get("cwd"):
                                cwd = str(ev["cwd"])
                                break
                        except json.JSONDecodeError:
                            continue
            except OSError:
                continue
            if _is_path_allowed(cwd, allowed_roots):
                return path
        return None

    def parse_incremental_lines(
        self,
        lines: list[str],
        seen_ids: set[str],
    ) -> list[ExternalSessionRecord]:
        records: list[ExternalSessionRecord] = []
        for raw in lines:
            raw = raw.strip()
            if not raw:
                continue
            try:
                ev = json.loads(raw)
            except json.JSONDecodeError:
                continue

            if ev.get("isSidechain"):
                continue
            ev_type = ev.get("type")
            ts = str(ev.get("timestamp") or "")

            if ev_type == "user":
                txt = self._extract_claude_user_text(ev.get("message") or {})
                if not txt:
                    continue
                rec_id = f"u:{ev.get('uuid') or ev.get('promptId') or hashlib.sha1(txt.encode()).hexdigest()[:16]}"
                if rec_id in seen_ids:
                    continue
                seen_ids.add(rec_id)
                records.append(ExternalSessionRecord(record_id=rec_id, role="human", content=txt, timestamp=ts))

            elif ev_type == "assistant":
                msg = ev.get("message") or {}
                msg_id = str(msg.get("id") or ev.get("uuid") or "")
                msg_model = str(msg.get("model") or "").strip() if isinstance(msg, dict) else ""
                blocks = msg.get("content") or []
                if not isinstance(blocks, list):
                    continue
                for idx, blk in enumerate(blocks):
                    if not isinstance(blk, dict) or blk.get("type") != "text":
                        continue
                    txt = str(blk.get("text") or "").strip()
                    if not txt:
                        continue
                    digest = hashlib.sha1(txt.encode()).hexdigest()[:12]
                    rec_id = f"a:{msg_id}:{idx}:{digest}"
                    if rec_id in seen_ids:
                        continue
                    seen_ids.add(rec_id)
                    records.append(
                        ExternalSessionRecord(
                            record_id=rec_id,
                            role="agent",
                            content=txt,
                            timestamp=ts,
                            model=msg_model,
                        )
                    )
        return records


class CodexJsonlSessionAdapter:
    """扫描与增量解析 ~/.codex/sessions 下的原生 Codex rollout JSONL 会话。"""

    supports_discovery = True
    supports_watch = True

    def __init__(self, base_dir: Path | None = None) -> None:
        self._base_dir = base_dir or (Path.home() / ".codex" / "sessions")

    def _iter_session_files(self) -> list[Path]:
        if not self._base_dir.exists():
            return []
        candidates = [p for p in self._base_dir.rglob("*.jsonl") if p.is_file()]
        candidates.sort(key=lambda p: p.stat().st_mtime, reverse=True)
        return candidates

    @staticmethod
    def _extract_codex_message_text(payload: dict[str, Any]) -> str:
        content = payload.get("content")
        if not isinstance(content, list):
            return ""
        parts: list[str] = []
        for item in content:
            if not isinstance(item, dict):
                continue
            if item.get("type") in ("input_text", "output_text", "text") and item.get("text"):
                parts.append(str(item["text"]))
        return "\n".join(parts).strip()

    def list_sessions(
        self,
        allowed_roots: list[str],
        working_dir: str = "",
        limit: int = 30,
    ) -> list[DiscoveredSession]:
        results: list[DiscoveredSession] = []
        seen_sids: set[str] = set()
        for path in self._iter_session_files():
            if len(results) >= limit:
                break
            sid = ""
            cwd = ""
            first_user_prompt = ""

            try:
                with path.open("r", encoding="utf-8", errors="ignore") as fp:
                    for idx, raw in enumerate(fp):
                        if idx > 180 and sid and cwd and first_user_prompt:
                            break
                        raw = raw.strip()
                        if not raw:
                            continue
                        try:
                            ev = json.loads(raw)
                        except json.JSONDecodeError:
                            continue

                        ev_type = ev.get("type")
                        payload = ev.get("payload") or {}
                        if not isinstance(payload, dict):
                            continue

                        if ev_type == "session_meta":
                            sid = str(payload.get("id") or payload.get("session_id") or sid)
                            cwd = str(payload.get("cwd") or cwd)
                        elif ev_type == "turn_context" and not cwd and payload.get("cwd"):
                            cwd = str(payload["cwd"])
                        elif (
                            ev_type == "response_item"
                            and payload.get("type") == "message"
                            and payload.get("role") == "user"
                            and not first_user_prompt
                        ):
                            txt = self._extract_codex_message_text(payload)
                            if txt and not _is_codex_system_wrapper(txt):
                                first_user_prompt = txt
            except OSError:
                continue

            if not sid or sid in seen_sids:
                continue
            if not _is_path_allowed(cwd, allowed_roots, working_dir):
                continue

            seen_sids.add(sid)
            title_src = first_user_prompt or Path(cwd).name or sid[:8]
            mtime_iso = datetime.fromtimestamp(path.stat().st_mtime, tz=UTC).isoformat()
            results.append(
                DiscoveredSession(
                    external_session_id=sid,
                    provider_id="codex",
                    title=_clean_summary(title_src),
                    working_dir=cwd,
                    updated_at=mtime_iso,
                )
            )
        return results

    def resolve_watch_file(
        self,
        external_session_id: str,
        allowed_roots: list[str],
        working_dir: str = "",
    ) -> Path | None:
        if not external_session_id or not self._base_dir.exists():
            return None
        for path in self._iter_session_files():
            # 文件名包含该 UUID 或头部 session_meta 匹配
            matched_id = external_session_id in path.name
            cwd = working_dir
            try:
                with path.open("r", encoding="utf-8", errors="ignore") as fp:
                    for _ in range(30):
                        line = fp.readline()
                        if not line:
                            break
                        try:
                            ev = json.loads(line)
                        except json.JSONDecodeError:
                            continue
                        payload = ev.get("payload") or {}
                        if not isinstance(payload, dict):
                            continue
                        if ev.get("type") == "session_meta":
                            if external_session_id in (payload.get("id"), payload.get("session_id")):
                                matched_id = True
                            if payload.get("cwd"):
                                cwd = str(payload["cwd"])
                            break
            except OSError:
                continue

            if matched_id and _is_path_allowed(cwd, allowed_roots):
                return path
        return None

    def parse_incremental_lines(
        self,
        lines: list[str],
        seen_ids: set[str],
    ) -> list[ExternalSessionRecord]:
        records: list[ExternalSessionRecord] = []
        active_model = ""
        for raw in lines:
            raw = raw.strip()
            if not raw:
                continue
            try:
                ev = json.loads(raw)
            except json.JSONDecodeError:
                continue

            if ev.get("type") == "turn_context":
                tc = ev.get("payload") or {}
                if isinstance(tc, dict) and tc.get("model"):
                    active_model = str(tc["model"]).strip()
                continue

            if ev.get("type") != "response_item":
                continue
            payload = ev.get("payload") or {}
            if not isinstance(payload, dict) or payload.get("type") != "message":
                continue

            role = payload.get("role")
            if role not in ("user", "assistant"):
                continue

            txt = self._extract_codex_message_text(payload)
            if not txt:
                continue
            if role == "user" and _is_codex_system_wrapper(txt):
                continue

            ordinal = ev.get("ordinal")
            item_id = payload.get("id")
            digest = hashlib.sha1(txt.encode()).hexdigest()[:14]
            rec_id = f"{role}:{item_id or ordinal or digest}:{digest}"
            if rec_id in seen_ids:
                continue
            seen_ids.add(rec_id)
            records.append(
                ExternalSessionRecord(
                    record_id=rec_id,
                    role="human" if role == "user" else "agent",
                    content=txt,
                    timestamp=str(ev.get("timestamp") or ""),
                    model=active_model if role == "assistant" else "",
                )
            )
        return records


class AntigravityBrainSessionAdapter:
    """扫描 ~/.gemini/antigravity/brain 下的本地 Antigravity 会话目录元数据。"""

    supports_discovery = True
    supports_watch = False

    def __init__(self, base_dir: Path | None = None) -> None:
        self._base_dir = base_dir or (Path.home() / ".gemini" / "antigravity" / "brain")

    def list_sessions(
        self,
        allowed_roots: list[str],
        working_dir: str = "",
        limit: int = 30,
    ) -> list[DiscoveredSession]:
        if not self._base_dir.exists() or not allowed_roots:
            return []
        dirs = [d for d in self._base_dir.iterdir() if d.is_dir() and not d.name.startswith(".")]
        dirs.sort(key=lambda d: d.stat().st_mtime, reverse=True)
        results: list[DiscoveredSession] = []
        default_root = working_dir if _is_path_allowed(working_dir, allowed_roots) else allowed_roots[0]

        for d in dirs[:limit]:
            transcript = d / ".system_generated" / "logs" / "transcript.jsonl"
            title = d.name[:12]
            if transcript.exists():
                try:
                    with transcript.open("r", encoding="utf-8", errors="ignore") as fp:
                        for _ in range(40):
                            line = fp.readline()
                            if not line:
                                break
                            extracted = self._extract_antigravity_title(line)
                            if extracted:
                                title = extracted
                                break
                except OSError:
                    pass
            mtime_iso = datetime.fromtimestamp(d.stat().st_mtime, tz=UTC).isoformat()
            results.append(
                DiscoveredSession(
                    external_session_id=d.name,
                    provider_id="antigravity",
                    title=title,
                    working_dir=default_root,
                    updated_at=mtime_iso,
                )
            )
        return results

    @staticmethod
    def _extract_antigravity_title(raw_line: str) -> str:
        raw_line = raw_line.strip()
        if not raw_line:
            return ""
        try:
            ev = json.loads(raw_line)
        except json.JSONDecodeError:
            return ""
        if not isinstance(ev, dict):
            return ""
        src = str(ev.get("source") or ev.get("role") or "").upper()
        if src and src not in ("USER", "HUMAN"):
            return ""
        candidates: list[str] = []
        for key in ("user_input", "content", "text", "prompt", "query"):
            val = ev.get(key)
            if isinstance(val, str) and val.strip():
                candidates.append(val)
            elif isinstance(val, list):
                for part in val:
                    if isinstance(part, dict) and isinstance(part.get("text"), str):
                        candidates.append(part["text"])
        if not candidates and "USER_REQUEST" in raw_line:
            m = re.search(r"<USER_REQUEST>\s*(.*?)\s*</USER_REQUEST>", raw_line, flags=re.DOTALL)
            if m:
                candidates.append(m.group(1).replace("\\n", " "))
        for text in candidates:
            m = re.search(r"<USER_REQUEST>\s*(.*?)\s*</USER_REQUEST>", text, flags=re.DOTALL)
            cleaned = m.group(1) if m else text
            cleaned = re.sub(r"<[^>]+>", " ", cleaned).strip()
            if cleaned and not cleaned.startswith("{"):
                return _clean_summary(cleaned, 48)
        return ""

    def resolve_watch_file(
        self,
        external_session_id: str,
        allowed_roots: list[str],
        working_dir: str = "",
    ) -> Path | None:
        return None

    def parse_incremental_lines(
        self,
        lines: list[str],
        seen_ids: set[str],
    ) -> list[ExternalSessionRecord]:
        return []
