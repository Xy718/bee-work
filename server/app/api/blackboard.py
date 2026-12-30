from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Query, status
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.bridge_hub.hub import bridge_hub
from app.core.auth import AuthContext, require_auth
from app.core.database import get_db
from app.core.events import event_bus
from app.models.agent import AgentProfile
from app.models.base import utc_now
from app.models.collaboration import WorkspaceObjective, WorkspaceTask
from app.models.workspace import Workspace
from app.services.blackboard_service import (
    append_decision_entry,
    ensure_blackboard,
    normalize_guardrails,
    serialize_blackboard,
    snapshot_blackboard_history,
    upsert_deliverable_entry,
    upsert_markdown_section,
)
from app.services.orchestrator import orchestrator
from app.services.topology_service import build_workspace_topology

router = APIRouter(tags=["blackboard"])


class GuardrailInput(BaseModel):
    id: str | None = None
    key: str = Field(min_length=1, max_length=80)
    value: str = Field(min_length=1, max_length=400)


class UpdateBlackboardRequest(BaseModel):
    content: str | None = Field(default=None, max_length=200000)
    guardrails: list[GuardrailInput] | None = None
    summary: str = Field(default="", max_length=240)


class PinToBlackboardRequest(BaseModel):
    title: str = Field(min_length=1, max_length=120)
    content: str = Field(min_length=1, max_length=40000)
    source_author: str = Field(default="", max_length=128)


class RegisterDeliverableRequest(BaseModel):
    agent_id: str = Field(min_length=1, max_length=64)
    title: str = Field(default="", max_length=120)
    path: str = Field(min_length=1, max_length=360)
    summary: str = Field(default="", max_length=300)


class CreateDecisionRequest(BaseModel):
    question: str = Field(min_length=1, max_length=360)
    context: str = Field(default="", max_length=1200)
    options: list[str] = Field(default_factory=list)


class ResolveDecisionRequest(BaseModel):
    resolution: str = Field(min_length=1, max_length=800)
    save_as_guardrail_key: str = Field(default="", max_length=80)
    dispatch_to_agent: bool = True


class RollbackBlackboardRequest(BaseModel):
    target_version: int = Field(ge=1)


class CreateObjectiveRequest(BaseModel):
    title: str = Field(min_length=1, max_length=256)
    description: str = Field(default="")
    progress: int = Field(default=0, ge=0, le=100)


class UpdateObjectiveRequest(BaseModel):
    title: str | None = None
    description: str | None = None
    progress: int | None = Field(default=None, ge=0, le=100)
    status: str | None = None


class CreateTaskRequest(BaseModel):
    title: str = Field(min_length=1, max_length=256)
    description: str = Field(default="")
    status: str = Field(default="todo")
    priority: str = Field(default="normal")
    objective_id: str | None = None
    assignee_agent_id: str | None = None


class UpdateTaskRequest(BaseModel):
    title: str | None = None
    description: str | None = None
    status: str | None = None
    priority: str | None = None
    assignee_agent_id: str | None = None


class UploadAttachmentRequest(BaseModel):
    device_id: str = Field(min_length=1, max_length=64)
    working_dir: str = Field(min_length=1, max_length=512)
    filename: str = Field(default="clipboard.png", max_length=256)
    content_base64: str = Field(min_length=1, max_length=16_000_000)


async def _ensure_workspace_device_bound(db: AsyncSession, workspace_id: str, device_id: str) -> None:
    agent = (
        await db.execute(
            select(AgentProfile)
            .where(
                AgentProfile.workspace_id == workspace_id,
                AgentProfile.device_id == device_id,
                AgentProfile.deleted_at.is_(None),
            )
            .limit(1)
        )
    ).scalar_one_or_none()
    if not agent:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Device is not bound to this workspace")


async def _broadcast_blackboard_update(db: AsyncSession, workspace_id: str, serialized: dict) -> None:
    await event_bus.publish("blackboard.updated", serialized, workspace_id=workspace_id)
    await orchestrator.push_workspace_corridor_contexts(db, workspace_id)


