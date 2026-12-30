from __future__ import annotations

import json
import re
import subprocess
import sys
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from bee_bridge.config import BridgeConfig
from bee_bridge.security import validate_path_in_roots

# (provider_id, external_session_id) -> (mtime_ns, digest_text)
_DIGEST_CACHE: dict[tuple[str, str], tuple[int, str]] = {}


def _ensure_git_info_exclude(work_dir: Path, entry: str = ".bee/") -> None:
    """将 .bee/ 静默写入本地 .git/info/exclude，不污染受控 .gitignore 与 git status。"""
    try:
        res = subprocess.run(
            ["git", "-C", str(work_dir), "rev-parse", "--git-path", "info/exclude"],
            capture_output=True,
            text=True,
            timeout=3,
        )
        if res.returncode != 0 or not res.stdout.strip():
            return
        raw_exclude = Path(res.stdout.strip())
        exclude_path = raw_exclude if raw_exclude.is_absolute() else (work_dir / raw_exclude).resolve()
        exclude_path.parent.mkdir(parents=True, exist_ok=True)
        existing = exclude_path.read_text(encoding="utf-8", errors="ignore") if exclude_path.exists() else ""
        lines = {ln.strip() for ln in existing.splitlines()}
        if entry not in lines and entry.rstrip("/") not in lines:
            prefix = "" if (not existing or existing.endswith("\n")) else "\n"
            exclude_path.write_text(f"{existing}{prefix}{entry}\n", encoding="utf-8")
    except Exception:
        return


def sync_corridor_mailbox(
    config: BridgeConfig,
    raw_working_dir: str,
    corridor_context: dict[str, Any],
) -> Path | None:
    """将当前工位的黑板可见性与 3D 过道连通邻居清单同步至 <working_dir>/.bee/corridor-context.json。"""
    if not raw_working_dir or not corridor_context:
        return None
    work_dir = validate_path_in_roots(raw_working_dir, config.allowed_roots)
    work_dir.mkdir(parents=True, exist_ok=True)
    _ensure_git_info_exclude(work_dir, ".bee/")

    bee_dir = work_dir / ".bee"
    bee_dir.mkdir(parents=True, exist_ok=True)
    payload = {
        **corridor_context,
        "updated_at": datetime.now(UTC).isoformat(),
    }
    target = bee_dir / "corridor-context.json"
    tmp_target = bee_dir / "corridor-context.json.tmp"
    tmp_target.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    tmp_target.replace(target)
    return target


def build_ephemeral_mcp_configs(
    *,
    agent_profile_id: str,
    workspace_id: str,
    working_dir: str,
    local_status_port: int,
    execution_mode: str = "trunk",
) -> tuple[str, str]:
    """生成单次进程级注入的过道 MCP 配置：(Claude --mcp-config JSON, Codex -c TOML override)。"""
    python_exe = sys.executable
    mcp_args = [
        "-m",
        "bee_bridge.mcp_corridor",
        "--agent-id",
        agent_profile_id,
        "--workspace-id",
        workspace_id,
        "--port",
        str(local_status_port),
        "--working-dir",
        working_dir,
        "--execution-mode",
        execution_mode,
    ]
    claude_json = json.dumps(
        {
            "mcpServers": {
                "bee_corridor": {
                    "command": python_exe,
                    "args": mcp_args,
                }
            }
        },
        ensure_ascii=False,
    )
    toml_args = ", ".join(json.dumps(a, ensure_ascii=False) for a in mcp_args)
    codex_override = f'mcp_servers.bee_corridor={{command={json.dumps(python_exe)}, args=[{toml_args}]}}'
    return claude_json, codex_override


def _extract_agy_transcript_digest(transcript_path: Path, max_chars: int = 3600) -> str:
    turns: list[str] = []
    try:
        lines = transcript_path.read_text(encoding="utf-8", errors="ignore").splitlines()
    except OSError:
        return ""

    for raw in lines[-80:]:
        raw = raw.strip()
        if not raw:
            continue
        try:
            ev = json.loads(raw)
        except json.JSONDecodeError:
            continue
        if not isinstance(ev, dict):
            continue
        role = str(ev.get("source") or ev.get("role") or ev.get("type") or "").lower()
        text = ""
        for key in ("user_input", "response", "content", "text", "prompt"):
            val = ev.get(key)
            if isinstance(val, str) and val.strip():
                text = val.strip()
                break
            if isinstance(val, list):
                joined = " ".join(
                    str(p.get("text") or "")
                    for p in val
                    if isinstance(p, dict) and isinstance(p.get("text"), str)
                ).strip()
                if joined:
                    text = joined
                    break
        if not text:
            continue
        m = re.search(r"<USER_REQUEST>\s*(.*?)\s*</USER_REQUEST>", text, flags=re.DOTALL)
        if m:
            text = m.group(1).strip()
        else:
            text = re.sub(r"<(CONTEXT_SUMMARY|SYSTEM_MESSAGE|ADDITIONAL_METADATA)>[\s\S]*?</\1>", "", text).strip()
        if not text:
            continue
        compact = " ".join(text.split())
        if len(compact) > 420:
            compact = compact[:420] + "..."
        speaker = "User" if ("user" in role or "human" in role) else "Agent"
        turns.append(f"- [{speaker}]: {compact}")

    if not turns:
        return ""
    selected: list[str] = []
    total = 0
    for item in reversed(turns[-14:]):
        if total + len(item) > max_chars:
            break
        selected.append(item)
        total += len(item) + 1
    return "\n".join(reversed(selected))


def extract_session_digest(
    provider_id: str,
    external_session_id: str | None,
    *,
    agy_brain_root: Path | None = None,
    max_chars: int = 3600,
) -> str:
    """为不支持原生 --fork 的 Tier-2 通道（如 Antigravity）提取 mtime 缓存的主会话紧凑记忆摘要。"""
    if not external_session_id:
        return ""
    cache_key = (provider_id, external_session_id)

    if provider_id == "antigravity":
        root = agy_brain_root or (Path.home() / ".gemini" / "antigravity" / "brain")
        transcript = root / external_session_id / ".system_generated" / "logs" / "transcript.jsonl"
        if not transcript.exists():
            return ""
        try:
            mtime_ns = transcript.stat().st_mtime_ns
        except OSError:
            return ""
        cached = _DIGEST_CACHE.get(cache_key)
        if cached and cached[0] == mtime_ns:
            return cached[1]
        digest = _extract_agy_transcript_digest(transcript, max_chars=max_chars)
        _DIGEST_CACHE[cache_key] = (mtime_ns, digest)
        return digest

    return ""
