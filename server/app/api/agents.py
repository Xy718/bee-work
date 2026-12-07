from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.auth import AuthContext, require_auth
from app.core.database import get_db
from app.models.agent import AgentProfile, AgentSession
from app.models.base import utc_now
from app.models.workspace import Workspace
from app.services.orchestrator import orchestrator

router = APIRouter(tags=["agents"])


class CreateAgentRequest(BaseModel):
    slug: str = Field(min_length=1, max_length=64, pattern=r"^[a-z0-9_-]+$")
    display_name: str = Field(min_length=1, max_length=128)
    role_title: str = Field(default="AI Partner", max_length=128)
    system_prompt: str = Field(default="")
    device_id: str | None = None
    provider_id: str = Field(default="claude", max_length=64)
    driver_id: str | None = None
    model: str = Field(default="", max_length=128)
    working_dir: str = Field(default="", max_length=512)
    permission_mode: str = Field(default="default", max_length=32)
    is_coordinator: bool = False
    hex_q: int = 0
    hex_r: int = 0


class UpdateAgentRequest(BaseModel):
    display_name: str | None = None
    role_title: str | None = None
    system_prompt: str | None = None
    device_id: str | None = None
    provider_id: str | None = None
    driver_id: str | None = None
    model: str | None = None
    working_dir: str | None = None
    permission_mode: str | None = None
    is_coordinator: bool | None = None
    hex_q: int | None = None
    hex_r: int | None = None


@router.post("/workspaces/{workspace_id}/agents", status_code=status.HTTP_201_CREATED)
async def create_agent(
    workspace_id: str,
    payload: CreateAgentRequest,
    _ctx: AuthContext = Depends(require_auth),
    db: AsyncSession = Depends(get_db),
):
    ws = (
        await db.execute(select(Workspace).where(Workspace.id == workspace_id, Workspace.deleted_at.is_(None)))
    ).scalar_one_or_none()
    if not ws:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Workspace not found")

    dup = (
        await db.execute(
            select(AgentProfile).where(
                AgentProfile.workspace_id == workspace_id,
                AgentProfile.slug == payload.slug,
                AgentProfile.deleted_at.is_(None),
            )
        )
    ).scalar_one_or_none()
    if dup:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="Agent slug already exists in workspace")

    agent = AgentProfile(
        workspace_id=workspace_id,
        device_id=payload.device_id,
        slug=payload.slug,
        display_name=payload.display_name.strip(),
        role_title=payload.role_title.strip(),
        system_prompt=payload.system_prompt,
        provider_id=payload.provider_id,
        driver_id=payload.driver_id,
        model=payload.model,
        working_dir=payload.working_dir.strip(),
        permission_mode=payload.permission_mode,
        is_coordinator=payload.is_coordinator,
        hex_q=payload.hex_q,
        hex_r=payload.hex_r,
    )
    db.add(agent)
    await db.commit()
    await db.refresh(agent)
    return {"id": agent.id, "slug": agent.slug, "display_name": agent.display_name}


@router.patch("/agents/{agent_id}")
async def update_agent(
    agent_id: str,
    payload: UpdateAgentRequest,
    _ctx: AuthContext = Depends(require_auth),
    db: AsyncSession = Depends(get_db),
):
    agent = (
        await db.execute(select(AgentProfile).where(AgentProfile.id == agent_id, AgentProfile.deleted_at.is_(None)))
    ).scalar_one_or_none()
    if not agent:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Agent not found")

    for field_name in (
        "display_name",
        "role_title",
        "system_prompt",
        "device_id",
        "provider_id",
        "driver_id",
        "model",
        "working_dir",
        "permission_mode",
        "is_coordinator",
        "hex_q",
        "hex_r",
    ):
        val = getattr(payload, field_name)
        if val is not None:
            setattr(agent, field_name, val)

    await db.commit()
    await db.refresh(agent)
    return {"ok": True, "id": agent.id}


@router.post("/agents/{agent_id}/reset-session")
async def reset_agent_session(
    agent_id: str,
    _ctx: AuthContext = Depends(require_auth),
    db: AsyncSession = Depends(get_db),
):
    sessions = (
        await db.execute(
            select(AgentSession).where(AgentSession.agent_profile_id == agent_id, AgentSession.deleted_at.is_(None))
        )
    ).scalars().all()
    now = utc_now()
    for s in sessions:
        s.deleted_at = now
    await db.commit()
    return {"ok": True}


@router.post("/agents/{agent_id}/cancel")
async def cancel_agent_turn(
    agent_id: str,
    _ctx: AuthContext = Depends(require_auth),
):
    cancelled = await orchestrator.cancel_agent_turn(agent_id)
    return {"ok": cancelled}


@router.delete("/agents/{agent_id}")
async def delete_agent(
    agent_id: str,
    _ctx: AuthContext = Depends(require_auth),
    db: AsyncSession = Depends(get_db),
):
    agent = (
        await db.execute(select(AgentProfile).where(AgentProfile.id == agent_id, AgentProfile.deleted_at.is_(None)))
    ).scalar_one_or_none()
    if not agent:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Agent not found")
    agent.deleted_at = utc_now()
    await db.commit()
    return {"ok": True}