@router.get("/workspaces/{workspace_id}/blackboard")
async def get_blackboard(
    workspace_id: str,
    _ctx: AuthContext = Depends(require_auth),
    db: AsyncSession = Depends(get_db),
):
    bb = await ensure_blackboard(db, workspace_id)
    await db.commit()
    return serialize_blackboard(bb)


@router.put("/workspaces/{workspace_id}/blackboard")
async def update_blackboard(
    workspace_id: str,
    payload: UpdateBlackboardRequest,
    ctx: AuthContext = Depends(require_auth),
    db: AsyncSession = Depends(get_db),
):
    bb = await ensure_blackboard(db, workspace_id)
    actor = ctx.display_name or ctx.username
    st = snapshot_blackboard_history(bb, actor_type="human", summary=payload.summary or "Updated Blackboard")
    if payload.content is not None:
        bb.content = payload.content
    if payload.guardrails is not None:
        # 人类主权区：仅此经由人类认证的端点可改写 guardrails
        st["guardrails"] = normalize_guardrails([g.model_dump() for g in payload.guardrails])
    bb.state_json = st
    bb.version = int(bb.version or 1) + 1
    bb.updated_by = actor
    await db.commit()
    await db.refresh(bb)
    serialized = serialize_blackboard(bb)
    await _broadcast_blackboard_update(db, workspace_id, serialized)
    return serialized


@router.post("/workspaces/{workspace_id}/blackboard/pin")
async def pin_to_blackboard(
    workspace_id: str,
    payload: PinToBlackboardRequest,
    ctx: AuthContext = Depends(require_auth),
    db: AsyncSession = Depends(get_db),
):
    bb = await ensure_blackboard(db, workspace_id)
    actor = ctx.display_name or ctx.username
    summary = (
        f"Pinned '{payload.title.strip()}' from {payload.source_author.strip()}"
        if payload.source_author.strip()
        else f"Pinned '{payload.title.strip()}'"
    )
    st = snapshot_blackboard_history(bb, actor_type="human", summary=summary)
    bb.content = upsert_markdown_section(bb.content or "", payload.title, payload.content)
    bb.state_json = st
    bb.version = int(bb.version or 1) + 1
    bb.updated_by = actor
    await db.commit()
    await db.refresh(bb)
    serialized = serialize_blackboard(bb)
    await _broadcast_blackboard_update(db, workspace_id, serialized)
    return serialized


@router.post("/workspaces/{workspace_id}/blackboard/deliverables", status_code=status.HTTP_201_CREATED)
async def register_blackboard_deliverable(
    workspace_id: str,
    payload: RegisterDeliverableRequest,
    ctx: AuthContext = Depends(require_auth),
    db: AsyncSession = Depends(get_db),
):
    agent = (
        await db.execute(
            select(AgentProfile).where(
                AgentProfile.id == payload.agent_id,
                AgentProfile.workspace_id == workspace_id,
                AgentProfile.deleted_at.is_(None),
            )
        )
    ).scalar_one_or_none()
    if not agent:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Worker not found in workspace")
    bb = await ensure_blackboard(db, workspace_id)
    actor = ctx.display_name or ctx.username
    st = dict(bb.state_json or {})
    st = upsert_deliverable_entry(
        st,
        title=payload.title,
        path=payload.path,
        agent=agent,
        summary=payload.summary,
    )
    bb.state_json = st
    bb.version = int(bb.version or 1) + 1
    bb.updated_by = actor
    await db.commit()
    await db.refresh(bb)
    serialized = serialize_blackboard(bb)
    await _broadcast_blackboard_update(db, workspace_id, serialized)
    return serialized


@router.delete("/workspaces/{workspace_id}/blackboard/deliverables/{deliverable_id}")
async def delete_blackboard_deliverable(
    workspace_id: str,
    deliverable_id: str,
    ctx: AuthContext = Depends(require_auth),
    db: AsyncSession = Depends(get_db),
):
    bb = await ensure_blackboard(db, workspace_id)
    st = dict(bb.state_json or {})
    st["deliverables"] = [
        d for d in (st.get("deliverables") or []) if isinstance(d, dict) and d.get("id") != deliverable_id
    ]
    bb.state_json = st
    bb.updated_by = ctx.display_name or ctx.username
    await db.commit()
    await db.refresh(bb)
    serialized = serialize_blackboard(bb)
    await _broadcast_blackboard_update(db, workspace_id, serialized)
    return serialized


