from __future__ import annotations

from datetime import datetime

from sqlalchemy import Boolean, DateTime, ForeignKey, Integer, String, Text
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import BaseModel, JsonType


class WorkspaceMessage(BaseModel):
    __tablename__ = "workspace_messages"

    workspace_id: Mapped[str] = mapped_column(String(36), ForeignKey("workspaces.id"), nullable=False, index=True)
    sender_type: Mapped[str] = mapped_column(String(32), nullable=False, default="human")
    sender_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    sender_name: Mapped[str] = mapped_column(String(128), nullable=False, default="User")
    content: Mapped[str] = mapped_column(Text, nullable=False, default="")
    mentions: Mapped[list] = mapped_column(JsonType, nullable=False, default=list)
    causation_id: Mapped[str | None] = mapped_column(String(36), nullable=True, index=True)
    collaboration_depth: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    status: Mapped[str] = mapped_column(String(32), nullable=False, default="done")
    meta: Mapped[dict] = mapped_column(JsonType, nullable=False, default=dict)


class Blackboard(BaseModel):
    __tablename__ = "blackboards"

    workspace_id: Mapped[str] = mapped_column(String(36), ForeignKey("workspaces.id"), nullable=False, index=True)
    content: Mapped[str] = mapped_column(Text, nullable=False, default="")
    state_json: Mapped[dict] = mapped_column(JsonType, nullable=False, default=dict)
    version: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    updated_by: Mapped[str] = mapped_column(String(128), nullable=False, default="system")


class WorkspaceObjective(BaseModel):
    __tablename__ = "workspace_objectives"

    workspace_id: Mapped[str] = mapped_column(String(36), ForeignKey("workspaces.id"), nullable=False, index=True)
    title: Mapped[str] = mapped_column(String(256), nullable=False)
    description: Mapped[str] = mapped_column(Text, nullable=False, default="")
    progress: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    status: Mapped[str] = mapped_column(String(32), nullable=False, default="active")


class WorkspaceTask(BaseModel):
    __tablename__ = "workspace_tasks"

    workspace_id: Mapped[str] = mapped_column(String(36), ForeignKey("workspaces.id"), nullable=False, index=True)
    objective_id: Mapped[str | None] = mapped_column(
        String(36), ForeignKey("workspace_objectives.id"), nullable=True, index=True
    )
    assignee_agent_id: Mapped[str | None] = mapped_column(
        String(36), ForeignKey("agent_profiles.id"), nullable=True, index=True
    )
    title: Mapped[str] = mapped_column(String(256), nullable=False)
    description: Mapped[str] = mapped_column(Text, nullable=False, default="")
    status: Mapped[str] = mapped_column(String(32), nullable=False, default="todo")
    priority: Mapped[str] = mapped_column(String(32), nullable=False, default="normal")


class WorkspaceSchedule(BaseModel):
    __tablename__ = "workspace_schedules"

    workspace_id: Mapped[str] = mapped_column(String(36), ForeignKey("workspaces.id"), nullable=False, index=True)
    target_agent_id: Mapped[str | None] = mapped_column(
        String(36), ForeignKey("agent_profiles.id"), nullable=True, index=True
    )
    name: Mapped[str] = mapped_column(String(128), nullable=False)
    cron_expr: Mapped[str] = mapped_column(String(64), nullable=False)
    prompt: Mapped[str] = mapped_column(Text, nullable=False)
    enabled: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    last_run_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    next_run_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
