from __future__ import annotations

import asyncio
import json
import re
import uuid

from fastapi import APIRouter, Depends, HTTPException, Request, status
from fastapi.responses import StreamingResponse
from fastapi.security import HTTPAuthorizationCredentials
from pydantic import BaseModel, Field
from sqlalchemy import or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.bridge_hub.hub import bridge_hub
from app.core.auth import AuthContext, bearer_scheme, hash_bridge_token, require_auth, resolve_optional_auth
from app.core.database import get_db
from app.core.events import event_bus
from app.models.agent import AgentProfile
from app.models.base import utc_now
from app.models.collaboration import Blackboard, WorkspaceMessage
from app.models.device import BridgeDevice
from app.models.workspace import Workspace, WorkspaceTemplate
from app.services.orchestrator import orchestrator
from app.services.topology_service import (
    build_workspace_topology,
    order_agents_by_roundtable,
    resolve_roundtable_order,
)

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


def _pick_device_provider(device: BridgeDevice | None, preferred: str) -> str:
    if not device or not isinstance(device.providers_report, list) or not device.providers_report:
        return preferred
    ready_ids = [
        str(p.get("provider_id") or "")
        for p in device.providers_report
        if isinstance(p, dict) and p.get("available") and p.get("provider_id")
    ]
    if not ready_ids or preferred in ready_ids:
        return preferred
    return ready_ids[0]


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

    target_device: BridgeDevice | None = None
    if payload.device_id:
        target_device = (
            await db.execute(
                select(BridgeDevice).where(BridgeDevice.id == payload.device_id, BridgeDevice.deleted_at.is_(None))
            )
        ).scalar_one_or_none()
        if not target_device:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Bridge device not found")
    else:
        devices = (
            await db.execute(
                select(BridgeDevice)
                .where(BridgeDevice.deleted_at.is_(None))
                .order_by(BridgeDevice.created_at.asc())
            )
        ).scalars().all()
        target_device = next((d for d in devices if bridge_hub.is_online(d.id)), None)

    base_dir = payload.working_dir.strip()
    if not base_dir and target_device and isinstance(target_device.allowed_roots, list) and target_device.allowed_roots:
        base_dir = str(target_device.allowed_roots[0] or "").strip()

    ws = Workspace(slug=payload.slug, name=payload.name.strip(), description=tpl.description)
    db.add(ws)
    await db.flush()
    db.add(Blackboard(workspace_id=ws.id, content=tpl.blackboard_seed or f"# {ws.name}", version=1))

    device_is_online = bool(target_device and bridge_hub.is_online(target_device.id))
    created_agents: list[AgentProfile] = []
    for spec in tpl.agents_spec or []:
        raw_role_slug = str(spec.get("slug") or "agent")
        safe_role_slug = re.sub(r"[^a-z0-9_-]+", "-", raw_role_slug.lower()).strip("-") or "agent"
        preferred_provider = str(spec.get("provider_id") or "claude")
        resolved_provider = _pick_device_provider(target_device, preferred_provider)
        seat_dir = base_dir
        if base_dir and payload.auto_create_subdirs:
            candidate_dir = f"{base_dir.rstrip('/')}/{ws.slug}/{safe_role_slug}"
            if device_is_online and target_device:
                try:
                    mk_res = await bridge_hub.call_rpc(
                        target_device.id,
                        "fs.mkdir",
                        {"path": candidate_dir},
                        timeout=8.0,
                    )
                    if mk_res.get("ok"):
                        seat_dir = str((mk_res.get("result") or {}).get("path") or candidate_dir)
                    elif payload.device_id:
                        raise HTTPException(
                            status_code=status.HTTP_400_BAD_REQUEST,
                            detail=str(mk_res.get("error") or f"Failed to create directory: {candidate_dir}"),
                        )
                except HTTPException:
                    raise
                except Exception:
                    seat_dir = candidate_dir
            else:
                seat_dir = candidate_dir

        ag = AgentProfile(
            workspace_id=ws.id,
            device_id=target_device.id if target_device else None,
            slug=raw_role_slug,
            display_name=str(spec.get("display_name") or "Agent"),
            role_title=str(spec.get("role_title") or "AI Partner"),
            provider_id=resolved_provider,
            working_dir=seat_dir,
            permission_mode=payload.permission_mode or str(spec.get("permission_mode") or "acceptEdits"),
            is_coordinator=bool(spec.get("is_coordinator", False)),
            hex_q=int(spec.get("hex_q", 0)),
            hex_r=int(spec.get("hex_r", 0)),
            system_prompt=str(spec.get("system_prompt") or ""),
        )
        db.add(ag)
        created_agents.append(ag)

    await db.flush()
    ws.layout_config = {"roundtable_order": [a.id for a in created_agents]}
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
    mode: str = Field(default="auto", pattern=r"^(auto|roundtable|trunk)$")


