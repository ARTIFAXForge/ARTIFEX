"""add backend-owned job numbers and optional job notes

Revision ID: 20260818_0040
Revises: 20260817_0039
Create Date: 2026-08-18
"""

from collections.abc import Sequence

from alembic import op
import sqlalchemy as sa


revision: str = "20260818_0040"
down_revision: str | Sequence[str] | None = "20260817_0039"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.execute(
        sa.text(
            "CREATE SEQUENCE job_number_seq AS bigint START WITH 1 "
            "INCREMENT BY 1 MINVALUE 1 NO MAXVALUE CACHE 1"
        )
    )
    op.add_column(
        "jobs",
        sa.Column("job_number", sa.String(length=32), nullable=True),
    )
    op.add_column("jobs", sa.Column("note", sa.Text(), nullable=True))

    # The current schema has no historical job_number column. Assign stable
    # numbers once, then advance the sequence beyond the backfill maximum.
    op.execute(
        sa.text(
            """
            WITH numbered AS (
                SELECT
                    job_id,
                    'JOB-' || lpad(
                        row_number() OVER (
                            ORDER BY created_at ASC, job_id ASC
                        )::text,
                        6,
                        '0'
                    ) AS generated_job_number
                FROM jobs
            )
            UPDATE jobs AS job
            SET job_number = numbered.generated_job_number
            FROM numbered
            WHERE numbered.job_id = job.job_id
            """
        )
    )
    op.execute(
        sa.text(
            """
            SELECT setval(
                'job_number_seq',
                COALESCE(MAX((substring(job_number FROM 5))::bigint), 1),
                COUNT(*) > 0
            )
            FROM jobs
            """
        )
    )
    op.alter_column("jobs", "job_number", nullable=False)
    op.create_unique_constraint("uq_jobs_job_number", "jobs", ["job_number"])


def downgrade() -> None:
    op.drop_constraint("uq_jobs_job_number", "jobs", type_="unique")
    op.drop_column("jobs", "note")
    op.drop_column("jobs", "job_number")
    op.execute(sa.text("DROP SEQUENCE job_number_seq"))
