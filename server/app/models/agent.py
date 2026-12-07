from __future__ import annotations

from datetime import datetime

from sqlalchemy import Boolean, DateTime, ForeignKey, Index, Integer, String, Text, text
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import BaseModel, JsonType


class AgentProfile(BaseModel):
    __tablename__ = "agent_profiles"

    workspace_id: Mapped[str] = mapped_column(String(36), ForeignKey("workspaces.id"), nullable=False, index=True)
    device_id: Mapped[str | None] = mapped_column(String(36), ForeignKey("bridge_devices.id"), nullable=True, index=True)
    slug: Mapped[str] = mapped_column(String(64), nullable=False)
    display_name: Mapped[str] = mapped_column(String(128), nullable=False)
    role_title: Mapped[str] = mapped_column(String(128), nullable=False, default="Session")
    system_prompt: Mapped[str] = mapped_column(Text, nullable=False, default="")

    # Provider × Driver × Native Session 绑定（保持通用能力驱动，不硬编码具体产品）
    provider_id: Mapped[str] = mapped_column(String(64), nullable=False, default="generic")
    driver_id: Mapped[str | None] = mapped_column(String(64), nullable=True, default=None)
    external_session_id: Mapped[str | None] = mapped_column(String(256), nullable=True, default=None, index=True)
    session_title: Mapped[str] = mapped_column(String(256), nullable=False, default="")
    last_seen_message_id: Mapped[str | None] = mapped_column(String(36), nullable=True, default=None)
    model: Mapped[str] = mapped_column(String(128), nullable=False, default="")
    working_dir: Mapped[str] = mapped_column(String(512), nullable=False, default="")
    permission_mode: Mapped[str] = mapped_column(String(32), nullable=False, default="default")
    is_coordinator: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)

    # 办公室六边形坐标与运行态
    hex_q: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    hex_r: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    runtime_state: Mapped[str] = mapped_column(String(32), nullable=False, default="idle")
    last_error: Mapped[str] = mapped_column(Text, nullable=False, default="")
    capabilities_snapshot: Mapped[dict] = mapped_column(JsonType, nullable=False, default=dict)

    __table_args__ = (
        Index(
            "uq_agent_profiles_ws_slug_active",
            "workspace_id",
            "slug",
            unique=True,
            postgresql_where=text("deleted_at IS NULL"),
        ),
    )


class AgentSession(BaseModel):
    __tablename__ = "agent_sessions"

    agent_profile_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("agent_profiles.id"), nullable=False, index=True
    )
    external_session_id: Mapped[str | None] = mapped_column(String(256), nullable=True)
    driver_id: Mapped[str] = mapped_column(String(64), nullable=False, default="")
    status: Mapped[str] = mapped_column(String(32), nullable=False, default="active")
    last_used_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    extra: Mapped[dict] = mapped_column(JsonType, nullable=False, default=dict)
