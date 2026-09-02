"""Add pin and reversible archive state to Agent sessions.

Revision ID: 20260902_0094
Revises: 20260902_0093
Create Date: 2026-09-02
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op


revision: str = "20260902_0094"
down_revision: str | Sequence[str] | None = "20260902_0093"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "agent_sessions",
        sa.Column("pinned_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.add_column(
        "agent_sessions",
        sa.Column("archived_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.create_index(
        "ix_agent_sessions_owner_archive_pin_updated",
        "agent_sessions",
        [
            "workspace_id",
            "owner_actor_id",
            "archived_at",
            "pinned_at",
            "updated_at",
            "session_id",
        ],
    )


def downgrade() -> None:
    op.drop_index(
        "ix_agent_sessions_owner_archive_pin_updated",
        table_name="agent_sessions",
    )
    op.drop_column("agent_sessions", "archived_at")
    op.drop_column("agent_sessions", "pinned_at")
