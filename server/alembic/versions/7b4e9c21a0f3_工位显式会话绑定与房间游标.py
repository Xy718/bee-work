"""工位显式会话绑定与房间游标

Revision ID: 7b4e9c21a0f3
Revises: 12869146f0b4
Create Date: 2026-12-07 15:26:00.000000

"""
from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "7b4e9c21a0f3"
down_revision: str | Sequence[str] | None = "12869146f0b4"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("agent_profiles", sa.Column("external_session_id", sa.String(length=256), nullable=True))
    op.add_column(
        "agent_profiles",
        sa.Column("session_title", sa.String(length=256), server_default="", nullable=False),
    )
    op.add_column("agent_profiles", sa.Column("last_seen_message_id", sa.String(length=36), nullable=True))
    op.create_index(
        op.f("ix_agent_profiles_external_session_id"),
        "agent_profiles",
        ["external_session_id"],
        unique=False,
    )

    # 回填已有工位最近一次活跃的 external_session_id
    op.execute(
        sa.text(
            """
            UPDATE agent_profiles
            SET external_session_id = (
                SELECT s.external_session_id
                FROM agent_sessions s
                WHERE s.agent_profile_id = agent_profiles.id
                  AND s.deleted_at IS NULL
                  AND s.external_session_id IS NOT NULL
                ORDER BY s.created_at DESC
                LIMIT 1
            )
            WHERE external_session_id IS NULL
            """
        )
    )


def downgrade() -> None:
    op.drop_index(op.f("ix_agent_profiles_external_session_id"), table_name="agent_profiles")
    op.drop_column("agent_profiles", "last_seen_message_id")
    op.drop_column("agent_profiles", "session_title")
    op.drop_column("agent_profiles", "external_session_id")
