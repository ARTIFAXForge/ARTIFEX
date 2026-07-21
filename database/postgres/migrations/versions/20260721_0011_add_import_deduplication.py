"""add import content deduplication and extraction fingerprints

Revision ID: 20260721_0011
Revises: 20260721_0010
Create Date: 2026-07-21
"""

from collections.abc import Sequence

from alembic import op
import sqlalchemy as sa


revision: str = "20260721_0011"
down_revision: str | Sequence[str] | None = "20260721_0010"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "cleaned_job_postings",
        sa.Column("canonical_raw_posting_id", sa.String(), nullable=True),
    )
    op.create_foreign_key(
        "fk_cleaned_job_postings_canonical_raw_posting",
        "cleaned_job_postings",
        "raw_job_postings",
        ["canonical_raw_posting_id"],
        ["raw_posting_id"],
        ondelete="RESTRICT",
    )
    op.add_column(
        "cleaned_job_postings",
        sa.Column(
            "dedup_status",
            sa.String(length=30),
            nullable=False,
            server_default="canonical",
        ),
    )
    op.create_index(
        "ix_cleaned_job_postings_hash_canonical",
        "cleaned_job_postings",
        ["content_hash", "canonical_raw_posting_id"],
    )

    op.add_column(
        "extraction_runs",
        sa.Column("job_version_id", sa.String(), nullable=True),
    )
    op.create_foreign_key(
        "fk_extraction_runs_job_version",
        "extraction_runs",
        "job_versions",
        ["job_version_id"],
        ["job_version_id"],
        ondelete="SET NULL",
    )
    op.add_column(
        "extraction_runs",
        sa.Column(
            "extraction_fingerprint",
            sa.String(length=64),
            nullable=False,
            server_default="legacy",
        ),
    )
    op.alter_column(
        "extraction_runs",
        "extraction_fingerprint",
        server_default=None,
    )
    op.create_index(
        "ix_extraction_runs_fingerprint_status",
        "extraction_runs",
        ["extraction_fingerprint", "status"],
    )


def downgrade() -> None:
    op.drop_index("ix_extraction_runs_fingerprint_status", table_name="extraction_runs")
    op.drop_column("extraction_runs", "extraction_fingerprint")
    op.drop_constraint(
        "fk_extraction_runs_job_version",
        "extraction_runs",
        type_="foreignkey",
    )
    op.drop_column("extraction_runs", "job_version_id")

    op.drop_index(
        "ix_cleaned_job_postings_hash_canonical",
        table_name="cleaned_job_postings",
    )
    op.drop_constraint(
        "fk_cleaned_job_postings_canonical_raw_posting",
        "cleaned_job_postings",
        type_="foreignkey",
    )
    op.drop_column("cleaned_job_postings", "dedup_status")
    op.drop_column("cleaned_job_postings", "canonical_raw_posting_id")