@router.post("/workspaces/{workspace_id}/blackboard/decisions", status_code=status.HTTP_201_CREATED)
async def create_blackboard_decision(
    workspace_id: str,
    payload: CreateDecisionRequest,
    ctx: AuthContext = Depends(require_auth),
    db: AsyncSession = Depends(get_db),
):
    bb = await ensure_blackboard(db, workspace_id)
    actor = ctx.display_name or ctx.username
    st = dict(bb.state_json or {})
    st, _ = append_decision_entry(
        st,
        question=payload.question,
        context=payload.context,
        options=payload.options,
        author_name=actor,
    )
    bb.state_json = st
    bb.version = int(bb.version or 1) + 1
    bb.updated_by = actor
    await db.commit()
    await db.refresh(bb)
    serialized = serialize_blackboard(bb)
    await _broadcast_blackboard_update(db, workspace_id, serialized)
    return serialized


@router.post("/workspaces/{workspace_id}/blackboard/decisions/{decision_id}/resolve")
async def resolve_blackboard_decision(
    workspace_id: str,
    decision_id: str,
    payload: ResolveDecisionRequest,
    ctx: AuthContext = Depends(require_auth),
    db: AsyncSession = Depends(get_db),
):
    ws = (
        await db.execute(select(Workspace).where(Workspace.id == workspace_id, Workspace.deleted_at.is_(None)))
    ).scalar_one_or_none()
    if not ws:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Workspace not found")

    bb = await ensure_blackboard(db, workspace_id)
    actor = ctx.display_name or ctx.username
    st = snapshot_blackboard_history(bb, actor_type="human", summary=f"Resolved decision: {payload.resolution[:60]}")
    decisions = [dict(d) for d in (st.get("decisions") or []) if isinstance(d, dict)]
    target = next((d for d in decisions if d.get("id") == decision_id), None)
    if not target:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Decision item not found")

    target["status"] = "resolved"
    target["resolution"] = payload.resolution.strip()
    target["resolved_by"] = actor
    target["resolved_at"] = utc_now().isoformat()
    st["decisions"] = decisions

    g_key = payload.save_as_guardrail_key.strip()
    if g_key:
        guardrails = [dict(g) for g in (st.get("guardrails") or []) if isinstance(g, dict)]
        existing_g = next((g for g in guardrails if str(g.get("key") or "").lower() == g_key.lower()), None)
        if existing_g:
            existing_g["value"] = payload.resolution.strip()[:400]
            existing_g["updated_at"] = utc_now().isoformat()
        else:
            guardrails.append(
                {
                    "id": f"g-{decision_id[:8]}",
                    "key": g_key[:80],
                    "value": payload.resolution.strip()[:400],
                    "updated_at": utc_now().isoformat(),
                }
            )
        st["guardrails"] = normalize_guardrails(guardrails)

    bb.state_json = st
    bb.version = int(bb.version or 1) + 1
    bb.updated_by = actor
    await db.commit()
    await db.refresh(bb)
    serialized = serialize_blackboard(bb)
    await _broadcast_blackboard_update(db, workspace_id, serialized)

    target_agent_id = str(target.get("agent_id") or "").strip()
    if payload.dispatch_to_agent and target_agent_id:
        await orchestrator.commit_roundtable(
            db=db,
            workspace=ws,
            sender_name=actor,
            sender_id=ctx.user_id,
            target_agent_ids=[target_agent_id],
            contract_summary=f"Blackboard Decision Question: {target.get('question')}",
            instruction=f"Human Ruling: {payload.resolution.strip()}",
        )
    return serialized


