from __future__ import annotations

import asyncio
import json

from fastapi import APIRouter, Depends, HTTPException, Request, status
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.bridge_hub.hub import bridge_hub
from app.core.auth import AuthContext, require_auth
from app.core.database import get_db
from app.core.events import event_bus
from app.models.agent import AgentProfile
from app.models.base import utc_now
from app.models.collaboration import Blackboard, WorkspaceMessage
from app.models.workspace import Workspace, WorkspaceTemplate
from app.services.orchestrator import orchestrator

router = APIRouter(tags=["workspaces"])


@router.get("/workspace-templates")
async def list_workspace_templates(
    _ctx: AuthContext = Depends(require_auth),
    db: AsyncSession = Depends(get_db),
):
    rows = (
        await db.execute(select(WorkspaceTemplate).where(WorkspaceTemplate.deleted_at.is_(None)))
    ).scalars().all()
    return {
        "items": [
            {
                "id": t.id,
                "slug": t.slug,
                "name": t.name,
                "description": t.description,
                "category": t.category,
                "agents_spec": t.agents_spec or [],
            }
            for t in rows
        ]
    }


@router.post("/workspaces/from-template", status_code=status.HTTP_201_CREATED)
async def create_workspace_from_template(
    payload: CreateFromTemplateRequest,
    _ctx: AuthContext = Depends(require_auth),
    db: AsyncSession = Depends(get_db),
):
    tpl = (
        await db.execute(
            select(WorkspaceTemplate).where(
                WorkspaceTemplate.slug == payload.template_slug,
                WorkspaceTemplate.deleted_at.is_(None),
            )
        )
    ).scalar_one_or_none()
    if not tpl:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Template not found")

    dup = (
        await db.execute(select(Workspace).where(Workspace.slug == payload.slug, Workspace.deleted_at.is_(None)))
    ).scalar_one_or_none()
    if dup:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="Workspace slug already exists")

    ws = Workspace(slug=payload.slug, name=payload.name.strip(), description=tpl.description)
    db.add(ws)
    await db.flush()
    db.add(Blackboard(workspace_id=ws.id, content=tpl.blackboard_seed or f"# {ws.name}", version=1))

    created_agents: list[AgentProfile] = []
    for spec in tpl.agents_spec or []:
        ag = AgentProfile(
            workspace_id=ws.id,
            device_id=payload.device_id,
            slug=str(spec.get("slug") or "agent"),
            display_name=str(spec.get("display_name") or "Agent"),
            role_title=str(spec.get("role_title") or "AI Partner"),
            provider_id=str(spec.get("provider_id") or "claude"),
            working_dir=payload.working_dir.strip(),
            is_coordinator=bool(spec.get("is_coordinator", False)),
            hex_q=int(spec.get("hex_q", 0)),
            hex_r=int(spec.get("hex_r", 0)),
            system_prompt=str(spec.get("system_prompt") or ""),
        )
        db.add(ag)
        created_agents.append(ag)

    await db.commit()
    await db.refresh(ws)
    return _serialize_workspace(ws, created_agents)


class CreateWorkspaceRequest(BaseModel):
    slug: str = Field(min_length=1, max_length=64, pattern=r"^[a-z0-9-]+$")
    name: str = Field(min_length=1, max_length=128)
    description: str = Field(default="", max_length=1000)
    max_collaboration_depth: int = Field(default=3, ge=1, le=10)


class UpdateWorkspaceRequest(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=128)
    description: str | None = None
    max_collaboration_depth: int | None = Field(default=None, ge=1, le=10)


class ChatRequest(BaseModel):
    content: str = Field(min_length=1, max_length=20000)


class CreateFromTemplateRequest(BaseModel):
    template_slug: str = Field(min_length=1, max_length=64)
    slug: str = Field(min_length=1, max_length=64, pattern=r"^[a-z0-9-]+$")
    name: str = Field(min_length=1, max_length=128)
    device_id: str | None = None
    working_dir: str = ""


