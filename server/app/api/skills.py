from __future__ import annotations

import asyncio

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.bridge_hub.hub import bridge_hub
from app.core.auth import AuthContext, require_auth
from app.core.database import get_db
from app.models.agent import AgentProfile
from app.models.base import utc_now
from app.models.device import BridgeDevice
from app.models.skill import AgentSkill, Skill

router = APIRouter(tags=["skills"])


class CreateSkillRequest(BaseModel):
    slug: str = Field(min_length=1, max_length=64, pattern=r"^[a-z0-9-]+$")
    name: str = Field(min_length=1, max_length=128)
    description: str = Field(default="")
    category: str = Field(default="general", max_length=64)
    content_md: str = Field(min_length=1)
    scripts: dict[str, str] = Field(default_factory=dict)


class BindAgentSkillRequest(BaseModel):
    skill_id: str


class SyncSharedSkillRequest(BaseModel):
    source_device_id: str
    slug: str


@router.get("/skills")
async def list_skills(
    _ctx: AuthContext = Depends(require_auth),
    db: AsyncSession = Depends(get_db),
):
    """聚合所有在线 Bridge 允许共享的本机真实 SKILL.md 技能列表。"""
    stmt = select(BridgeDevice).where(BridgeDevice.deleted_at.is_(None)).order_by(BridgeDevice.created_at.asc())
    all_devices = (await db.execute(stmt)).scalars().all()
    online_devices = [d for d in all_devices if bridge_hub.is_online(d.id)]

    async def _fetch_from_device(dev: BridgeDevice) -> list[dict]:
        try:
            resp = await bridge_hub.call_rpc(
                dev.id,
                "skill.list",
                {"include_content": True},
                timeout=10.0,
            )
        except Exception:
            return []
        if not resp.get("ok"):
            return []
        out: list[dict] = []
        for item in resp.get("items") or []:
            if not isinstance(item, dict):
                continue
            slug = str(item.get("slug") or "")
            if not slug:
                continue
            scopes = list(item.get("scopes") or [])
            out.append(
                {
                    "id": f"{dev.id}:{slug}",
                    "slug": slug,
                    "name": str(item.get("name") or slug),
                    "description": str(item.get("description") or ""),
                    "category": scopes[0] if scopes else "local",
                    "scopes": scopes,
                    "location_scope": str(item.get("location_scope") or "global"),
                    "skill_dir": str(item.get("skill_dir") or ""),
                    "files": list(item.get("files") or []),
                    "content_md": str(item.get("content_md") or ""),
                    "device_id": dev.id,
                    "device_name": dev.name,
                    "updated_at": str(item.get("updated_at") or ""),
                    "is_shared": True,
                }
            )
        return out

    groups = await asyncio.gather(*(_fetch_from_device(d) for d in online_devices))
    shared_items = [sk for g in groups for sk in g]
    shared_items.sort(key=lambda x: (x["slug"].lower(), x["device_name"].lower()))

    return {
        "online_nodes": len(online_devices),
        "items": shared_items,
    }


@router.post("/skills", status_code=status.HTTP_201_CREATED)
async def create_skill(
    payload: CreateSkillRequest,
    _ctx: AuthContext = Depends(require_auth),
    db: AsyncSession = Depends(get_db),
):
    dup = (
        await db.execute(select(Skill).where(Skill.slug == payload.slug, Skill.deleted_at.is_(None)))
    ).scalar_one_or_none()
    if dup:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="Skill slug already exists")
    skill = Skill(
        slug=payload.slug,
        name=payload.name.strip(),
        description=payload.description.strip(),
        category=payload.category.strip(),
        content_md=payload.content_md,
        scripts=payload.scripts,
    )
    db.add(skill)
    await db.commit()
    await db.refresh(skill)
    return {"id": skill.id, "slug": skill.slug, "name": skill.name}


@router.delete("/skills/{skill_id}")
async def delete_skill(
    skill_id: str,
    _ctx: AuthContext = Depends(require_auth),
    db: AsyncSession = Depends(get_db),
):
    skill = (
        await db.execute(select(Skill).where(Skill.id == skill_id, Skill.deleted_at.is_(None)))
    ).scalar_one_or_none()
    if not skill:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Skill not found")
    skill.deleted_at = utc_now()
    await db.commit()
    return {"ok": True}


