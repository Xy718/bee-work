from __future__ import annotations

from fastapi import APIRouter, Body, Depends, HTTPException, Query, status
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
    extract_or_migrate_rules,
    normalize_guardrails,
    normalize_office_rules,
    render_rules_markdown,
    serialize_blackboard,
    snapshot_blackboard_history,
    upsert_deliverable_entry,
    upsert_markdown_section,
)
from app.services.orchestrator import orchestrator

router = APIRouter(tags=["blackboard"])


class GuardrailInput(BaseModel):
    id: str | None = None
    key: str = Field(min_length=1, max_length=80)
    value: str = Field(min_length=1, max_length=400)


class OfficeRuleInput(BaseModel):
    id: str | None = None
    title: str = Field(min_length=1, max_length=100)
    content: str = Field(min_length=1, max_length=1200)
    enabled: bool = True
    require_approval: bool = False
    agent_ids: list[str] = Field(default_factory=list)


class UpdateBlackboardRequest(BaseModel):
    content: str | None = Field(default=None, max_length=200000)
    rules: list[OfficeRuleInput] | None = None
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
    lead_agent_id: str | None = None
    auto_dispatch: bool = False


class KickoffObjectiveRequest(BaseModel):
    lead_agent_id: str | None = None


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
    objective_id: str | None = None
    assignee_agent_id: str | None = None
    clear_assignee: bool = False


class DispatchTaskRequest(BaseModel):
    assignee_agent_id: str | None = None


class ResolveTaskBlockerRequest(BaseModel):
    resolution: str = Field(min_length=1, max_length=1000)
    dispatch: bool = True
    mark_done: bool = False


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
    st = snapshot_blackboard_history(bb, actor_type="human", summary=payload.summary or "Updated Office Rules")
    if payload.rules is not None:
        norm_rules = normalize_office_rules([r.model_dump() for r in payload.rules])
        st["rules"] = norm_rules
        st["guardrails"] = []
        if payload.content is None:
            bb.content = render_rules_markdown(norm_rules)
    if payload.content is not None:
        bb.content = payload.content
    if payload.guardrails is not None:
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
    clean_title = payload.title.strip()
    summary = (
        f"Pinned '{clean_title}' from {payload.source_author.strip()}"
        if payload.source_author.strip()
        else f"Pinned '{clean_title}'"
    )
    st = snapshot_blackboard_history(bb, actor_type="human", summary=summary)
    if "rules" in st and isinstance(st.get("rules"), list):
        cur_rules = extract_or_migrate_rules(bb)
        existing = next((r for r in cur_rules if r["title"].lower() == clean_title.lower()), None)
        if existing:
            existing["content"] = payload.content.strip()[:1200]
            existing["enabled"] = True
        else:
            cur_rules.append(
                {
                    "title": clean_title[:100],
                    "content": payload.content.strip()[:1200],
                    "enabled": True,
                    "require_approval": False,
                    "agent_ids": [],
                }
            )
        norm_rules = normalize_office_rules(cur_rules)
        st["rules"] = norm_rules
        bb.content = render_rules_markdown(norm_rules)
    else:
        bb.content = upsert_markdown_section(bb.content or "", clean_title, payload.content)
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

    linked_tid = str(target.get("task_id") or "").strip()
    if linked_tid:
        linked_task = (
            await db.execute(
                select(WorkspaceTask).where(
                    WorkspaceTask.id == linked_tid,
                    WorkspaceTask.workspace_id == workspace_id,
                    WorkspaceTask.deleted_at.is_(None),
                )
            )
        ).scalar_one_or_none()
        if linked_task and linked_task.status == "blocked":
            linked_task.status = (
                "in_progress" if (payload.dispatch_to_agent and target.get("agent_id")) else "todo"
            )
            linked_task.description = payload.resolution.strip()

    await db.commit()
    await db.refresh(bb)
    serialized = serialize_blackboard(bb)
    await _broadcast_blackboard_update(db, workspace_id, serialized)
    if linked_tid:
        await event_bus.publish("task.updated", {"action": "unblocked", "task_id": linked_tid}, workspace_id=workspace_id)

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
    if "rules" in snap and isinstance(snap.get("rules"), list):
        st["rules"] = normalize_office_rules(list(snap.get("rules") or []))
    st["guardrails"] = normalize_guardrails(list(snap.get("guardrails") or []))
    bb.state_json = st
    bb.version = int(bb.version or 1) + 1
    bb.updated_by = actor
    await db.commit()
    await db.refresh(bb)
    serialized = serialize_blackboard(bb)
    await _broadcast_blackboard_update(db, workspace_id, serialized)
    return serialized