def _serialize_agent(a: AgentProfile) -> dict:
    device_online = bool(a.device_id and bridge_hub.is_online(a.device_id))
    return {
        "id": a.id,
        "workspace_id": a.workspace_id,
        "device_id": a.device_id,
        "device_online": device_online,
        "slug": a.slug,
        "display_name": a.display_name,
        "role_title": a.role_title,
        "system_prompt": a.system_prompt,
        "provider_id": a.provider_id,
        "driver_id": a.driver_id,
        "model": a.model,
        "working_dir": a.working_dir,
        "permission_mode": a.permission_mode,
        "is_coordinator": a.is_coordinator,
        "external_session_id": a.external_session_id,
        "session_title": a.session_title,
        "hex_q": a.hex_q,
        "hex_r": a.hex_r,
        "runtime_state": "offline" if (a.device_id and not device_online) else a.runtime_state,
        "last_error": a.last_error,
    }


def _serialize_workspace(ws: Workspace, agents: list[AgentProfile] | None = None) -> dict:
    data = {
        "id": ws.id,
        "slug": ws.slug,
        "name": ws.name,
        "description": ws.description,
        "max_collaboration_depth": ws.max_collaboration_depth,
        "layout_config": ws.layout_config or {},
        "created_at": ws.created_at.isoformat() if ws.created_at else None,
    }
    if agents is not None:
        data["agents"] = [_serialize_agent(a) for a in agents]
    return data


@router.get("/workspaces")
async def list_workspaces(
    _ctx: AuthContext = Depends(require_auth),
    db: AsyncSession = Depends(get_db),
):
    rows = (
        await db.execute(select(Workspace).where(Workspace.deleted_at.is_(None)).order_by(Workspace.created_at.desc()))
    ).scalars().all()
    agents = (
        await db.execute(select(AgentProfile).where(AgentProfile.deleted_at.is_(None)))
    ).scalars().all()
    by_ws: dict[str, list[AgentProfile]] = {}
    for a in agents:
        by_ws.setdefault(a.workspace_id, []).append(a)
    return {"items": [_serialize_workspace(w, by_ws.get(w.id, [])) for w in rows]}


@router.post("/workspaces", status_code=status.HTTP_201_CREATED)
async def create_workspace(
    payload: CreateWorkspaceRequest,
    _ctx: AuthContext = Depends(require_auth),
    db: AsyncSession = Depends(get_db),
):
    dup = (
        await db.execute(select(Workspace).where(Workspace.slug == payload.slug, Workspace.deleted_at.is_(None)))
    ).scalar_one_or_none()
    if dup:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="Workspace slug already exists")

    ws = Workspace(
        slug=payload.slug,
        name=payload.name.strip(),
        description=payload.description.strip(),
        max_collaboration_depth=payload.max_collaboration_depth,
    )
    db.add(ws)
    await db.flush()
    db.add(Blackboard(workspace_id=ws.id, content=f"# {ws.name}\n\n工作区共享黑板", version=1))
    await db.commit()
    await db.refresh(ws)
    return _serialize_workspace(ws, [])


@router.get("/workspaces/{workspace_id}")
async def get_workspace(
    workspace_id: str,
    _ctx: AuthContext = Depends(require_auth),
    db: AsyncSession = Depends(get_db),
):
    ws = (
        await db.execute(select(Workspace).where(Workspace.id == workspace_id, Workspace.deleted_at.is_(None)))
    ).scalar_one_or_none()
    if not ws:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Workspace not found")
    agents = (
        await db.execute(
            select(AgentProfile)
            .where(AgentProfile.workspace_id == ws.id, AgentProfile.deleted_at.is_(None))
            .order_by(AgentProfile.created_at.asc())
        )
    ).scalars().all()
    return _serialize_workspace(ws, list(agents))


