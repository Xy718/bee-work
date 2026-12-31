from __future__ import annotations

from datetime import UTC, datetime

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.auth import AuthContext, require_auth
from app.core.database import get_db
from app.core.events import event_bus
from app.models.agent import AgentProfile, AgentSession
from app.models.base import utc_now
from app.models.collaboration import WorkspaceMessage
from app.models.workspace import Workspace
from app.services.orchestrator import orchestrator
from app.services.session_watch_service import sync_device_watched_sessions
from app.services.topology_service import resolve_roundtable_order

router = APIRouter(tags=["agents"])


class CreateAgentRequest(BaseModel):
    slug: str = Field(min_length=1, max_length=64, pattern=r"^[a-z0-9_-]+$")
    display_name: str = Field(min_length=1, max_length=128)
    role_title: str = Field(default="Session", max_length=128)
    system_prompt: str = Field(default="")
    device_id: str | None = None
    provider_id: str = Field(default="claude", max_length=64)
    driver_id: str | None = None
    external_session_id: str | None = Field(default=None, max_length=256)
    session_title: str = Field(default="", max_length=256)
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
    external_session_id: str | None = None
    session_title: str | None = None
    model: str | None = None
    working_dir: str | None = None
    permission_mode: str | None = None
    is_coordinator: bool | None = None
    hex_q: int | None = None
    hex_r: int | None = None


class BindSessionRequest(BaseModel):
    external_session_id: str | None = Field(default=None, max_length=256)
    session_title: str = Field(default="", max_length=256)
    working_dir: str | None = Field(default=None, max_length=512)
    display_name: str | None = Field(default=None, max_length=128)


async def _latest_workspace_message_id(db: AsyncSession, workspace_id: str) -> str | None:
    row = (
        await db.execute(
            select(WorkspaceMessage.id)
            .where(WorkspaceMessage.workspace_id == workspace_id, WorkspaceMessage.deleted_at.is_(None))
            .order_by(WorkspaceMessage.created_at.desc())
            .limit(1)
        )
    ).scalar_one_or_none()
    return row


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

    ext_sid = (payload.external_session_id or "").strip() or None
    latest_msg_id = await _latest_workspace_message_id(db, workspace_id)
    prior_agents = list(
        (
            await db.execute(
                select(AgentProfile).where(
                    AgentProfile.workspace_id == workspace_id,
                    AgentProfile.deleted_at.is_(None),
                )
            )
        ).scalars().all()
    )

    agent = AgentProfile(
        workspace_id=workspace_id,
        device_id=payload.device_id,
        slug=payload.slug,
        display_name=payload.display_name.strip(),
        role_title=payload.role_title.strip() or "Session",
        system_prompt=payload.system_prompt,
        provider_id=payload.provider_id,
        driver_id=payload.driver_id,
        external_session_id=ext_sid,
        session_title=payload.session_title.strip(),
        last_seen_message_id=latest_msg_id,
        model=payload.model,
        working_dir=payload.working_dir.strip(),
        permission_mode=payload.permission_mode,
        is_coordinator=payload.is_coordinator,
        hex_q=payload.hex_q,
        hex_r=payload.hex_r,
    )
    db.add(agent)
    await db.flush()

    if ext_sid:
        db.add(
            AgentSession(
                agent_profile_id=agent.id,
                external_session_id=ext_sid,
                driver_id=payload.driver_id or "",
                status="active",
                last_used_at=datetime.now(UTC),
            )
        )

    # 若该六边形原本放置了过道节点，派驻工蜂时自动替换为工蜂工位；新加入工蜂默认排在圆桌顺位最后
    cfg = dict(ws.layout_config or {})
    prior_order = resolve_roundtable_order(cfg, prior_agents)
    next_order = [*prior_order, agent.id]
    cfg["roundtable_order"] = next_order

    old_corridors = [dict(c) for c in (cfg.get("corridors") or []) if isinstance(c, dict)]
    remaining_corridors = [
        c
        for c in old_corridors
        if not (int(c.get("hex_q", 0)) == payload.hex_q and int(c.get("hex_r", 0)) == payload.hex_r)
    ]
    corridors_changed = len(remaining_corridors) != len(old_corridors)
    if corridors_changed:
        cfg["corridors"] = remaining_corridors
    ws.layout_config = cfg

    await db.commit()
    await db.refresh(agent)
    await event_bus.publish(
        "roundtable.order_updated",
        {"roundtable_order": next_order},
        workspace_id=workspace_id,
    )
    if corridors_changed:
        await event_bus.publish("corridor.updated", {"corridors": remaining_corridors}, workspace_id=workspace_id)
    await sync_device_watched_sessions(db, agent.device_id)
    await orchestrator.push_workspace_corridor_contexts(db, workspace_id)
    return {
        "id": agent.id,
        "slug": agent.slug,
        "display_name": agent.display_name,
        "external_session_id": agent.external_session_id,
        "session_title": agent.session_title,
    }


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

    old_device_id = agent.device_id
    for field_name in (
        "display_name",
        "role_title",
        "system_prompt",
        "device_id",
        "provider_id",
        "driver_id",
        "external_session_id",
        "session_title",
        "model",
        "working_dir",
        "permission_mode",
        "is_coordinator",
        "hex_q",
        "hex_r",
    ):
        val = getattr(payload, field_name)
        if val is not None:
            if field_name == "external_session_id":
                val = val.strip() or None
            setattr(agent, field_name, val)

    await db.commit()
    await db.refresh(agent)
    if old_device_id and old_device_id != agent.device_id:
        await sync_device_watched_sessions(db, old_device_id)
    await sync_device_watched_sessions(db, agent.device_id)
    await orchestrator.push_workspace_corridor_contexts(db, agent.workspace_id)
    return {"ok": True, "id": agent.id, "external_session_id": agent.external_session_id}