def _serialize_objective(o: WorkspaceObjective) -> dict:
    return {
        "id": o.id,
        "title": o.title,
        "description": o.description,
        "progress": o.progress,
        "status": o.status,
        "created_at": o.created_at.isoformat() if o.created_at else "",
    }


def _extract_inline_assignee(agents: list[AgentProfile], raw_title: str) -> tuple[str, str | None]:
    text = raw_title.strip()
    if "@" not in text or not agents:
        return text, None
    candidates: list[tuple[str, str]] = []
    for ag in agents:
        if ag.display_name and ag.display_name.strip():
            candidates.append((f"@{ag.display_name.strip()}", ag.id))
        if ag.slug and ag.slug.strip():
            candidates.append((f"@{ag.slug.strip()}", ag.id))
    candidates.sort(key=lambda pair: len(pair[0]), reverse=True)
    lowered = text.lower()
    for token, aid in candidates:
        idx = lowered.find(token.lower())
        if idx >= 0:
            cleaned = (text[:idx] + " " + text[idx + len(token) :]).strip()
            cleaned = " ".join(cleaned.split())
            return (cleaned or text), aid
    return text, None


async def _sync_objective_progress(db: AsyncSession, workspace_id: str, objective_id: str | None) -> bool:
    if not objective_id:
        return False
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
        return False
    rows = (
        await db.execute(
            select(WorkspaceTask).where(
                WorkspaceTask.workspace_id == workspace_id,
                WorkspaceTask.objective_id == objective_id,
                WorkspaceTask.deleted_at.is_(None),
            )
        )
    ).scalars().all()
    if not rows:
        next_prog = 0
    else:
        done_cnt = sum(1 for r in rows if r.status == "done")
        next_prog = int(round(done_cnt * 100 / len(rows)))
    if obj.progress != next_prog:
        obj.progress = next_prog
        return True
    return False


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
            .order_by(WorkspaceObjective.created_at.asc())
        )
    ).scalars().all()
    return {"items": [_serialize_objective(o) for o in rows]}


@router.post("/workspaces/{workspace_id}/objectives", status_code=status.HTTP_201_CREATED)
async def create_objective(
    workspace_id: str,
    payload: CreateObjectiveRequest,
    ctx: AuthContext = Depends(require_auth),
    db: AsyncSession = Depends(get_db),
):
    ws = (
        await db.execute(select(Workspace).where(Workspace.id == workspace_id, Workspace.deleted_at.is_(None)))
    ).scalar_one_or_none()
    if not ws:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Workspace not found")

    clean_title = payload.title.strip()
    lead_id = payload.lead_agent_id or None
    if "@" in clean_title and not lead_id:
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
        clean_title, lead_id = _extract_inline_assignee(agents, clean_title)

    obj = WorkspaceObjective(
        workspace_id=workspace_id,
        title=clean_title,
        description=payload.description.strip(),
        progress=payload.progress,
    )
    db.add(obj)
    await db.commit()
    await db.refresh(obj)
    serialized = _serialize_objective(obj)
    await event_bus.publish("objective.updated", {"action": "created", "objective": serialized}, workspace_id=workspace_id)

    if payload.auto_dispatch:
        await orchestrator.kickoff_objective(
            db=db,
            workspace=ws,
            objective=obj,
            lead_agent_id=lead_id,
            sender_name=ctx.display_name or ctx.username,
            sender_id=ctx.user_id,
        )
    else:
        await orchestrator.push_workspace_corridor_contexts(db, workspace_id)
    return serialized


