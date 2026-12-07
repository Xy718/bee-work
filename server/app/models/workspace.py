from __future__ import annotations

from sqlalchemy import Index, Integer, String, Text, text
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import BaseModel, JsonType


class Workspace(BaseModel):
    __tablename__ = "workspaces"

    slug: Mapped[str] = mapped_column(String(64), nullable=False)
    name: Mapped[str] = mapped_column(String(128), nullable=False)
    description: Mapped[str] = mapped_column(Text, nullable=False, default="")
    max_collaboration_depth: Mapped[int] = mapped_column(Integer, nullable=False, default=3)
    layout_config: Mapped[dict] = mapped_column(JsonType, nullable=False, default=dict)

    __table_args__ = (
        Index(
            "uq_workspaces_slug_active",
            "slug",
            unique=True,
            postgresql_where=text("deleted_at IS NULL"),
        ),
    )


class WorkspaceTemplate(BaseModel):
    __tablename__ = "workspace_templates"

    slug: Mapped[str] = mapped_column(String(64), nullable=False)
    name: Mapped[str] = mapped_column(String(128), nullable=False)
    description: Mapped[str] = mapped_column(Text, nullable=False, default="")
    category: Mapped[str] = mapped_column(String(64), nullable=False, default="general")
    agents_spec: Mapped[list] = mapped_column(JsonType, nullable=False, default=list)
    blackboard_seed: Mapped[str] = mapped_column(Text, nullable=False, default="")

    __table_args__ = (
        Index(
            "uq_workspace_templates_slug_active",
            "slug",
            unique=True,
            postgresql_where=text("deleted_at IS NULL"),
        ),
    )


class AppSetting(BaseModel):
    __tablename__ = "app_settings"

    key: Mapped[str] = mapped_column(String(128), nullable=False)
    value: Mapped[dict] = mapped_column(JsonType, nullable=False, default=dict)

    __table_args__ = (
        Index(
            "uq_app_settings_key_active",
            "key",
            unique=True,
            postgresql_where=text("deleted_at IS NULL"),
        ),
    )
