from __future__ import annotations

from datetime import UTC, datetime, timedelta

from fastapi import APIRouter, Depends, Query
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.auth import AuthContext, require_auth
from app.core.database import get_db
from app.models.usage import UsageLog
from app.models.workspace import Workspace

router = APIRouter(prefix="/usage", tags=["usage"])


@router.get("/summary")
async def get_usage_summary(
    days: int = Query(default=30, ge=1, le=365),
    _ctx: AuthContext = Depends(require_auth),
    db: AsyncSession = Depends(get_db),
):
    since = datetime.now(UTC) - timedelta(days=days)
    logs = (
        await db.execute(
            select(UsageLog)
            .where(UsageLog.deleted_at.is_(None), UsageLog.created_at >= since)
            .order_by(UsageLog.created_at.desc())
        )
    ).scalars().all()

    workspaces = (
        await db.execute(select(Workspace).where(Workspace.deleted_at.is_(None)))
    ).scalars().all()
    ws_names = {w.id: w.name for w in workspaces}

    total_turns = len(logs)
    prompt_tokens = sum(r.prompt_tokens for r in logs)
    completion_tokens = sum(r.completion_tokens for r in logs)
    cached_tokens = sum(r.cached_tokens for r in logs)
    total_cost_usd = round(sum(r.estimated_cost_usd for r in logs), 4)
    avg_latency_ms = int(sum(r.latency_ms for r in logs) / total_turns) if total_turns else 0

    by_provider: dict[str, dict] = {}
    by_workspace: dict[str, dict] = {}
    for r in logs:
        p = r.provider_id or "unknown"
        if p not in by_provider:
            by_provider[p] = {
                "provider_id": p,
                "turns": 0,
                "prompt_tokens": 0,
                "completion_tokens": 0,
                "cached_tokens": 0,
            }
        by_provider[p]["turns"] += 1
        by_provider[p]["prompt_tokens"] += r.prompt_tokens
        by_provider[p]["completion_tokens"] += r.completion_tokens
        by_provider[p]["cached_tokens"] += r.cached_tokens

        wid = r.workspace_id
        if wid not in by_workspace:
            by_workspace[wid] = {
                "workspace_id": wid,
                "workspace_name": ws_names.get(wid, wid),
                "turns": 0,
                "total_tokens": 0,
                "cached_tokens": 0,
            }
        by_workspace[wid]["turns"] += 1
        by_workspace[wid]["total_tokens"] += r.prompt_tokens + r.completion_tokens
        by_workspace[wid]["cached_tokens"] += r.cached_tokens

    return {
        "days": days,
        "totals": {
            "turns": total_turns,
            "prompt_tokens": prompt_tokens,
            "completion_tokens": completion_tokens,
            "cached_tokens": cached_tokens,
            "avg_latency_ms": avg_latency_ms,
            "estimated_cost_usd": total_cost_usd,
        },
        "by_provider": list(by_provider.values()),
        "by_workspace": list(by_workspace.values()),
        "recent": [
            {
                "id": r.id,
                "workspace_name": ws_names.get(r.workspace_id, r.workspace_id),
                "provider_id": r.provider_id,
                "driver_id": r.driver_id,
                "model": r.model,
                "prompt_tokens": r.prompt_tokens,
                "completion_tokens": r.completion_tokens,
                "cached_tokens": r.cached_tokens,
                "latency_ms": r.latency_ms,
                "status": r.status,
                "created_at": r.created_at.isoformat(),
            }
            for r in logs[:30]
        ],
    }