@router.post("/workspaces/{workspace_id}/objectives/{objective_id}/kickoff")
async def kickoff_existing_objective(
    workspace_id: str,
    objective_id: str,
    payload: KickoffObjectiveRequest | None = Body(default=None),
    ctx: AuthContext = Depends(require_auth),
    db: AsyncSession = Depends(get_db),
):
    ws = (
        await db.execute(select(Workspace).where(Workspace.id == workspace_id, Workspace.deleted_at.is_(None)))
    ).scalar_one_or_none()
    obj = (
        await db.execute(
            select(WorkspaceObjective).where(
                WorkspaceObjective.id == objective_id,
                WorkspaceObjective.workspace_id == workspace_id,
                WorkspaceObjective.deleted_at.is_(None),
            )
        )
    ).scalar_one_or_none()
    if not ws or not obj:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Objective or workspace not found")
    if obj.status == "done":
        obj.status = "active"
        await db.commit()
        await event_bus.publish(
            "objective.updated",
            {"action": "reopened", "objective": _serialize_objective(obj)},
            workspace_id=workspace_id,
        )
    dispatched = await orchestrator.kickoff_objective(
        db=db,
        workspace=ws,
        objective=obj,
        lead_agent_id=payload.lead_agent_id if payload else None,
        sender_name=ctx.display_name or ctx.username,
        sender_id=ctx.user_id,
    )
    return {"ok": True, "dispatched": dispatched}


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
            setattr(obj, k, v.strip() if isinstance(v, str) else v)
    await db.commit()
    await db.refresh(obj)
    serialized = _serialize_objective(obj)
    await event_bus.publish("objective.updated", {"action": "updated", "objective": serialized}, workspace_id=workspace_id)
    await orchestrator.push_workspace_corridor_contexts(db, workspace_id)
    return {"ok": True, **serialized}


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
    now = utc_now()
    obj.deleted_at = now
    child_tasks = (
        await db.execute(
            select(WorkspaceTask).where(
                WorkspaceTask.workspace_id == workspace_id,
                WorkspaceTask.objective_id == objective_id,
                WorkspaceTask.deleted_at.is_(None),
            )
        )
    ).scalars().all()
    for ct in child_tasks:
        ct.deleted_at = now
    await db.commit()
    await event_bus.publish("objective.updated", {"action": "deleted", "objective_id": objective_id}, workspace_id=workspace_id)
    if child_tasks:
        await event_bus.publish("task.updated", {"action": "deleted_objective", "objective_id": objective_id}, workspace_id=workspace_id)
    await orchestrator.push_workspace_corridor_contexts(db, workspace_id)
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
            .order_by(WorkspaceTask.created_at.asc())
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
    clean_title = payload.title.strip()
    assignee_id = payload.assignee_agent_id or None
    if not assignee_id and "@" in clean_title:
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
        clean_title, assignee_id = _extract_inline_assignee(agents, clean_title)

    task = WorkspaceTask(
        workspace_id=workspace_id,
        title=clean_title,
        description=payload.description.strip(),
        status=payload.status,
        priority=payload.priority,
        objective_id=payload.objective_id or None,
        assignee_agent_id=assignee_id,
    )
    db.add(task)
    await db.flush()
    prog_changed = await _sync_objective_progress(db, workspace_id, task.objective_id)
    await db.commit()
    await db.refresh(task)
    await event_bus.publish("task.updated", {"action": "created", "task_id": task.id}, workspace_id=workspace_id)
    if prog_changed:
        await event_bus.publish("objective.updated", {"objective_id": task.objective_id}, workspace_id=workspace_id)
    await orchestrator.push_workspace_corridor_contexts(db, workspace_id)
    return {
        "id": task.id,
        "title": task.title,
        "description": task.description,
        "status": task.status,
        "priority": task.priority,
        "objective_id": task.objective_id,
        "assignee_agent_id": task.assignee_agent_id,
    }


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
    prev_obj_id = task.objective_id
    for k in ("title", "description", "status", "priority", "objective_id"):
        v = getattr(payload, k)
        if v is not None:
            setattr(task, k, v.strip() if isinstance(v, str) else v)
    if payload.clear_assignee:
        task.assignee_agent_id = None
    elif payload.assignee_agent_id is not None:
        task.assignee_agent_id = payload.assignee_agent_id or None
    await db.flush()
    c1 = await _sync_objective_progress(db, workspace_id, prev_obj_id)
    c2 = (
        await _sync_objective_progress(db, workspace_id, task.objective_id)
        if task.objective_id != prev_obj_id
        else False
    )
    await db.commit()
    await event_bus.publish("task.updated", {"action": "updated", "task_id": task.id}, workspace_id=workspace_id)
    if c1 or c2:
        await event_bus.publish(
            "objective.updated",
            {"objective_id": task.objective_id or prev_obj_id},
            workspace_id=workspace_id,
        )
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
    obj_id = task.objective_id
    task.deleted_at = utc_now()
    await db.flush()
    prog_changed = await _sync_objective_progress(db, workspace_id, obj_id)
    await db.commit()
    await event_bus.publish("task.updated", {"action": "deleted", "task_id": task.id}, workspace_id=workspace_id)
    if prog_changed:
        await event_bus.publish("objective.updated", {"objective_id": obj_id}, workspace_id=workspace_id)
    await orchestrator.push_workspace_corridor_contexts(db, workspace_id)
    return {"ok": True}