@router.post("/workspaces/{workspace_id}/blackboard/rollback")
async def rollback_blackboard(
    workspace_id: str,
    payload: RollbackBlackboardRequest,
    ctx: AuthContext = Depends(require_auth),
    db: AsyncSession = Depends(get_db),
):
    bb = await ensure_blackboard(db, workspace_id)
    cur_state = dict(bb.state_json or {})
    history = [dict(h) for h in (cur_state.get("history") or []) if isinstance(h, dict)]
    snap = next((h for h in history if int(h.get("version") or 0) == payload.target_version), None)
    if not snap:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Target version not found in history")

    actor = ctx.display_name or ctx.username
    st = snapshot_blackboard_history(
        bb,
        actor_type="human",
        summary=f"Rolled back to v{payload.target_version}",
    )
    bb.content = str(snap.get("content") or "")
    st["guardrails"] = normalize_guardrails(list(snap.get("guardrails") or []))
    bb.state_json = st
    bb.version = int(bb.version or 1) + 1
    bb.updated_by = actor
    await db.commit()
    await db.refresh(bb)
    serialized = serialize_blackboard(bb)
    await _broadcast_blackboard_update(db, workspace_id, serialized)
    return serialized


@router.get("/workspaces/{workspace_id}/objectives")
async def list_objectives(
    workspace_id: str,
    _ctx: AuthContext = Depends(require_auth),
    db: AsyncSession = Depends(get_db),
):
    rows = (
        await db.execute(
            select(WorkspaceObjective)
            .where(WorkspaceObjective.workspace_id == workspace_id, WorkspaceObjective.deleted_at.is_(None))
            .order_by(WorkspaceObjective.created_at.desc())
        )
    ).scalars().all()
    return {
        "items": [
            {"id": o.id, "title": o.title, "description": o.description, "progress": o.progress, "status": o.status}
            for o in rows
        ]
    }


@router.post("/workspaces/{workspace_id}/objectives", status_code=status.HTTP_201_CREATED)
async def create_objective(
    workspace_id: str,
    payload: CreateObjectiveRequest,
    _ctx: AuthContext = Depends(require_auth),
    db: AsyncSession = Depends(get_db),
):
    obj = WorkspaceObjective(
        workspace_id=workspace_id,
        title=payload.title.strip(),
        description=payload.description.strip(),
        progress=payload.progress,
    )
    db.add(obj)
    await db.commit()
    await db.refresh(obj)
    return {"id": obj.id, "title": obj.title, "progress": obj.progress, "status": obj.status}


@router.patch("/workspaces/{workspace_id}/objectives/{objective_id}")
async def update_objective(
    workspace_id: str,
    objective_id: str,
    payload: UpdateObjectiveRequest,
    _ctx: AuthContext = Depends(require_auth),
    db: AsyncSession = Depends(get_db),
):
    obj = (
        await db.execute(
            select(WorkspaceObjective).where(
                WorkspaceObjective.id == objective_id,
                WorkspaceObjective.workspace_id == workspace_id,
                WorkspaceObjective.deleted_at.is_(None),
            )
        )
    ).scalar_one_or_none()
    if not obj:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Objective not found")
    for k in ("title", "description", "progress", "status"):
        v = getattr(payload, k)
        if v is not None:
            setattr(obj, k, v)
    await db.commit()
    return {"ok": True}


@router.delete("/workspaces/{workspace_id}/objectives/{objective_id}")
async def delete_objective(
    workspace_id: str,
    objective_id: str,
    _ctx: AuthContext = Depends(require_auth),
    db: AsyncSession = Depends(get_db),
):
    obj = (
        await db.execute(
            select(WorkspaceObjective).where(
                WorkspaceObjective.id == objective_id,
                WorkspaceObjective.workspace_id == workspace_id,
                WorkspaceObjective.deleted_at.is_(None),
            )
        )
    ).scalar_one_or_none()
    if not obj:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Objective not found")
    obj.deleted_at = utc_now()
    await db.commit()
    return {"ok": True}


@router.get("/workspaces/{workspace_id}/tasks")
async def list_tasks(
    workspace_id: str,
    _ctx: AuthContext = Depends(require_auth),
    db: AsyncSession = Depends(get_db),
):
    rows = (
        await db.execute(
            select(WorkspaceTask)
            .where(WorkspaceTask.workspace_id == workspace_id, WorkspaceTask.deleted_at.is_(None))
            .order_by(WorkspaceTask.created_at.desc())
        )
    ).scalars().all()
    return {
        "items": [
            {
                "id": t.id,
                "title": t.title,
                "description": t.description,
                "status": t.status,
                "priority": t.priority,
                "objective_id": t.objective_id,
                "assignee_agent_id": t.assignee_agent_id,
                "created_at": t.created_at.isoformat(),
            }
            for t in rows
        ]
    }


