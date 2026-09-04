"""为验收评测记录并发配置，并限制每个 Workspace 同时仅一项运行。

Revision ID: 20260904_0099
Revises: 20260904_0098
Create Date: 2026-09-04
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op


revision: str = "20260904_0099"
down_revision: str | Sequence[str] | None = "20260904_0098"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "evaluation_acceptance_runs",
        sa.Column(
            "concurrency",
            sa.Integer(),
            server_default=sa.text("4"),
            nullable=False,
        ),
    )
    op.create_check_constraint(
        "ck_evaluation_acceptance_runs_concurrency",
        "evaluation_acceptance_runs",
        "concurrency BETWEEN 1 AND 40",
    )
    op.create_index(
        "uq_evaluation_acceptance_runs_workspace_active",
        "evaluation_acceptance_runs",
        ["workspace_id"],
        unique=True,
        postgresql_where=sa.text("status IN ('pending', 'running')"),
    )


def downgrade() -> None:
    op.drop_index(
        "uq_evaluation_acceptance_runs_workspace_active",
        table_name="evaluation_acceptance_runs",
    )
    op.drop_constraint(
        "ck_evaluation_acceptance_runs_concurrency",
        "evaluation_acceptance_runs",
        type_="check",
    )
    op.drop_column("evaluation_acceptance_runs", "concurrency")