class CommitRoundtableRequest(BaseModel):
    target_agent_ids: list[str] = Field(min_length=1, max_length=12)
    contract_summary: str = Field(default="", max_length=8000)
    instruction: str = Field(min_length=1, max_length=12000)
    round_id: str | None = Field(default=None, max_length=64)


class CreateFromTemplateRequest(BaseModel):
    template_slug: str = Field(min_length=1, max_length=64)
    slug: str = Field(min_length=1, max_length=64, pattern=r"^[a-z0-9-]+$")
    name: str = Field(min_length=1, max_length=128)
    device_id: str | None = None
    working_dir: str = ""
    permission_mode: str = Field(default="acceptEdits", max_length=32)
    auto_create_subdirs: bool = True


class CreateCorridorRequest(BaseModel):
    hex_q: int = Field(ge=-12, le=12)
    hex_r: int = Field(ge=-12, le=12)
    label: str = Field(default="", max_length=64)


class UpdateCorridorRequest(BaseModel):
    label: str | None = Field(default=None, max_length=64)
    hex_q: int | None = Field(default=None, ge=-12, le=12)
    hex_r: int | None = Field(default=None, ge=-12, le=12)


class UpdateRoundtableOrderRequest(BaseModel):
    agent_ids: list[str] = Field(default_factory=list, max_length=128)


class ProposeTaskRequest(BaseModel):
    title: str = Field(min_length=1, max_length=240)
    summary: str = Field(default="", max_length=4000)
    instruction: str = Field(default="", max_length=8000)
    assignee: str = Field(default="", max_length=128)
    confirm_by: str = Field(default="human", max_length=128)
    objective_id: str | None = Field(default=None, max_length=64)
    rule_conflict: bool = False
    proposer_agent_id: str | None = Field(default=None, max_length=64)
    proposer_slug: str | None = Field(default=None, max_length=64)


class DecideTaskProposalRequest(BaseModel):
    action: str = Field(pattern=r"^(approve|reject)$")
    note: str = Field(default="", max_length=1000)
    actor_agent_id: str | None = Field(default=None, max_length=64)
    actor_slug: str | None = Field(default=None, max_length=64)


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
    cfg = ws.layout_config or {}
    corridors = cfg.get("corridors") if isinstance(cfg.get("corridors"), list) else []
    data = {
        "id": ws.id,
        "slug": ws.slug,
        "name": ws.name,
        "description": ws.description,
        "max_collaboration_depth": ws.max_collaboration_depth,
        "layout_config": cfg,
        "corridors": corridors,
        "created_at": ws.created_at.isoformat() if ws.created_at else None,
    }
    if agents is not None:
        ordered_agents = order_agents_by_roundtable(cfg, agents)
        roundtable_order = [a.id for a in ordered_agents]
        data["roundtable_order"] = roundtable_order
        data["agents"] = [_serialize_agent(a) for a in ordered_agents]
        topology = build_workspace_topology(ordered_agents, corridors)
        data["topology"] = topology.to_dict()
        data["trunk_queue_counts"] = orchestrator.get_trunk_queue_counts([a.id for a in ordered_agents])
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


async def _load_workspace_and_agents(db: AsyncSession, workspace_id: str) -> tuple[Workspace, list[AgentProfile]]:
    ws = (
        await db.execute(select(Workspace).where(Workspace.id == workspace_id, Workspace.deleted_at.is_(None)))
    ).scalar_one_or_none()
    if not ws:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Workspace not found")
    agents = list(
        (
            await db.execute(
                select(AgentProfile).where(
                    AgentProfile.workspace_id == workspace_id,
                    AgentProfile.deleted_at.is_(None),
                )
            )
        ).scalars().all()
    )
    return ws, agents