@router.post("/agents/{agent_id}/bind-session")
async def bind_agent_session(
    agent_id: str,
    payload: BindSessionRequest,
    _ctx: AuthContext = Depends(require_auth),
    db: AsyncSession = Depends(get_db),
):
    agent = (
        await db.execute(select(AgentProfile).where(AgentProfile.id == agent_id, AgentProfile.deleted_at.is_(None)))
    ).scalar_one_or_none()
    if not agent:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Agent not found")

    old_sessions = (
        await db.execute(
            select(AgentSession).where(AgentSession.agent_profile_id == agent_id, AgentSession.deleted_at.is_(None))
        )
    ).scalars().all()
    now = utc_now()
    for s in old_sessions:
        s.deleted_at = now

    ext_sid = (payload.external_session_id or "").strip() or None
    agent.external_session_id = ext_sid
    agent.session_title = payload.session_title.strip()
    if payload.working_dir is not None and payload.working_dir.strip():
        agent.working_dir = payload.working_dir.strip()
    if payload.display_name is not None and payload.display_name.strip():
        agent.display_name = payload.display_name.strip()
    agent.last_seen_message_id = await _latest_workspace_message_id(db, agent.workspace_id)

    if ext_sid:
        db.add(
            AgentSession(
                agent_profile_id=agent.id,
                external_session_id=ext_sid,
                driver_id=agent.driver_id or "",
                status="active",
                last_used_at=datetime.now(UTC),
            )
        )

    await db.commit()
    await db.refresh(agent)
    await sync_device_watched_sessions(db, agent.device_id)
    return {
        "ok": True,
        "id": agent.id,
        "external_session_id": agent.external_session_id,
        "session_title": agent.session_title,
        "working_dir": agent.working_dir,
        "display_name": agent.display_name,
    }


@router.post("/agents/{agent_id}/reset-session")
async def reset_agent_session(
    agent_id: str,
    _ctx: AuthContext = Depends(require_auth),
    db: AsyncSession = Depends(get_db),
):
    agent = (
        await db.execute(select(AgentProfile).where(AgentProfile.id == agent_id, AgentProfile.deleted_at.is_(None)))
    ).scalar_one_or_none()
    if not agent:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Agent not found")

    sessions = (
        await db.execute(
            select(AgentSession).where(AgentSession.agent_profile_id == agent_id, AgentSession.deleted_at.is_(None))
        )
    ).scalars().all()
    now = utc_now()
    for s in sessions:
        s.deleted_at = now

    agent.external_session_id = None
    agent.session_title = ""
    agent.last_seen_message_id = await _latest_workspace_message_id(db, agent.workspace_id)
    await db.commit()
    await sync_device_watched_sessions(db, agent.device_id)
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
    device_id = agent.device_id
    ws_id = agent.workspace_id
    agent.deleted_at = utc_now()
    ws = (
        await db.execute(select(Workspace).where(Workspace.id == ws_id, Workspace.deleted_at.is_(None)))
    ).scalar_one_or_none()
    next_order: list[str] | None = None
    if ws and isinstance(ws.layout_config, dict) and isinstance(ws.layout_config.get("roundtable_order"), list):
        cfg = dict(ws.layout_config)
        next_order = [str(aid) for aid in cfg["roundtable_order"] if str(aid) != agent.id]
        cfg["roundtable_order"] = next_order
        ws.layout_config = cfg
    await db.commit()
    if next_order is not None:
        await event_bus.publish(
            "roundtable.order_updated",
            {"roundtable_order": next_order},
            workspace_id=ws_id,
        )
    await sync_device_watched_sessions(db, device_id)
    await orchestrator.push_workspace_corridor_contexts(db, ws_id)
    return {"ok": True}
