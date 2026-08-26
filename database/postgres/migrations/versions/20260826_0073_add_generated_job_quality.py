"""Persist generated-occupation quality without JD-only dimensions.

Revision ID: 20260826_0073
Revises: 20260825_0072
Create Date: 2026-08-26
"""

from __future__ import annotations

from collections.abc import Sequence

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql


revision: str = "20260826_0073"
down_revision: str | Sequence[str] | None = "20260825_0072"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "generated_job_quality_evaluations",
        sa.Column("evaluation_id", sa.String(), nullable=False),
        sa.Column("job_version_id", sa.String(), nullable=False),
        sa.Column("revision_id", sa.String(), nullable=False),
        sa.Column("rubric_version", sa.String(length=100), nullable=False),
        sa.Column("schema_version", sa.String(length=50), nullable=False),
        sa.Column("evaluator_version", sa.String(length=100), nullable=False),
        sa.Column(
            "score_scope",
            sa.String(length=50),
            server_default="generated_role",
            nullable=False,
        ),
        sa.Column(
            "score_status",
            sa.String(length=30),
            server_default="scored",
            nullable=False,
        ),
        sa.Column("overall_score", sa.Numeric(5, 2), nullable=False),
        sa.Column("content_detail_score", sa.Numeric(5, 2), nullable=False),
        sa.Column("skill_profile_score", sa.Numeric(5, 2), nullable=False),
        sa.Column("direction_alignment_score", sa.Numeric(5, 2), nullable=False),
        sa.Column(
            "evaluation_result",
            postgresql.JSONB(astext_type=sa.Text()),
            nullable=False,
        ),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.now(),
            nullable=False,
        ),
        sa.Column("workspace_id", sa.String(), nullable=False),
        sa.CheckConstraint(
            "score_scope = 'generated_role'",
            name="ck_generated_job_quality_scope",
        ),
        sa.CheckConstraint(
            "score_status = 'scored'",
            name="ck_generated_job_quality_status",
        ),
        sa.CheckConstraint(
            "overall_score >= 0 AND overall_score <= 100",
            name="ck_generated_job_quality_overall_score",
        ),
        sa.CheckConstraint(
            "content_detail_score >= 0 AND content_detail_score <= 100",
            name="ck_generated_job_quality_content_score",
        ),
        sa.CheckConstraint(
            "skill_profile_score >= 0 AND skill_profile_score <= 100",
            name="ck_generated_job_quality_skill_score",
        ),
        sa.CheckConstraint(
            "direction_alignment_score >= 0 AND direction_alignment_score <= 100",
            name="ck_generated_job_quality_alignment_score",
        ),
        sa.ForeignKeyConstraint(
            ["job_version_id"],
            ["job_versions.job_version_id"],
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["revision_id"],
            ["extraction_revisions.revision_id"],
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["workspace_id"],
            ["workspaces.workspace_id"],
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("evaluation_id"),
        sa.UniqueConstraint(
            "workspace_id",
            "job_version_id",
            "revision_id",
            "rubric_version",
            "evaluator_version",
            name="uq_generated_job_quality_versioned_snapshot",
        ),
    )
    op.create_index(
        "ix_generated_job_quality_evaluations_workspace_id",
        "generated_job_quality_evaluations",
        ["workspace_id"],
    )
    op.create_index(
        "ix_generated_job_quality_job_version_created",
        "generated_job_quality_evaluations",
        ["workspace_id", "job_version_id", "created_at"],
    )


def downgrade() -> None:
    op.drop_index(
        "ix_generated_job_quality_job_version_created",
        table_name="generated_job_quality_evaluations",
    )
    op.drop_index(
        "ix_generated_job_quality_evaluations_workspace_id",
        table_name="generated_job_quality_evaluations",
    )
    op.drop_table("generated_job_quality_evaluations")