@router.post("/agents/{agent_id}/skills/sync-shared")
async def sync_shared_skill_to_agent(
    agent_id: str,
    payload: SyncSharedSkillRequest,
    _ctx: AuthContext = Depends(require_auth),
    db: AsyncSession = Depends(get_db),
):
    """将某台 Bridge 共享出来的本机技能同步写入目标工蜂的工作目录原生技能路径。"""
    agent = (
        await db.execute(select(AgentProfile).where(AgentProfile.id == agent_id, AgentProfile.deleted_at.is_(None)))
    ).scalar_one_or_none()
    if not agent:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Agent not found")
    if not agent.device_id or not bridge_hub.is_online(agent.device_id):
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="Target bridge is offline")
    if not agent.working_dir:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Target agent has no working_dir")
    if not bridge_hub.is_online(payload.source_device_id):
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="Source bridge is offline")

    src_resp = await bridge_hub.call_rpc(
        payload.source_device_id,
        "skill.list",
        {"slug": payload.slug, "include_content": True},
        timeout=10.0,
    )
    items = src_resp.get("items") or []
    if not src_resp.get("ok") or not items:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Shared skill not found on source bridge")

    src_skill = items[0]
    sync_res = await bridge_hub.call_rpc(
        agent.device_id,
        "skill.sync",
        {
            "provider_id": agent.provider_id,
            "working_dir": agent.working_dir,
            "skills": [
                {
                    "slug": src_skill["slug"],
                    "content_md": src_skill.get("content_md") or "",
                    "scripts": src_skill.get("scripts") or {},
                }
            ],
        },
        timeout=12.0,
    )
    if not sync_res.get("ok"):
        raise HTTPException(status_code=status.HTTP_502_BAD_GATEWAY, detail=str(sync_res.get("error") or "Sync failed"))

    synced = (sync_res.get("result") or {}).get("synced") or []
    return {
        "ok": True,
        "slug": src_skill["slug"],
        "synced_path": synced[0]["path"] if synced else "",
    }


@router.get("/agents/{agent_id}/skills")
async def list_agent_skills(
    agent_id: str,
    _ctx: AuthContext = Depends(require_auth),
    db: AsyncSession = Depends(get_db),
):
    bindings = (
        await db.execute(
            select(AgentSkill, Skill)
            .join(Skill, AgentSkill.skill_id == Skill.id)
            .where(
                AgentSkill.agent_profile_id == agent_id,
                AgentSkill.deleted_at.is_(None),
                Skill.deleted_at.is_(None),
            )
        )
    ).all()
    return {
        "items": [
            {
                "id": b.id,
                "skill_id": s.id,
                "slug": s.slug,
                "name": s.name,
                "sync_status": b.sync_status,
                "synced_path": b.synced_path,
                "sync_error": b.sync_error,
            }
            for b, s in bindings
        ]
    }


FALLBACK_OBJECTIVE_SKILL = {
    "slug": "bee-objective",
    "name": "目标下达",
    "description": "在中央黑板立项创建办公室目标、拆解多岗位看板事项，并通过 3D 过道分派推进或挂起规则冲突",
    "scopes": ["builtin", "claude", "codex", "antigravity"],
    "location_scope": "builtin",
    "is_builtin": True,
    "is_worker_local": False,
}


@router.get("/agents/{agent_id}/available-skills")
async def list_agent_available_skills(
    agent_id: str,
    _ctx: AuthContext = Depends(require_auth),
    db: AsyncSession = Depends(get_db),
):
    """查询指定工蜂在当前设备、通道与专属工作目录下可直接通过 @工蜂 /skill 调用的技能列表。"""
    agent = (
        await db.execute(select(AgentProfile).where(AgentProfile.id == agent_id, AgentProfile.deleted_at.is_(None)))
    ).scalar_one_or_none()
    if not agent:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Agent not found")

    items: list[dict] = []
    device_online = bool(agent.device_id and bridge_hub.is_online(agent.device_id))
    if device_online and agent.device_id:
        try:
            resp = await bridge_hub.call_rpc(
                agent.device_id,
                "skill.list",
                {
                    "include_content": False,
                    "provider_id": agent.provider_id,
                    "working_dir": agent.working_dir or "",
                },
                timeout=8.0,
            )
            if resp.get("ok"):
                for raw in resp.get("items") or []:
                    if not isinstance(raw, dict):
                        continue
                    slug = str(raw.get("slug") or "").strip()
                    if not slug:
                        continue
                    scopes = list(raw.get("scopes") or [])
                    is_builtin = bool(raw.get("is_builtin")) or slug == "bee-objective"
                    is_worker_local = bool(raw.get("is_worker_local"))
                    if (
                        not is_builtin
                        and not is_worker_local
                        and agent.provider_id
                        and scopes
                        and agent.provider_id not in scopes
                        and "custom" not in scopes
                        and "builtin" not in scopes
                    ):
                        continue
                    items.append(
                        {
                            "slug": slug,
                            "name": str(raw.get("name") or slug),
                            "description": str(raw.get("description") or ""),
                            "scopes": scopes,
                            "location_scope": str(raw.get("location_scope") or ("builtin" if is_builtin else "global")),
                            "is_builtin": is_builtin,
                            "is_worker_local": is_worker_local,
                        }
                    )
        except Exception:
            items = []

    if not any(it["slug"] == "bee-objective" for it in items):
        items.insert(0, dict(FALLBACK_OBJECTIVE_SKILL))

    items.sort(
        key=lambda x: (
            0 if x.get("is_builtin") else 1 if x.get("is_worker_local") else 2,
            str(x.get("slug") or "").lower(),
        )
    )
    return {
        "agent_id": agent.id,
        "provider_id": agent.provider_id,
        "device_online": device_online,
        "items": items,
    }
