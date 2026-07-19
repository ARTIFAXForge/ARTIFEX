"""create extraction run and evidence tables

Revision ID: 20260718_0004
Revises: 20260717_0003
Create Date: 2026-07-18
"""

from collections.abc import Sequence

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql


revision: str = "20260718_0004"
down_revision: str | None = "20260717_0003"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_index(
        "ix_import_tasks_status_created_at",
        "import_tasks",
        ["status", "created_at"],
        unique=False,
    )
    op.create_table(
        "extraction_runs",
        sa.Column("extraction_id", sa.String(), nullable=False),
        sa.Column("raw_posting_id", sa.String(), nullable=False),
        sa.Column("cleaned_posting_id", sa.String(), nullable=False),
        sa.Column("model_name", sa.String(length=200), nullable=False),
        sa.Column("prompt_version", sa.String(length=50), nullable=False),
        sa.Column("schema_version", sa.String(length=50), nullable=False),
        sa.Column("status", sa.String(length=20), nullable=False),
        sa.Column(
            "parsed_result", postgresql.JSONB(astext_type=sa.Text()), nullable=True
        ),
        sa.Column(
            "raw_response", postgresql.JSONB(astext_type=sa.Text()), nullable=True
        ),
        sa.Column("input_tokens", sa.Integer(), nullable=True),
        sa.Column("output_tokens", sa.Integer(), nullable=True),
        sa.Column("latency_ms", sa.Integer(), nullable=True),
        sa.Column("error_message", sa.Text(), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column("finished_at", sa.DateTime(timezone=True), nullable=True),
        sa.CheckConstraint(
            "input_tokens IS NULL OR input_tokens >= 0",
            name="ck_extraction_runs_input_tokens",
        ),
        sa.CheckConstraint(
            "latency_ms IS NULL OR latency_ms >= 0",
            name="ck_extraction_runs_latency_ms",
        ),
        sa.CheckConstraint(
            "output_tokens IS NULL OR output_tokens >= 0",
            name="ck_extraction_runs_output_tokens",
        ),
        sa.CheckConstraint(
            "status IN ('running', 'succeeded', 'failed')",
            name="ck_extraction_runs_status",
        ),
        sa.ForeignKeyConstraint(
            ["cleaned_posting_id"],
            ["cleaned_job_postings.cleaned_posting_id"],
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["raw_posting_id"],
            ["raw_job_postings.raw_posting_id"],
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("extraction_id"),
    )
    op.create_index(
        "ix_extraction_runs_raw_posting_created_at",
        "extraction_runs",
        ["raw_posting_id", "created_at"],
        unique=False,
    )

    op.create_table(
        "evidences",
        sa.Column("evidence_id", sa.String(), nullable=False),
        sa.Column("extraction_id", sa.String(), nullable=False),
        sa.Column("raw_posting_id", sa.String(), nullable=False),
        sa.Column("cleaned_posting_id", sa.String(), nullable=False),
        sa.Column("segment_id", sa.String(length=100), nullable=False),
        sa.Column("start_offset", sa.Integer(), nullable=True),
        sa.Column("end_offset", sa.Integer(), nullable=True),
        sa.Column("text_span", sa.Text(), nullable=False),
        sa.Column("source_text", sa.Text(), nullable=False),
        sa.Column("source_order", sa.Integer(), nullable=False),
        sa.Column("confidence", sa.Numeric(precision=5, scale=4), nullable=False),
        sa.Column("extractor_version", sa.String(length=50), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint(
            "confidence >= 0 AND confidence <= 1",
            name="ck_evidences_confidence",
        ),
        sa.CheckConstraint(
            "(start_offset IS NULL AND end_offset IS NULL) OR "
            "(start_offset >= 0 AND end_offset > start_offset)",
            name="ck_evidences_offsets",
        ),
        sa.CheckConstraint(
            "source_order >= 0",
            name="ck_evidences_source_order",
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
            ["raw_posting_id"],
            ["raw_job_postings.raw_posting_id"],
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("evidence_id"),
        sa.UniqueConstraint(
            "extraction_id",
            "segment_id",
            name="uq_evidences_extraction_segment",
        ),
    )
    op.create_index(
        op.f("ix_evidences_extraction_id"),
        "evidences",
        ["extraction_id"],
        unique=False,
    )
    op.create_index(
        op.f("ix_evidences_raw_posting_id"),
        "evidences",
        ["raw_posting_id"],
        unique=False,
    )


def downgrade() -> None:
    op.drop_index(op.f("ix_evidences_raw_posting_id"), table_name="evidences")
    op.drop_index(op.f("ix_evidences_extraction_id"), table_name="evidences")
    op.drop_table("evidences")
    op.drop_index(
        "ix_extraction_runs_raw_posting_created_at",
        table_name="extraction_runs",
    )
    op.drop_table("extraction_runs")
    op.drop_index("ix_import_tasks_status_created_at", table_name="import_tasks")
