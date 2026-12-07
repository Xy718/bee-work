from __future__ import annotations

from datetime import datetime

from sqlalchemy import DateTime, ForeignKey, Index, String, Text, text
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import BaseModel, JsonType


class Skill(BaseModel):
    __tablename__ = "skills"

    slug: Mapped[str] = mapped_column(String(64), nullable=False)
    name: Mapped[str] = mapped_column(String(128), nullable=False)
    description: Mapped[str] = mapped_column(Text, nullable=False, default="")
    category: Mapped[str] = mapped_column(String(64), nullable=False, default="general")
    content_md: Mapped[str] = mapped_column(Text, nullable=False)
    scripts: Mapped[dict] = mapped_column(JsonType, nullable=False, default=dict)
    is_builtin: Mapped[bool] = mapped_column(default=False, nullable=False)

    __table_args__ = (
        Index(
            "uq_skills_slug_active",
            "slug",
            unique=True,
            postgresql_where=text("deleted_at IS NULL"),
        ),
    )


class AgentSkill(BaseModel):
    __tablename__ = "agent_skills"

    agent_profile_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("agent_profiles.id"), nullable=False, index=True
    )
    skill_id: Mapped[str] = mapped_column(String(36), ForeignKey("skills.id"), nullable=False, index=True)
    sync_status: Mapped[str] = mapped_column(String(32), nullable=False, default="pending")
    synced_path: Mapped[str] = mapped_column(String(512), nullable=False, default="")
    last_synced_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    sync_error: Mapped[str] = mapped_column(Text, nullable=False, default="")

    __table_args__ = (
        Index(
            "uq_agent_skills_pair_active",
            "agent_profile_id",
            "skill_id",
            unique=True,
            postgresql_where=text("deleted_at IS NULL"),
        ),
    )
