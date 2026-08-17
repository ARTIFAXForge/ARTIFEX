"""harden import deduplication and job detail integrity

Revision ID: 20260722_0012
Revises: 20260721_0011
Create Date: 2026-07-22
"""

from collections.abc import Sequence

from alembic import op
import sqlalchemy as sa


revision: str = "20260722_0012"
down_revision: str | Sequence[str] | None = "20260721_0011"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


_CLEAN_CANONICALS_SQL = """
WITH ranked AS (
    SELECT
        raw_posting_id,
        first_value(raw_posting_id) OVER (
            PARTITION BY content_hash ORDER BY created_at, raw_posting_id
        ) AS canonical_raw_posting_id,
        row_number() OVER (
            PARTITION BY content_hash ORDER BY created_at, raw_posting_id
        ) AS row_number
    FROM cleaned_job_postings
)
UPDATE cleaned_job_postings AS cleaned
SET
    canonical_raw_posting_id = CASE
        WHEN ranked.row_number = 1 THEN NULL
        ELSE ranked.canonical_raw_posting_id
    END,
    dedup_status = CASE
        WHEN ranked.row_number = 1 THEN 'canonical'
        ELSE 'duplicate_content'
    END
FROM ranked
WHERE cleaned.raw_posting_id = ranked.raw_posting_id
"""


def upgrade() -> None:
    # Keep the data cleanup inside op.execute so online and offline Alembic
    # runs emit the same statements. Each statement is idempotent and its
    # predicate makes it a no-op when there is nothing to repair.
    op.execute(_CLEAN_CANONICALS_SQL)
    op.execute(
        """
        WITH ranked AS (
            SELECT
                extraction_id,
                row_number() OVER (
                    PARTITION BY extraction_fingerprint
                    ORDER BY finished_at NULLS LAST, created_at, extraction_id
                ) AS row_number
            FROM extraction_runs
            WHERE status = 'succeeded'
              AND extraction_fingerprint <> 'legacy'
        )
        DELETE FROM extraction_runs AS extraction
        USING ranked
        WHERE extraction.extraction_id = ranked.extraction_id
          AND ranked.row_number > 1
        """
    )
    op.execute(
        """
        UPDATE job_version_sources
        SET contribution_weight = NULL
        WHERE contribution_weight < 0 OR contribution_weight > 1
        """
    )
    op.execute(
        """
        UPDATE job_responsibilities
        SET confidence = LEAST(1, GREATEST(0, confidence))
        WHERE confidence < 0 OR confidence > 1
        """
    )

    op.create_index(
        "uq_cleaned_job_postings_canonical_content_hash",
        "cleaned_job_postings",
        ["content_hash"],
        unique=True,
        postgresql_where=sa.text("canonical_raw_posting_id IS NULL"),
    )
    op.create_index(
        "uq_extraction_runs_succeeded_fingerprint",
        "extraction_runs",
        ["extraction_fingerprint"],
        unique=True,
        postgresql_where=sa.text(
            "status = 'succeeded' AND extraction_fingerprint <> 'legacy'"
        ),
    )
    op.create_check_constraint(
        "ck_cleaned_job_postings_dedup_status",
        "cleaned_job_postings",
        "(canonical_raw_posting_id IS NULL AND dedup_status = 'canonical') OR "
        "(canonical_raw_posting_id IS NOT NULL AND dedup_status = 'duplicate_content')",
    )
    op.create_check_constraint(
        "ck_job_version_sources_contribution_weight",
        "job_version_sources",
        "contribution_weight IS NULL OR "
        "(contribution_weight >= 0 AND contribution_weight <= 1)",
    )
    op.create_check_constraint(
        "ck_job_responsibilities_confidence",
        "job_responsibilities",
        "confidence >= 0 AND confidence <= 1",
    )


def downgrade() -> None:
    op.drop_constraint(
        "ck_job_responsibilities_confidence",
        "job_responsibilities",
        type_="check",
    )
    op.drop_constraint(
        "ck_job_version_sources_contribution_weight",
        "job_version_sources",
        type_="check",
    )
    op.drop_constraint(
        "ck_cleaned_job_postings_dedup_status",
        "cleaned_job_postings",
        type_="check",
    )
    op.drop_index(
        "uq_extraction_runs_succeeded_fingerprint",
        table_name="extraction_runs",
    )
    op.drop_index(
        "uq_cleaned_job_postings_canonical_content_hash",
        table_name="cleaned_job_postings",
    )
