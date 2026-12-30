from __future__ import annotations

import re
import uuid
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.agent import AgentProfile
from app.models.collaboration import Blackboard


def _now_iso() -> str:
    return datetime.now(UTC).isoformat()


async def ensure_blackboard(db: AsyncSession, workspace_id: str) -> Blackboard:
    bb = (
        await db.execute(
            select(Blackboard)
            .where(Blackboard.workspace_id == workspace_id, Blackboard.deleted_at.is_(None))
            .limit(1)
        )
    ).scalar_one_or_none()
    if bb is None:
        bb = Blackboard(workspace_id=workspace_id, content="", state_json={}, version=1, updated_by="system")
        db.add(bb)
        await db.flush()
    return bb


def serialize_blackboard(bb: Blackboard) -> dict[str, Any]:
    st = dict(bb.state_json or {})
    return {
        "id": bb.id,
        "workspace_id": bb.workspace_id,
        "content": bb.content or "",
        "version": int(bb.version or 1),
        "updated_by": bb.updated_by or "system",
        "updated_at": bb.updated_at.isoformat() if bb.updated_at else _now_iso(),
        "guardrails": list(st.get("guardrails") or []),
        "deliverables": list(st.get("deliverables") or []),
        "decisions": list(st.get("decisions") or []),
        "history": list(st.get("history") or []),
    }


def snapshot_blackboard_history(
    bb: Blackboard,
    *,
    actor_type: str = "human",
    summary: str = "",
) -> dict[str, Any]:
    st = dict(bb.state_json or {})
    prev_history = [dict(h) for h in (st.get("history") or []) if isinstance(h, dict)]
    snap = {
        "version": int(bb.version or 1),
        "updated_by": bb.updated_by or "system",
        "actor_type": actor_type,
        "summary": summary.strip(),
        "content": bb.content or "",
        "guardrails": [dict(g) for g in (st.get("guardrails") or []) if isinstance(g, dict)],
        "updated_at": bb.updated_at.isoformat() if bb.updated_at else _now_iso(),
    }
    st["history"] = [snap, *prev_history[:11]]
    return st


def upsert_markdown_section(existing_md: str, section_title: str, section_body: str) -> str:
    clean_title = section_title.strip().lstrip("#").strip() or "Shared Note"
    clean_body = section_body.strip()
    base = (existing_md or "").rstrip()
    if not base:
        return f"## {clean_title}\n\n{clean_body}\n"

    lines = base.splitlines()
    heading_re = re.compile(r"^(#{1,3})\s+(.+?)\s*$")
    start_idx: int | None = None
    start_level = 2
    end_idx = len(lines)

    for idx, ln in enumerate(lines):
        m = heading_re.match(ln)
        if not m:
            continue
        lvl = len(m.group(1))
        title_text = m.group(2).strip()
        if start_idx is None:
            if title_text.lower() == clean_title.lower():
                start_idx = idx
                start_level = lvl
        elif lvl <= start_level:
            end_idx = idx
            break

    replacement_lines = [f"{'#' * max(2, start_level)} {clean_title}", "", *clean_body.splitlines()]
    if start_idx is not None:
        merged = [*lines[:start_idx], *replacement_lines, "", *lines[end_idx:]]
        return "\n".join(merged).rstrip() + "\n"

    return f"{base}\n\n## {clean_title}\n\n{clean_body}\n"


def normalize_guardrails(raw_items: list[dict[str, Any]]) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    now = _now_iso()
    for item in raw_items:
        key = str(item.get("key") or "").strip()
        val = str(item.get("value") or "").strip()
        if not key and not val:
            continue
        out.append(
            {
                "id": str(item.get("id") or uuid.uuid4()),
                "key": key[:80] or "Rule",
                "value": val[:400],
                "updated_at": str(item.get("updated_at") or now),
            }
        )
    return out[:30]


def upsert_deliverable_entry(
    st: dict[str, Any],
    *,
    title: str,
    path: str,
    agent: AgentProfile,
    summary: str = "",
) -> dict[str, Any]:
    clean_path = path.strip().lstrip("./")
    if not clean_path:
        return st
    items = [dict(d) for d in (st.get("deliverables") or []) if isinstance(d, dict)]
    now = _now_iso()
    entry = {
        "id": str(uuid.uuid4()),
        "title": (title.strip() or clean_path.split("/")[-1])[:120],
        "path": clean_path[:360],
        "summary": summary.strip()[:300],
        "agent_id": agent.id,
        "agent_slug": agent.slug,
        "agent_name": agent.display_name or agent.slug,
        "device_id": agent.device_id or "",
        "working_dir": agent.working_dir or "",
        "updated_at": now,
    }
    filtered = [
        d for d in items if not (d.get("agent_id") == agent.id and str(d.get("path") or "") == clean_path)
    ]
    st["deliverables"] = [entry, *filtered[:39]]
    return st


def append_decision_entry(
    st: dict[str, Any],
    *,
    question: str,
    context: str = "",
    options: list[str] | None = None,
    agent: AgentProfile | None = None,
    author_name: str = "",
) -> tuple[dict[str, Any], dict[str, Any]]:
    items = [dict(d) for d in (st.get("decisions") or []) if isinstance(d, dict)]
    clean_opts = [str(o).strip()[:120] for o in (options or []) if str(o).strip()][:5]
    decision = {
        "id": str(uuid.uuid4()),
        "question": question.strip()[:360],
        "context": context.strip()[:1200],
        "options": clean_opts,
        "agent_id": agent.id if agent else None,
        "raised_by_slug": agent.slug if agent else "",
        "raised_by_name": (agent.display_name if agent else author_name) or "System",
        "status": "open",
        "resolution": "",
        "resolved_by": "",
        "created_at": _now_iso(),
        "resolved_at": None,
    }
    st["decisions"] = [decision, *items[:29]]
    return st, decision