@router.post("/workspaces/{workspace_id}/tasks/{task_id}/dispatch")
async def dispatch_task(
    workspace_id: str,
    task_id: str,
    payload: DispatchTaskRequest | None = Body(default=None),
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
    if payload and payload.assignee_agent_id:
        task.assignee_agent_id = payload.assignee_agent_id
    task.status = "in_progress"
    await db.flush()
    await _sync_objective_progress(db, workspace_id, task.objective_id)
    await db.commit()
    await event_bus.publish("task.updated", {"action": "dispatched", "task_id": task.id}, workspace_id=workspace_id)
    await orchestrator.dispatch_blackboard_task(
        db=db,
        workspace=ws,
        task=task,
        sender_name=ctx.display_name or ctx.username,
        sender_id=ctx.user_id,
    )
    return {"ok": True, "status": task.status}


@router.post("/workspaces/{workspace_id}/tasks/{task_id}/resolve-blocker")
async def resolve_task_blocker(
    workspace_id: str,
    task_id: str,
    payload: ResolveTaskBlockerRequest,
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

    actor = ctx.display_name or ctx.username
    ruling = payload.resolution.strip()
    prior_note = (task.description or "").strip()

    #同步关闭关联的待裁决记录，防止旧结构残留未关闭状态
    bb = await ensure_blackboard(db, workspace_id)
    st = dict(bb.state_json or {})
    decisions = [dict(d) for d in (st.get("decisions") or []) if isinstance(d, dict)]
    dec_changed = False
    for dec in decisions:
        if dec.get("status") != "open":
            continue
        if dec.get("task_id") == task.id or (task.assignee_agent_id and dec.get("agent_id") == task.assignee_agent_id):
            dec["status"] = "resolved"
            dec["resolution"] = ruling
            dec["resolved_by"] = actor
            dec["resolved_at"] = utc_now().isoformat()
            dec_changed = True
    if dec_changed:
        st["decisions"] = decisions
        bb.state_json = st
        bb.updated_by = actor

    should_dispatch = payload.dispatch and not payload.mark_done and bool(task.assignee_agent_id)
    if payload.mark_done:
        task.status = "done"
    elif should_dispatch:
        task.status = "in_progress"
    else:
        task.status = "todo"
    task.description = ruling

    await db.flush()
    prog_changed = await _sync_objective_progress(db, workspace_id, task.objective_id)
    await db.commit()
    if dec_changed:
        await db.refresh(bb)
        await _broadcast_blackboard_update(db, workspace_id, serialize_blackboard(bb))
    await event_bus.publish("task.updated", {"action": "unblocked", "task_id": task.id}, workspace_id=workspace_id)
    if prog_changed:
        await event_bus.publish("objective.updated", {"objective_id": task.objective_id}, workspace_id=workspace_id)

    if should_dispatch:
        await orchestrator.dispatch_blackboard_task(
            db=db,
            workspace=ws,
            task=task,
            sender_name=actor,
            sender_id=ctx.user_id,
            human_ruling=ruling,
            blocker_context=prior_note,
        )
    else:
        await orchestrator.push_workspace_corridor_contexts(db, workspace_id)
    return {"ok": True, "status": task.status}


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