@router.post("/workspaces/{workspace_id}/corridors", status_code=status.HTTP_201_CREATED)
async def create_workspace_corridor(
    workspace_id: str,
    payload: CreateCorridorRequest,
    _ctx: AuthContext = Depends(require_auth),
    db: AsyncSession = Depends(get_db),
):
    if payload.hex_q == 0 and payload.hex_r == 0:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="中央黑板位置不可放置过道")

    ws, agents = await _load_workspace_and_agents(db, workspace_id)
    if any(a.hex_q == payload.hex_q and a.hex_r == payload.hex_r for a in agents):
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="当前工位已被工蜂占用")

    cfg = dict(ws.layout_config or {})
    corridors = [dict(c) for c in (cfg.get("corridors") or []) if isinstance(c, dict)]
    if any(int(c.get("hex_q", 0)) == payload.hex_q and int(c.get("hex_r", 0)) == payload.hex_r for c in corridors):
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="当前位置已存在过道")

    new_item = {
        "id": str(uuid.uuid4()),
        "hex_q": payload.hex_q,
        "hex_r": payload.hex_r,
        "label": payload.label.strip(),
    }
    corridors.append(new_item)
    cfg["corridors"] = corridors
    ws.layout_config = cfg
    await db.commit()
    topology = build_workspace_topology(agents, corridors)
    await event_bus.publish(
        "corridor.updated",
        {"corridors": corridors, "topology": topology.to_dict()},
        workspace_id=workspace_id,
    )
    await orchestrator.push_workspace_corridor_contexts(db, workspace_id)
    return {"item": new_item, "corridors": corridors, "topology": topology.to_dict()}


@router.patch("/workspaces/{workspace_id}/corridors/{corridor_id}")
async def update_workspace_corridor(
    workspace_id: str,
    corridor_id: str,
    payload: UpdateCorridorRequest,
    _ctx: AuthContext = Depends(require_auth),
    db: AsyncSession = Depends(get_db),
):
    ws, agents = await _load_workspace_and_agents(db, workspace_id)
    cfg = dict(ws.layout_config or {})
    corridors = [dict(c) for c in (cfg.get("corridors") or []) if isinstance(c, dict)]
    target = next((c for c in corridors if c.get("id") == corridor_id), None)
    if not target:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="过道节点不存在")

    next_q = payload.hex_q if payload.hex_q is not None else int(target.get("hex_q", 0))
    next_r = payload.hex_r if payload.hex_r is not None else int(target.get("hex_r", 0))
    if (next_q, next_r) != (int(target.get("hex_q", 0)), int(target.get("hex_r", 0))):
        if next_q == 0 and next_r == 0:
            raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="中央黑板位置不可放置过道")
        if any(a.hex_q == next_q and a.hex_r == next_r for a in agents):
            raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="目标位置已被工蜂占用")
        if any(
            c.get("id") != corridor_id and int(c.get("hex_q", 0)) == next_q and int(c.get("hex_r", 0)) == next_r
            for c in corridors
        ):
            raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="目标位置已存在过道")
        target["hex_q"] = next_q
        target["hex_r"] = next_r

    if payload.label is not None:
        target["label"] = payload.label.strip()

    cfg["corridors"] = corridors
    ws.layout_config = cfg
    await db.commit()
    topology = build_workspace_topology(agents, corridors)
    await event_bus.publish(
        "corridor.updated",
        {"corridors": corridors, "topology": topology.to_dict()},
        workspace_id=workspace_id,
    )
    await orchestrator.push_workspace_corridor_contexts(db, workspace_id)
    return {"item": target, "corridors": corridors, "topology": topology.to_dict()}


@router.delete("/workspaces/{workspace_id}/corridors/{corridor_id}")
async def delete_workspace_corridor(
    workspace_id: str,
    corridor_id: str,
    _ctx: AuthContext = Depends(require_auth),
    db: AsyncSession = Depends(get_db),
):
    ws, agents = await _load_workspace_and_agents(db, workspace_id)
    cfg = dict(ws.layout_config or {})
    old_list = [dict(c) for c in (cfg.get("corridors") or []) if isinstance(c, dict)]
    corridors = [c for c in old_list if c.get("id") != corridor_id]
    cfg["corridors"] = corridors
    ws.layout_config = cfg
    await db.commit()
    topology = build_workspace_topology(agents, corridors)
    await event_bus.publish(
        "corridor.updated",
        {"corridors": corridors, "topology": topology.to_dict()},
        workspace_id=workspace_id,
    )
    await orchestrator.push_workspace_corridor_contexts(db, workspace_id)
    return {"ok": True, "corridors": corridors, "topology": topology.to_dict()}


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
                "causation_id": m.causation_id,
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
        mode=payload.mode,
    )
    return {"id": msg.id, "mentions": msg.mentions, "meta": msg.meta or {}}