@router.patch("/workspaces/{workspace_id}")
async def update_workspace(
    workspace_id: str,
    payload: UpdateWorkspaceRequest,
    _ctx: AuthContext = Depends(require_auth),
    db: AsyncSession = Depends(get_db),
):
    ws = (
        await db.execute(select(Workspace).where(Workspace.id == workspace_id, Workspace.deleted_at.is_(None)))
    ).scalar_one_or_none()
    if not ws:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Workspace not found")
    if payload.name is not None:
        ws.name = payload.name.strip()
    if payload.description is not None:
        ws.description = payload.description.strip()
    if payload.max_collaboration_depth is not None:
        ws.max_collaboration_depth = payload.max_collaboration_depth
    await db.commit()
    await db.refresh(ws)
    return _serialize_workspace(ws)


@router.delete("/workspaces/{workspace_id}")
async def delete_workspace(
    workspace_id: str,
    _ctx: AuthContext = Depends(require_auth),
    db: AsyncSession = Depends(get_db),
):
    ws = (
        await db.execute(select(Workspace).where(Workspace.id == workspace_id, Workspace.deleted_at.is_(None)))
    ).scalar_one_or_none()
    if not ws:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Workspace not found")
    now = utc_now()
    ws.deleted_at = now
    agents = (
        await db.execute(select(AgentProfile).where(AgentProfile.workspace_id == ws.id, AgentProfile.deleted_at.is_(None)))
    ).scalars().all()
    for a in agents:
        a.deleted_at = now
    await db.commit()
    return {"ok": True}


@router.get("/workspaces/{workspace_id}/messages")
async def list_messages(
    workspace_id: str,
    limit: int = 100,
    _ctx: AuthContext = Depends(require_auth),
    db: AsyncSession = Depends(get_db),
):
    rows = (
        await db.execute(
            select(WorkspaceMessage)
            .where(WorkspaceMessage.workspace_id == workspace_id, WorkspaceMessage.deleted_at.is_(None))
            .order_by(WorkspaceMessage.created_at.asc())
            .limit(min(limit, 500))
        )
    ).scalars().all()
    return {
        "items": [
            {
                "id": m.id,
                "sender_type": m.sender_type,
                "sender_id": m.sender_id,
                "sender_name": m.sender_name,
                "content": m.content,
                "mentions": m.mentions or [],
                "meta": m.meta or {},
                "status": m.status,
                "created_at": m.created_at.isoformat(),
            }
            for m in rows
        ]
    }


@router.post("/workspaces/{workspace_id}/chat")
async def send_chat(
    workspace_id: str,
    payload: ChatRequest,
    ctx: AuthContext = Depends(require_auth),
    db: AsyncSession = Depends(get_db),
):
    ws = (
        await db.execute(select(Workspace).where(Workspace.id == workspace_id, Workspace.deleted_at.is_(None)))
    ).scalar_one_or_none()
    if not ws:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Workspace not found")
    msg = await orchestrator.handle_user_chat(
        db=db,
        workspace=ws,
        sender_name=ctx.display_name or ctx.username,
        sender_id=ctx.user_id,
        content=payload.content,
    )
    return {"id": msg.id, "mentions": msg.mentions}


@router.get("/workspaces/{workspace_id}/events")
async def stream_workspace_events(
    workspace_id: str,
    request: Request,
    _ctx: AuthContext = Depends(require_auth),
):
    queue = await event_bus.subscribe_workspace(workspace_id)

    async def event_generator():
        try:
            yield f"event: connected\ndata: {json.dumps({'workspace_id': workspace_id})}\n\n"
            while True:
                if await request.is_disconnected():
                    break
                try:
                    ev = await asyncio.wait_for(queue.get(), timeout=15.0)
                    yield ev.to_sse()
                except TimeoutError:
                    yield ": keepalive\n\n"
        finally:
            await event_bus.unsubscribe_workspace(workspace_id, queue)

    return StreamingResponse(
        event_generator(),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )
