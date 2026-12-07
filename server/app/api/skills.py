from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.bridge_hub.hub import bridge_hub
from app.core.auth import AuthContext, require_auth
from app.core.database import get_db
from app.models.agent import AgentProfile
from app.models.base import utc_now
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


@router.get("/skills")
async def list_skills(
    _ctx: AuthContext = Depends(require_auth),
    db: AsyncSession = Depends(get_db),
):
    rows = (
        await db.execute(select(Skill).where(Skill.deleted_at.is_(None)).order_by(Skill.is_builtin.desc(), Skill.created_at.desc()))
    ).scalars().all()
    return {
        "items": [
            {
                "id": s.id,
                "slug": s.slug,
                "name": s.name,
                "description": s.description,
                "category": s.category,
                "content_md": s.content_md,
                "scripts": s.scripts or {},
                "is_builtin": s.is_builtin,
            }
            for s in rows
        ]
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


@router.post("/agents/{agent_id}/skills")
async def bind_agent_skill(
    agent_id: str,
    payload: BindAgentSkillRequest,
    _ctx: AuthContext = Depends(require_auth),
    db: AsyncSession = Depends(get_db),
):
    agent = (
        await db.execute(select(AgentProfile).where(AgentProfile.id == agent_id, AgentProfile.deleted_at.is_(None)))
    ).scalar_one_or_none()
    skill = (
        await db.execute(select(Skill).where(Skill.id == payload.skill_id, Skill.deleted_at.is_(None)))
    ).scalar_one_or_none()
    if not agent or not skill:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Agent or skill not found")

    binding = (
        await db.execute(
            select(AgentSkill).where(
                AgentSkill.agent_profile_id == agent.id,
                AgentSkill.skill_id == skill.id,
                AgentSkill.deleted_at.is_(None),
            )
        )
    ).scalar_one_or_none()
    if binding is None:
        binding = AgentSkill(agent_profile_id=agent.id, skill_id=skill.id, sync_status="pending")
        db.add(binding)
        await db.commit()
        await db.refresh(binding)

    if agent.device_id and bridge_hub.is_online(agent.device_id) and agent.working_dir:
        try:
            res = await bridge_hub.call_rpc(
                agent.device_id,
                "skill.sync",
                {
                    "provider_id": agent.provider_id,
                    "working_dir": agent.working_dir,
                    "skills": [
                        {
                            "slug": skill.slug,
                            "content_md": skill.content_md,
                            "scripts": skill.scripts or {},
                        }
                    ],
                },
            )
            if res.get("ok"):
                synced_items = (res.get("result") or {}).get("synced") or []
                binding.sync_status = "synced"
                binding.synced_path = synced_items[0]["path"] if synced_items else ""
                binding.last_synced_at = utc_now()
                binding.sync_error = ""
            else:
                binding.sync_status = "error"
                binding.sync_error = str(res.get("error") or "Sync failed")
        except Exception as exc:
            binding.sync_status = "error"
            binding.sync_error = str(exc)
        await db.commit()

    return {
        "id": binding.id,
        "skill_id": skill.id,
        "slug": skill.slug,
        "sync_status": binding.sync_status,
        "synced_path": binding.synced_path,
        "sync_error": binding.sync_error,
    }


@router.delete("/agents/{agent_id}/skills/{skill_id}")
async def unbind_agent_skill(
    agent_id: str,
    skill_id: str,
    _ctx: AuthContext = Depends(require_auth),
    db: AsyncSession = Depends(get_db),
):
    agent = (
        await db.execute(select(AgentProfile).where(AgentProfile.id == agent_id, AgentProfile.deleted_at.is_(None)))
    ).scalar_one_or_none()
    skill = (
        await db.execute(select(Skill).where(Skill.id == skill_id, Skill.deleted_at.is_(None)))
    ).scalar_one_or_none()
    binding = (
        await db.execute(
            select(AgentSkill).where(
                AgentSkill.agent_profile_id == agent_id,
                AgentSkill.skill_id == skill_id,
                AgentSkill.deleted_at.is_(None),
            )
        )
    ).scalar_one_or_none()
    if not binding:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Skill binding not found")

    if agent and skill and agent.device_id and bridge_hub.is_online(agent.device_id) and agent.working_dir:
        try:
            await bridge_hub.call_rpc(
                agent.device_id,
                "skill.sync",
                {
                    "provider_id": agent.provider_id,
                    "working_dir": agent.working_dir,
                    "skills": [],
                    "remove_slugs": [skill.slug],
                },
            )
        except Exception:
            pass

    binding.deleted_at = utc_now()
    await db.commit()
    return {"ok": True}
