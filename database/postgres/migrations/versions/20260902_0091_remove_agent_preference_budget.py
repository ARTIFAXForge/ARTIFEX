"""Remove user-configurable Agent run budgets.

Revision ID: 20260902_0091
Revises: 20260901_0090
Create Date: 2026-09-02
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql


revision: str = "20260902_0091"
down_revision: str | Sequence[str] | None = "20260901_0090"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.drop_column("agent_workbench_preferences", "default_budget")


def downgrade() -> None:
    op.add_column(
        "agent_workbench_preferences",
        sa.Column(
            "default_budget",
            postgresql.JSONB(astext_type=sa.Text()),
            server_default=sa.text("'{}'::jsonb"),
            nullable=False,
        ),
    )
