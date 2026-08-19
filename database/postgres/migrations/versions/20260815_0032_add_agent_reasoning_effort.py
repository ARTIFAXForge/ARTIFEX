"""add requested and effective Agent reasoning effort

Revision ID: 20260815_0032
Revises: 20260814_0031
Create Date: 2026-08-15
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op


revision: str = "20260815_0032"
down_revision: str | Sequence[str] | None = "20260814_0031"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


_REASONING_EFFORT_VALUES = (
    "off",
    "minimal",
    "low",
    "medium",
    "high",
    "xhigh",
    "max",
)


def upgrade() -> None:
    op.add_column(
        "agent_runs",
        sa.Column("requested_reasoning_effort", sa.String(length=20), nullable=True),
    )
    op.add_column(
        "agent_runs",
        sa.Column("effective_reasoning_effort", sa.String(length=20), nullable=True),
    )
    values = ", ".join(repr(value) for value in _REASONING_EFFORT_VALUES)
    op.create_check_constraint(
        "ck_agent_runs_reasoning_effort",
        "agent_runs",
        "(requested_reasoning_effort IS NULL OR "
        f"requested_reasoning_effort IN ({values})) AND "
        "(effective_reasoning_effort IS NULL OR "
        f"effective_reasoning_effort IN ({values})) AND "
        "(requested_reasoning_effort IS NULL OR "
        "requested_reasoning_effort = effective_reasoning_effort)",
    )


def downgrade() -> None:
    op.drop_constraint(
        "ck_agent_runs_reasoning_effort",
        "agent_runs",
        type_="check",
    )
    op.drop_column("agent_runs", "effective_reasoning_effort")
    op.drop_column("agent_runs", "requested_reasoning_effort")