@router.post("/workspaces/{workspace_id}/commit-roundtable")
async def commit_workspace_roundtable(
    workspace_id: str,
    payload: CommitRoundtableRequest,
    ctx: AuthContext = Depends(require_auth),
    db: AsyncSession = Depends(get_db),
):
    ws = (
        await db.execute(select(Workspace).where(Workspace.id == workspace_id, Workspace.deleted_at.is_(None)))
    ).scalar_one_or_none()
    if not ws:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Workspace not found")
    try:
        msg = await orchestrator.commit_roundtable(
            db=db,
            workspace=ws,
            sender_name=ctx.display_name or ctx.username,
            sender_id=ctx.user_id,
            target_agent_ids=payload.target_agent_ids,
            contract_summary=payload.contract_summary,
            instruction=payload.instruction,
            round_id=payload.round_id,
        )
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc
    return {"ok": True, "id": msg.id, "mentions": msg.mentions, "meta": msg.meta or {}}


@router.put("/workspaces/{workspace_id}/roundtable-order")
async def update_workspace_roundtable_order(
    workspace_id: str,
    payload: UpdateRoundtableOrderRequest,
    _ctx: AuthContext = Depends(require_auth),
    db: AsyncSession = Depends(get_db),
):
    ws, agents = await _load_workspace_and_agents(db, workspace_id)
    cfg = dict(ws.layout_config or {})
    baseline = resolve_roundtable_order(cfg, agents)
    valid_set = set(baseline)

    next_order: list[str] = []
    seen: set[str] = set()
    for raw_id in payload.agent_ids:
        aid = str(raw_id or "").strip()
        if aid in valid_set and aid not in seen:
            seen.add(aid)
            next_order.append(aid)
    for aid in baseline:
        if aid not in seen:
            seen.add(aid)
            next_order.append(aid)

    cfg["roundtable_order"] = next_order
    ws.layout_config = cfg
    await db.commit()
    await event_bus.publish(
        "roundtable.order_updated",
        {"roundtable_order": next_order},
        workspace_id=workspace_id,
    )
    return {"ok": True, "roundtable_order": next_order}


async def _resolve_workspace_by_id_or_slug(db: AsyncSession, workspace_ref: str) -> Workspace:
    ref = (workspace_ref or "").strip()
    ws = (
        await db.execute(
            select(Workspace).where(
                Workspace.deleted_at.is_(None),
                or_(Workspace.id == ref, Workspace.slug == ref),
            )
        )
    ).scalar_one_or_none()
    if not ws:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Workspace not found")
    return ws


async def _resolve_user_or_bridge_device(
    request: Request,
    credentials: HTTPAuthorizationCredentials | None,
    db: AsyncSession,
) -> tuple[AuthContext | None, BridgeDevice | None]:
    raw_token = credentials.credentials.strip() if (credentials and credentials.credentials) else ""
    if raw_token.startswith("bw_"):
        tok_hash = hash_bridge_token(raw_token)
        dev = (
            await db.execute(
                select(BridgeDevice).where(
                    BridgeDevice.token_hash == tok_hash,
                    BridgeDevice.deleted_at.is_(None),
                )
            )
        ).scalar_one_or_none()
        if dev is not None:
            return None, dev
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid bridge device token")

    user_ctx = await resolve_optional_auth(request=request, credentials=credentials, sse_token=None, db=db)
    if user_ctx is not None:
        return user_ctx, None
    raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Authentication required")


async def _resolve_caller_agent_on_device(
    db: AsyncSession,
    workspace_id: str,
    device_id: str,
    *,
    agent_id: str | None = None,
    agent_slug: str | None = None,
) -> AgentProfile:
    rows = list(
        (
            await db.execute(
                select(AgentProfile).where(
                    AgentProfile.workspace_id == workspace_id,
                    AgentProfile.device_id == device_id,
                    AgentProfile.deleted_at.is_(None),
                )
            )
        ).scalars().all()
    )
    if not rows:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="No worker in this workspace belongs to the authenticated bridge device",
        )
    if agent_id:
        found = next((a for a in rows if a.id == agent_id.strip()), None)
        if not found:
            raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Agent profile does not match bridge device")
        return found
    if agent_slug:
        clean = agent_slug.strip().lstrip("@").lower()
        found = next((a for a in rows if a.slug.lower() == clean or a.display_name.strip().lower() == clean), None)
        if not found:
            raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Agent slug does not match bridge device")
        return found
    if len(rows) == 1:
        return rows[0]
    raise HTTPException(
        status_code=status.HTTP_400_BAD_REQUEST,
        detail="Multiple workers on this device share the workspace; specify --as @slug or agent_id",
    )


