from __future__ import annotations

from datetime import datetime

from sqlalchemy import DateTime, Index, String, Text, text
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import BaseModel, JsonType


class BridgeDevice(BaseModel):
    __tablename__ = "bridge_devices"

    name: Mapped[str] = mapped_column(String(128), nullable=False)
    hostname: Mapped[str] = mapped_column(String(128), nullable=False, default="")
    os_type: Mapped[str] = mapped_column(String(64), nullable=False, default="")
    arch: Mapped[str] = mapped_column(String(64), nullable=False, default="")
    bridge_version: Mapped[str] = mapped_column(String(32), nullable=False, default="")
    token_hash: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    status: Mapped[str] = mapped_column(String(32), nullable=False, default="offline")
    last_seen_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    allowed_roots: Mapped[list] = mapped_column(JsonType, nullable=False, default=list)
    providers_report: Mapped[list] = mapped_column(JsonType, nullable=False, default=list)
    capabilities: Mapped[dict] = mapped_column(JsonType, nullable=False, default=dict)
    notes: Mapped[str] = mapped_column(Text, nullable=False, default="")

    __table_args__ = (
        Index(
            "uq_bridge_devices_name_active",
            "name",
            unique=True,
            postgresql_where=text("deleted_at IS NULL"),
        ),
    )