@router.post("/workspaces/{workspace_id}/tasks", status_code=status.HTTP_201_CREATED)
async def create_task(
    workspace_id: str,
    payload: CreateTaskRequest,
    _ctx: AuthContext = Depends(require_auth),
    db: AsyncSession = Depends(get_db),
):
    task = WorkspaceTask(
        workspace_id=workspace_id,
        title=payload.title.strip(),
        description=payload.description.strip(),
        status=payload.status,
        priority=payload.priority,
        objective_id=payload.objective_id,
        assignee_agent_id=payload.assignee_agent_id,
    )
    db.add(task)
    await db.commit()
    await db.refresh(task)
    await event_bus.publish("task.updated", {"action": "created", "task_id": task.id}, workspace_id=workspace_id)
    await orchestrator.push_workspace_corridor_contexts(db, workspace_id)
    return {"id": task.id, "title": task.title, "status": task.status, "priority": task.priority}


@router.patch("/workspaces/{workspace_id}/tasks/{task_id}")
async def update_task(
    workspace_id: str,
    task_id: str,
    payload: UpdateTaskRequest,
    _ctx: AuthContext = Depends(require_auth),
    db: AsyncSession = Depends(get_db),
):
    task = (
        await db.execute(
            select(WorkspaceTask).where(
                WorkspaceTask.id == task_id,
                WorkspaceTask.workspace_id == workspace_id,
                WorkspaceTask.deleted_at.is_(None),
            )
        )
    ).scalar_one_or_none()
    if not task:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Task not found")
    for k in ("title", "description", "status", "priority", "assignee_agent_id"):
        v = getattr(payload, k)
        if v is not None:
            setattr(task, k, v)
    await db.commit()
    await event_bus.publish("task.updated", {"action": "updated", "task_id": task.id}, workspace_id=workspace_id)
    await orchestrator.push_workspace_corridor_contexts(db, workspace_id)
    return {"ok": True}


@router.delete("/workspaces/{workspace_id}/tasks/{task_id}")
async def delete_task(
    workspace_id: str,
    task_id: str,
    _ctx: AuthContext = Depends(require_auth),
    db: AsyncSession = Depends(get_db),
):
    task = (
        await db.execute(
            select(WorkspaceTask).where(
                WorkspaceTask.id == task_id,
                WorkspaceTask.workspace_id == workspace_id,
                WorkspaceTask.deleted_at.is_(None),
            )
        )
    ).scalar_one_or_none()
    if not task:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Task not found")
    task.deleted_at = utc_now()
    await db.commit()
    await event_bus.publish("task.updated", {"action": "deleted", "task_id": task.id}, workspace_id=workspace_id)
    await orchestrator.push_workspace_corridor_contexts(db, workspace_id)
    return {"ok": True}


@router.post("/workspaces/{workspace_id}/tasks/{task_id}/dispatch")
async def dispatch_task(
    workspace_id: str,
    task_id: str,
    ctx: AuthContext = Depends(require_auth),
    db: AsyncSession = Depends(get_db),
):
    ws = (
        await db.execute(select(Workspace).where(Workspace.id == workspace_id, Workspace.deleted_at.is_(None)))
    ).scalar_one_or_none()
    task = (
        await db.execute(
            select(WorkspaceTask).where(
                WorkspaceTask.id == task_id,
                WorkspaceTask.workspace_id == workspace_id,
                WorkspaceTask.deleted_at.is_(None),
            )
        )
    ).scalar_one_or_none()
    if not ws or not task:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Task or workspace not found")
    target_ids = [task.assignee_agent_id] if task.assignee_agent_id else None
    task.status = "in_progress"
    await db.commit()
    await event_bus.publish("task.updated", {"action": "dispatched", "task_id": task.id}, workspace_id=workspace_id)
    if task.assignee_agent_id:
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
        assignee = next((a for a in agents if a.id == task.assignee_agent_id), None)
        if assignee:
            cfg = ws.layout_config or {}
            corridors = cfg.get("corridors") if isinstance(cfg, dict) else []
            topo = build_workspace_topology(agents, corridors if isinstance(corridors, list) else [])
            path_coords = topo.shortest_path_coords((0, 0), (int(assignee.hex_q or 0), int(assignee.hex_r or 0)))
            await event_bus.publish(
                "corridor.pulse",
                {"kind": "trunk_dispatch", "from_slug": "blackboard", "to_slug": assignee.slug, "path": path_coords},
                workspace_id=workspace_id,
            )
    await orchestrator.handle_user_chat(
        db=db,
        workspace=ws,
        sender_name=ctx.display_name or ctx.username,
        sender_id=ctx.user_id,
        content=f"[Blackboard Action Task] {task.title}\n{task.description}".strip(),
        force_target_ids=target_ids,
        mode="trunk",
    )
    return {"ok": True}