@router.get("/workspaces/{workspace_ref}/task-proposals")
async def list_task_proposals(
    workspace_ref: str,
    request: Request,
    state: str = "",
    credentials: HTTPAuthorizationCredentials | None = Depends(bearer_scheme),
    db: AsyncSession = Depends(get_db),
):
    await _resolve_user_or_bridge_device(request, credentials, db)
    ws = await _resolve_workspace_by_id_or_slug(db, workspace_ref)
    items = await orchestrator.list_workspace_task_proposals(db, ws, state_filter=state)
    return {"items": items}


@router.post("/workspaces/{workspace_ref}/task-proposals", status_code=status.HTTP_201_CREATED)
async def create_task_proposal(
    workspace_ref: str,
    payload: ProposeTaskRequest,
    request: Request,
    credentials: HTTPAuthorizationCredentials | None = Depends(bearer_scheme),
    db: AsyncSession = Depends(get_db),
):
    user_ctx, bridge_dev = await _resolve_user_or_bridge_device(request, credentials, db)
    ws = await _resolve_workspace_by_id_or_slug(db, workspace_ref)

    proposer_agent: AgentProfile | None = None
    if bridge_dev is not None:
        proposer_agent = await _resolve_caller_agent_on_device(
            db,
            ws.id,
            bridge_dev.id,
            agent_id=payload.proposer_agent_id,
            agent_slug=payload.proposer_slug,
        )
    elif payload.proposer_agent_id or payload.proposer_slug:
        roster = list(
            (
                await db.execute(
                    select(AgentProfile).where(
                        AgentProfile.workspace_id == ws.id,
                        AgentProfile.deleted_at.is_(None),
                    )
                )
            ).scalars().all()
        )
        ref = (payload.proposer_agent_id or payload.proposer_slug or "").strip().lstrip("@").lower()
        proposer_agent = next(
            (a for a in roster if a.id.lower() == ref or a.slug.lower() == ref or a.display_name.strip().lower() == ref),
            None,
        )

    try:
        res = await orchestrator.propose_workspace_task(
            db=db,
            workspace=ws,
            title=payload.title,
            summary=payload.summary,
            instruction=payload.instruction,
            assignee_ref=payload.assignee,
            confirm_by=payload.confirm_by,
            objective_id=payload.objective_id,
            rule_conflict=payload.rule_conflict,
            proposer_agent=proposer_agent,
            proposer_human_name=(user_ctx.display_name or user_ctx.username) if user_ctx else "",
            proposer_human_id=user_ctx.user_id if user_ctx else None,
        )
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc
    return {"ok": True, **res}


@router.post("/workspaces/{workspace_ref}/task-proposals/{proposal_id}/decision")
async def decide_task_proposal(
    workspace_ref: str,
    proposal_id: str,
    payload: DecideTaskProposalRequest,
    request: Request,
    credentials: HTTPAuthorizationCredentials | None = Depends(bearer_scheme),
    db: AsyncSession = Depends(get_db),
):
    user_ctx, bridge_dev = await _resolve_user_or_bridge_device(request, credentials, db)
    ws = await _resolve_workspace_by_id_or_slug(db, workspace_ref)

    actor_agent: AgentProfile | None = None
    actor_type = "human"
    actor_name = ""
    actor_id: str | None = None

    if bridge_dev is not None:
        actor_agent = await _resolve_caller_agent_on_device(
            db,
            ws.id,
            bridge_dev.id,
            agent_id=payload.actor_agent_id,
            agent_slug=payload.actor_slug,
        )
        actor_type = "agent"
        actor_name = actor_agent.display_name
        actor_id = actor_agent.id
    elif user_ctx is not None:
        actor_type = "human"
        actor_name = user_ctx.display_name or user_ctx.username
        actor_id = user_ctx.user_id

    try:
        res = await orchestrator.decide_workspace_task_proposal(
            db=db,
            workspace=ws,
            proposal_id=proposal_id,
            action=payload.action,
            note=payload.note,
            actor_type=actor_type,
            actor_name=actor_name,
            actor_id=actor_id,
            actor_agent=actor_agent,
        )
    except LookupError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
    except PermissionError as exc:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc)) from exc
    return {"ok": True, **res}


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
        headers={"Cache-Control": "no-cache, no-transform", "X-Accel-Buffering": "no"},
    )
