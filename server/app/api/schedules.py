from __future__ import annotations

from croniter import croniter
from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.auth import AuthContext, require_auth
from app.core.database import get_db
from app.models.base import utc_now
from app.models.collaboration import WorkspaceSchedule
from app.services.schedule_service import compute_next_run

router = APIRouter(tags=["schedules"])


class CreateScheduleRequest(BaseModel):
    name: str = Field(min_length=1, max_length=128)
    cron_expr: str = Field(min_length=5, max_length=64)
    prompt: str = Field(min_length=1)
    target_agent_id: str | None = None
    enabled: bool = True


class UpdateScheduleRequest(BaseModel):
    name: str | None = None
    cron_expr: str | None = None
    prompt: str | None = None
    enabled: bool | None = None


@router.get("/workspaces/{workspace_id}/schedules")
async def list_schedules(
    workspace_id: str,
    _ctx: AuthContext = Depends(require_auth),
    db: AsyncSession = Depends(get_db),
):
    rows = (
        await db.execute(
            select(WorkspaceSchedule)
            .where(WorkspaceSchedule.workspace_id == workspace_id, WorkspaceSchedule.deleted_at.is_(None))
            .order_by(WorkspaceSchedule.created_at.desc())
        )
    ).scalars().all()
    return {
        "items": [
            {
                "id": s.id,
                "name": s.name,
                "cron_expr": s.cron_expr,
                "prompt": s.prompt,
                "target_agent_id": s.target_agent_id,
                "enabled": s.enabled,
                "last_run_at": s.last_run_at.isoformat() if s.last_run_at else None,
                "next_run_at": s.next_run_at.isoformat() if s.next_run_at else None,
            }
            for s in rows
        ]
    }


@router.post("/workspaces/{workspace_id}/schedules", status_code=status.HTTP_201_CREATED)
async def create_schedule(
    workspace_id: str,
    payload: CreateScheduleRequest,
    _ctx: AuthContext = Depends(require_auth),
    db: AsyncSession = Depends(get_db),
):
    if not croniter.is_valid(payload.cron_expr):
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Invalid cron expression")
    sched = WorkspaceSchedule(
        workspace_id=workspace_id,
        name=payload.name.strip(),
        cron_expr=payload.cron_expr.strip(),
        prompt=payload.prompt.strip(),
        target_agent_id=payload.target_agent_id,
        enabled=payload.enabled,
        next_run_at=compute_next_run(payload.cron_expr.strip()),
    )
    db.add(sched)
    await db.commit()
    await db.refresh(sched)
    return {
        "id": sched.id,
        "name": sched.name,
        "cron_expr": sched.cron_expr,
        "next_run_at": sched.next_run_at.isoformat() if sched.next_run_at else None,
    }


@router.patch("/workspaces/{workspace_id}/schedules/{schedule_id}")
async def update_schedule(
    workspace_id: str,
    schedule_id: str,
    payload: UpdateScheduleRequest,
    _ctx: AuthContext = Depends(require_auth),
    db: AsyncSession = Depends(get_db),
):
    sched = (
        await db.execute(
            select(WorkspaceSchedule).where(
                WorkspaceSchedule.id == schedule_id,
                WorkspaceSchedule.workspace_id == workspace_id,
                WorkspaceSchedule.deleted_at.is_(None),
            )
        )
    ).scalar_one_or_none()
    if not sched:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Schedule not found")
    if payload.cron_expr is not None:
        if not croniter.is_valid(payload.cron_expr):
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Invalid cron expression")
        sched.cron_expr = payload.cron_expr.strip()
        sched.next_run_at = compute_next_run(sched.cron_expr)
    if payload.name is not None:
        sched.name = payload.name.strip()
    if payload.prompt is not None:
        sched.prompt = payload.prompt.strip()
    if payload.enabled is not None:
        sched.enabled = payload.enabled
    await db.commit()
    return {"ok": True}


@router.delete("/workspaces/{workspace_id}/schedules/{schedule_id}")
async def delete_schedule(
    workspace_id: str,
    schedule_id: str,
    _ctx: AuthContext = Depends(require_auth),
    db: AsyncSession = Depends(get_db),
):
    sched = (
        await db.execute(
            select(WorkspaceSchedule).where(
                WorkspaceSchedule.id == schedule_id,
                WorkspaceSchedule.workspace_id == workspace_id,
                WorkspaceSchedule.deleted_at.is_(None),
            )
        )
    ).scalar_one_or_none()
    if not sched:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Schedule not found")
    sched.deleted_at = utc_now()
    await db.commit()
    return {"ok": True}