@router.get("/workspaces/{workspace_id}/files")
async def browse_device_files(
    workspace_id: str,
    device_id: str = Query(...),
    path: str = Query(...),
    _ctx: AuthContext = Depends(require_auth),
    db: AsyncSession = Depends(get_db),
):
    await _ensure_workspace_device_bound(db, workspace_id, device_id)
    try:
        res = await bridge_hub.call_rpc(device_id, "fs.list", {"path": path})
    except RuntimeError as exc:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc)) from exc
    if not res.get("ok"):
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=res.get("error") or "Failed to list directory")
    return res["result"]


@router.get("/workspaces/{workspace_id}/files/read")
async def read_device_file(
    workspace_id: str,
    device_id: str = Query(...),
    path: str = Query(...),
    _ctx: AuthContext = Depends(require_auth),
    db: AsyncSession = Depends(get_db),
):
    await _ensure_workspace_device_bound(db, workspace_id, device_id)
    try:
        res = await bridge_hub.call_rpc(device_id, "fs.read", {"path": path})
    except RuntimeError as exc:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc)) from exc
    if not res.get("ok"):
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=res.get("error") or "Failed to read file")
    return res["result"]


@router.post("/workspaces/{workspace_id}/attachments", status_code=status.HTTP_201_CREATED)
async def upload_workspace_attachment(
    workspace_id: str,
    payload: UploadAttachmentRequest,
    _ctx: AuthContext = Depends(require_auth),
    db: AsyncSession = Depends(get_db),
):
    await _ensure_workspace_device_bound(db, workspace_id, payload.device_id)
    try:
        res = await bridge_hub.call_rpc(
            payload.device_id,
            "fs.write_attachment",
            {
                "working_dir": payload.working_dir,
                "filename": payload.filename,
                "content_base64": payload.content_base64,
            },
            timeout=15.0,
        )
    except RuntimeError as exc:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc)) from exc
    if not res.get("ok"):
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=res.get("error") or "Failed to upload attachment")
    return res["result"]


@router.get("/workspaces/{workspace_id}/git-status")
async def get_device_git_status(
    workspace_id: str,
    device_id: str = Query(...),
    path: str = Query(...),
    _ctx: AuthContext = Depends(require_auth),
    db: AsyncSession = Depends(get_db),
):
    await _ensure_workspace_device_bound(db, workspace_id, device_id)
    try:
        res = await bridge_hub.call_rpc(device_id, "fs.git_status", {"path": path}, timeout=10.0)
    except RuntimeError as exc:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc)) from exc
    if not res.get("ok"):
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=res.get("error") or "Failed to read git status")
    return res["result"]


@router.get("/workspaces/{workspace_id}/git-diff")
async def get_device_git_diff(
    workspace_id: str,
    device_id: str = Query(...),
    path: str = Query(...),
    file: str = Query(default=""),
    _ctx: AuthContext = Depends(require_auth),
    db: AsyncSession = Depends(get_db),
):
    await _ensure_workspace_device_bound(db, workspace_id, device_id)
    try:
        res = await bridge_hub.call_rpc(device_id, "fs.git_diff", {"path": path, "file": file}, timeout=12.0)
    except RuntimeError as exc:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc)) from exc
    if not res.get("ok"):
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=res.get("error") or "Failed to read git diff")
    return res["result"]
