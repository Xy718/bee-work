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
from app.models.collaboration import Blackboard, WorkspaceObjective, WorkspaceTask
from app.models.workspace import Workspace
from app.services.orchestrator import orchestrator

router = APIRouter(tags=["blackboard"])


class UpdateBlackboardRequest(BaseModel):
    content: str = Field(max_length=200000)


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


@router.get("/workspaces/{workspace_id}/blackboard")
async def get_blackboard(
    workspace_id: str,
    _ctx: AuthContext = Depends(require_auth),
    db: AsyncSession = Depends(get_db),
):
    bb = (
        await db.execute(
            select(Blackboard).where(Blackboard.workspace_id == workspace_id, Blackboard.deleted_at.is_(None)).limit(1)
        )
    ).scalar_one_or_none()
    if bb is None:
        return {"workspace_id": workspace_id, "content": "", "version": 1, "updated_by": "system"}
    return {
        "id": bb.id,
        "workspace_id": bb.workspace_id,
        "content": bb.content,
        "version": bb.version,
        "updated_by": bb.updated_by,
        "updated_at": bb.updated_at.isoformat() if bb.updated_at else None,
    }


@router.put("/workspaces/{workspace_id}/blackboard")
async def update_blackboard(
    workspace_id: str,
    payload: UpdateBlackboardRequest,
    ctx: AuthContext = Depends(require_auth),
    db: AsyncSession = Depends(get_db),
):
    bb = (
        await db.execute(
            select(Blackboard).where(Blackboard.workspace_id == workspace_id, Blackboard.deleted_at.is_(None)).limit(1)
        )
    ).scalar_one_or_none()
    if bb is None:
        bb = Blackboard(workspace_id=workspace_id, content=payload.content, version=1, updated_by=ctx.username)
        db.add(bb)
    else:
        bb.content = payload.content
        bb.version += 1
        bb.updated_by = ctx.username
    await db.commit()
    await db.refresh(bb)
    await event_bus.publish(
        "blackboard.updated",
        {"content": bb.content, "version": bb.version, "updated_by": bb.updated_by},
        workspace_id=workspace_id,
    )
    return {"id": bb.id, "content": bb.content, "version": bb.version, "updated_by": bb.updated_by}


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
    await orchestrator.handle_user_chat(
        db=db,
        workspace=ws,
        sender_name=ctx.display_name or ctx.username,
        sender_id=ctx.user_id,
        content=f"请执行任务：{task.title}\n{task.description}".strip(),
        force_target_ids=target_ids,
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
