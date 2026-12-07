from __future__ import annotations

from sqlalchemy import Float, ForeignKey, Integer, String
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import BaseModel


class UsageLog(BaseModel):
    __tablename__ = "usage_logs"

    workspace_id: Mapped[str] = mapped_column(String(36), ForeignKey("workspaces.id"), nullable=False, index=True)
    agent_profile_id: Mapped[str | None] = mapped_column(
        String(36), ForeignKey("agent_profiles.id"), nullable=True, index=True
    )
    device_id: Mapped[str | None] = mapped_column(String(36), ForeignKey("bridge_devices.id"), nullable=True)
    provider_id: Mapped[str] = mapped_column(String(64), nullable=False, default="")
    driver_id: Mapped[str] = mapped_column(String(64), nullable=False, default="")
    model: Mapped[str] = mapped_column(String(128), nullable=False, default="")
    prompt_tokens: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    completion_tokens: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    cached_tokens: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    latency_ms: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    estimated_cost_usd: Mapped[float] = mapped_column(Float, nullable=False, default=0.0)
    billing_mode: Mapped[str] = mapped_column(String(32), nullable=False, default="personal_subscription")
    status: Mapped[str] = mapped_column(String(32), nullable=False, default="success")
