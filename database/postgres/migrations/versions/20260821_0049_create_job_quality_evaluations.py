"""create persisted JD quality evaluations

Revision ID: 20260821_0049
Revises: 20260820_0048
Create Date: 2026-08-21
"""

from collections.abc import Sequence

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql


revision: str = "20260821_0049"
down_revision: str | Sequence[str] | None = "20260820_0048"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "job_quality_evaluations",
        sa.Column("workspace_id", sa.String(), nullable=False),
        sa.Column("evaluation_id", sa.String(), nullable=False),
        sa.Column("raw_posting_id", sa.String(), nullable=False),
        sa.Column("cleaned_posting_id", sa.String(), nullable=False),
        sa.Column("extraction_id", sa.String(), nullable=False),
        sa.Column("job_version_id", sa.String(), nullable=True),
        sa.Column("rubric_version", sa.String(length=100), nullable=False),
        sa.Column("schema_version", sa.String(length=50), nullable=False),
        sa.Column("score_scope", sa.String(length=50), nullable=False),
        sa.Column("score_status", sa.String(length=30), nullable=False),
        sa.Column("data_record_score", sa.Numeric(5, 2), nullable=False),
        sa.Column("content_quality_score", sa.Numeric(5, 2), nullable=False),
        sa.Column("extraction_evidence_score", sa.Numeric(5, 2), nullable=False),
        sa.Column("jd_quality_score", sa.Numeric(5, 2), nullable=False),
        sa.Column("graph_eligibility", sa.Boolean(), nullable=False),
        sa.Column("allow_formal_graph_publish", sa.Boolean(), nullable=False),
        sa.Column("model_name", sa.String(length=200), nullable=False),
        sa.Column("prompt_version", sa.String(length=50), nullable=False),
        sa.Column("evaluator_version", sa.String(length=50), nullable=False),
        sa.Column(
            "llm_assessment",
            postgresql.JSONB(astext_type=sa.Text()),
            nullable=False,
        ),
        sa.Column(
            "evaluation_result",
            postgresql.JSONB(astext_type=sa.Text()),
            nullable=False,
        ),
        sa.Column(
            "raw_response",
            postgresql.JSONB(astext_type=sa.Text()),
            nullable=False,
        ),
        sa.Column("input_tokens", sa.Integer(), nullable=False),
        sa.Column("output_tokens", sa.Integer(), nullable=False),
        sa.Column("latency_ms", sa.Integer(), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.now(),
            nullable=False,
        ),
        sa.CheckConstraint(
            "score_status IN ('scored')",
            name="ck_job_quality_evaluations_score_status",
        ),
        sa.CheckConstraint(
            "data_record_score >= 0 AND data_record_score <= 100",
            name="ck_job_quality_evaluations_data_score",
        ),
        sa.CheckConstraint(
            "content_quality_score >= 0 AND content_quality_score <= 100",
            name="ck_job_quality_evaluations_content_score",
        ),
        sa.CheckConstraint(
            "extraction_evidence_score >= 0 "
            "AND extraction_evidence_score <= 100",
            name="ck_job_quality_evaluations_evidence_score",
        ),
        sa.CheckConstraint(
            "jd_quality_score >= 0 AND jd_quality_score <= 100",
            name="ck_job_quality_evaluations_total_score",
        ),
        sa.CheckConstraint(
            "input_tokens >= 0 AND output_tokens >= 0 AND latency_ms >= 0",
            name="ck_job_quality_evaluations_usage",
        ),
        sa.ForeignKeyConstraint(
            ["workspace_id"],
            ["workspaces.workspace_id"],
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["raw_posting_id"],
            ["raw_job_postings.raw_posting_id"],
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["cleaned_posting_id"],
            ["cleaned_job_postings.cleaned_posting_id"],
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["extraction_id"],
            ["extraction_runs.extraction_id"],
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["job_version_id"],
            ["job_versions.job_version_id"],
            ondelete="SET NULL",
        ),
        sa.PrimaryKeyConstraint("evaluation_id"),
        sa.UniqueConstraint(
            "workspace_id",
            "raw_posting_id",
            "extraction_id",
            "rubric_version",
            name="uq_job_quality_evaluations_snapshot_extraction_rubric",
        ),
    )
    op.create_index(
        "ix_job_quality_evaluations_workspace_id",
        "job_quality_evaluations",
        ["workspace_id"],
    )
    op.create_index(
        "ix_job_quality_evaluations_job_version_created",
        "job_quality_evaluations",
        ["workspace_id", "job_version_id", "created_at"],
    )
    op.create_index(
        "ix_job_quality_evaluations_extraction",
        "job_quality_evaluations",
        ["workspace_id", "extraction_id"],
    )


def downgrade() -> None:
    op.drop_index(
        "ix_job_quality_evaluations_extraction",
        table_name="job_quality_evaluations",
    )
    op.drop_index(
        "ix_job_quality_evaluations_job_version_created",
        table_name="job_quality_evaluations",
    )
    op.drop_index(
        "ix_job_quality_evaluations_workspace_id",
        table_name="job_quality_evaluations",
    )
    op.drop_table("job_quality_evaluations")
