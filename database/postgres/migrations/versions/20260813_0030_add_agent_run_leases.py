"""add fenced Agent Run leases and recovery scheduling

Revision ID: 20260813_0030
Revises: 20260813_0029
Create Date: 2026-08-13
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "20260813_0030"
down_revision: str | Sequence[str] | None = "20260813_0029"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


_RUNNABLE_STATUSES = "'queued', 'running', 'cancelling'"


def upgrade() -> None:
    op.add_column(
        "agent_runs",
        sa.Column("next_attempt_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.add_column(
        "agent_runs",
        sa.Column(
            "recovery_count",
            sa.Integer(),
            server_default=sa.text("0"),
            nullable=False,
        ),
    )
    op.execute(
        sa.text(
            "UPDATE agent_runs SET next_attempt_at = created_at "
            f"WHERE status IN ({_RUNNABLE_STATUSES})"
        )
    )
    op.create_check_constraint(
        "ck_agent_runs_recovery_count",
        "agent_runs",
        "recovery_count >= 0",
    )
    op.create_index(
        "ix_agent_runs_recovery_due",
        "agent_runs",
        ["status", "next_attempt_at", "run_id"],
        postgresql_where=sa.text(f"status IN ({_RUNNABLE_STATUSES})"),
    )

    op.create_table(
        "agent_run_leases",
        sa.Column("run_id", sa.String(length=64), nullable=False),
        sa.Column("locked_by", sa.String(length=200), nullable=True),
        sa.Column("locked_until", sa.DateTime(timezone=True), nullable=True),
        sa.Column(
            "attempt_count",
            sa.Integer(),
            server_default=sa.text("0"),
            nullable=False,
        ),
        sa.Column("claimed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("heartbeat_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("workspace_id", sa.String(), nullable=False),
        sa.CheckConstraint(
            "attempt_count >= 0",
            name="ck_agent_run_leases_attempt_count",
        ),
        sa.CheckConstraint(
            "(locked_by IS NULL AND locked_until IS NULL "
            "AND claimed_at IS NULL AND heartbeat_at IS NULL) OR "
            "(locked_by IS NOT NULL AND locked_until IS NOT NULL "
            "AND claimed_at IS NOT NULL AND heartbeat_at IS NOT NULL)",
            name="ck_agent_run_leases_active_shape",
        ),
        sa.CheckConstraint(
            "locked_by IS NULL OR attempt_count > 0",
            name="ck_agent_run_leases_active_attempt",
        ),
        sa.CheckConstraint(
            "heartbeat_at IS NULL OR heartbeat_at >= claimed_at",
            name="ck_agent_run_leases_heartbeat_order",
        ),
        sa.CheckConstraint(
            "locked_until IS NULL OR locked_until > heartbeat_at",
            name="ck_agent_run_leases_expiry_order",
        ),
        sa.ForeignKeyConstraint(
            ["workspace_id", "run_id"],
            ["agent_runs.workspace_id", "agent_runs.run_id"],
            name="fk_agent_run_leases_workspace_run",
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["workspace_id"],
            ["workspaces.workspace_id"],
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("run_id"),
        sa.UniqueConstraint(
            "workspace_id",
            "run_id",
            name="uq_agent_run_leases_workspace_run",
        ),
    )
    op.create_index(
        "ix_agent_run_leases_workspace_id",
        "agent_run_leases",
        ["workspace_id"],
    )
    op.create_index(
        "ix_agent_run_leases_expiry",
        "agent_run_leases",
        ["locked_until", "run_id"],
        postgresql_where=sa.text("locked_by IS NOT NULL"),
    )
    op.execute(
        sa.text(
            "INSERT INTO agent_run_leases (run_id, workspace_id, attempt_count) "
            "SELECT run_id, workspace_id, 0 FROM agent_runs"
        )
    )


def downgrade() -> None:
    op.drop_table("agent_run_leases")
    op.drop_index("ix_agent_runs_recovery_due", table_name="agent_runs")
    op.drop_constraint(
        "ck_agent_runs_recovery_count",
        "agent_runs",
        type_="check",
    )
    op.drop_column("agent_runs", "recovery_count")
    op.drop_column("agent_runs", "next_attempt_at")
