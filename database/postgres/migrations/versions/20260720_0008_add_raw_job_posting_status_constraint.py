"""add raw job posting status constraint

Revision ID: 20260720_0008
Revises: 20260719_0007
Create Date: 2026-07-20
"""
from collections.abc import Sequence

from alembic import op


revision: str = "20260720_0008"
down_revision: str | None = "20260719_0007"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_check_constraint(
        "ck_raw_job_postings_processing_status",
        "raw_job_postings",
        "processing_status IN "
        "('pending', 'running', 'succeeded', 'failed', 'cancelled')",
    )


def downgrade() -> None:
    op.drop_constraint(
        "ck_raw_job_postings_processing_status",
        "raw_job_postings",
        type_="check",
    )
