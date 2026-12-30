"""中央黑板人机共治结构化账本

Revision ID: c39f8a12b401
Revises: 7b4e9c21a0f3
Create Date: 2026-12-30 16:15:00.000000

"""
from collections.abc import Sequence

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from alembic import op

revision: str = "c39f8a12b401"
down_revision: str | Sequence[str] | None = "7b4e9c21a0f3"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "blackboards",
        sa.Column(
            "state_json",
            sa.JSON().with_variant(postgresql.JSONB(astext_type=sa.Text()), "postgresql"),
            server_default=sa.text("'{}'"),
            nullable=False,
        ),
    )


def downgrade() -> None:
    op.drop_column("blackboards", "state_json")
