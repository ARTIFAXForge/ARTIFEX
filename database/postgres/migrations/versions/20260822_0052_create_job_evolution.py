"""创建岗位能力动态更新的演化运行与变化表（契约形态）

Revision ID: 20260822_0052
Revises:
Create Date: 2026-08-22 00:52:00
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "20260822_0052"
down_revision = "20260820_0042"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "job_evolution_runs",
        sa.Column("evolution_id", sa.String(length=64), nullable=False),
        sa.Column("workspace_id", sa.String(), nullable=False),
        sa.Column("job_id", sa.String(), nullable=False),
        sa.Column("job_name", sa.String(length=300), nullable=False),
        sa.Column("source_ids", sa.JSON(), nullable=False),
        sa.Column("baseline_start", sa.Date(), nullable=False),
        sa.Column("baseline_end", sa.Date(), nullable=False),
        sa.Column("current_start", sa.Date(), nullable=False),
        sa.Column("current_end", sa.Date(), nullable=False),
        sa.Column("confidence_min", sa.Numeric(5, 4), nullable=False),
        sa.Column("status", sa.String(length=20), nullable=False),
        sa.Column("baseline_posting_count", sa.Integer(), nullable=False),
        sa.Column("current_posting_count", sa.Integer(), nullable=False),
        sa.Column("skills_evaluated", sa.Integer(), nullable=False),
        sa.Column("change_count", sa.Integer(), nullable=False),
        sa.Column("applied_job_version", sa.Integer(), nullable=True),
        sa.Column("reviewer", sa.String(length=200), nullable=True),
        sa.Column("review_note", sa.Text(), nullable=True),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), server_default=sa.func.now(),
            nullable=False,
        ),
        sa.Column("approved_at", sa.DateTime(timezone=True), nullable=True),
        sa.CheckConstraint(
            "baseline_start <= baseline_end",
            name="ck_job_evolution_runs_baseline_order",
        ),
        sa.CheckConstraint(
            "current_start <= current_end",
            name="ck_job_evolution_runs_current_order",
        ),
        sa.CheckConstraint(
            "confidence_min >= 0 AND confidence_min <= 1",
            name="ck_job_evolution_runs_confidence_min",
        ),
        sa.ForeignKeyConstraint(
            ["workspace_id"],
            ["workspaces.workspace_id"],
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(["job_id"], ["jobs.job_id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("evolution_id"),
    )
    op.create_index(
        "ix_job_evolution_runs_job_created",
        "job_evolution_runs",
        ["job_id", "created_at"],
    )
    op.create_index(
        "ix_job_evolution_runs_workspace_created",
        "job_evolution_runs",
        ["workspace_id", "created_at"],
    )

    op.create_table(
        "job_evolution_changes",
        sa.Column("change_id", sa.String(length=64), nullable=False),
        sa.Column("workspace_id", sa.String(), nullable=False),
        sa.Column("evolution_id", sa.String(length=64), nullable=False),
        sa.Column("skill_id", sa.String(), nullable=False),
        sa.Column("skill_name", sa.String(length=200), nullable=False),
        sa.Column("change_type", sa.String(length=20), nullable=False),
        sa.Column("confidence", sa.Numeric(5, 4), nullable=False),
        sa.Column("summary", sa.Text(), nullable=False),
        sa.Column("evidence_raw_posting_ids", sa.JSON(), nullable=False),
        sa.Column("early_count", sa.Integer(), nullable=False),
        sa.Column("recent_count", sa.Integer(), nullable=False),
        sa.Column("early_share", sa.Numeric(5, 4), nullable=False),
        sa.Column("recent_share", sa.Numeric(5, 4), nullable=False),
        sa.Column("z_score", sa.Numeric(8, 4), nullable=False),
        sa.Column("decision", sa.String(length=20), nullable=False),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), server_default=sa.func.now(),
            nullable=False,
        ),
        sa.CheckConstraint(
            "change_type IN "
            "('added','removed','strengthened','weakened',"
            "'renamed','merged','split')",
            name="ck_job_evolution_changes_change_type",
        ),
        sa.CheckConstraint(
            "decision IN ('pending','approved','rejected')",
            name="ck_job_evolution_changes_decision",
        ),
        sa.CheckConstraint(
            "confidence >= 0 AND confidence <= 1",
            name="ck_job_evolution_changes_confidence",
        ),
        sa.CheckConstraint(
            "early_share >= 0 AND early_share <= 1",
            name="ck_job_evolution_changes_early_share",
        ),
        sa.CheckConstraint(
            "recent_share >= 0 AND recent_share <= 1",
            name="ck_job_evolution_changes_recent_share",
        ),
        sa.CheckConstraint(
            "early_count >= 0", name="ck_job_evolution_changes_early_count"
        ),
        sa.CheckConstraint(
            "recent_count >= 0", name="ck_job_evolution_changes_recent_count"
        ),
        sa.ForeignKeyConstraint(
            ["workspace_id"],
            ["workspaces.workspace_id"],
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["evolution_id"],
            ["job_evolution_runs.evolution_id"],
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["skill_id"], ["skills.skill_id"], ondelete="RESTRICT"
        ),
        sa.PrimaryKeyConstraint("change_id"),
    )
    op.create_index(
        "ix_job_evolution_changes_run",
        "job_evolution_changes",
        ["evolution_id"],
    )
    op.create_index(
        "ix_job_evolution_changes_change_type",
        "job_evolution_changes",
        ["change_type"],
    )
    op.create_index(
        "ix_job_evolution_changes_workspace_run",
        "job_evolution_changes",
        ["workspace_id", "evolution_id"],
    )


def downgrade() -> None:
    op.drop_index(
        "ix_job_evolution_changes_workspace_run",
        table_name="job_evolution_changes",
    )
    op.drop_index(
        "ix_job_evolution_changes_change_type",
        table_name="job_evolution_changes",
    )
    op.drop_index(
        "ix_job_evolution_changes_run", table_name="job_evolution_changes"
    )
    op.drop_table("job_evolution_changes")
    op.drop_index(
        "ix_job_evolution_runs_workspace_created",
        table_name="job_evolution_runs",
    )
    op.drop_index(
        "ix_job_evolution_runs_job_created",
        table_name="job_evolution_runs",
    )
    op.drop_table("job_evolution_runs")