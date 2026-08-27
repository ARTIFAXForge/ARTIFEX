"""Accelerate workspace crawl-run candidate listings.

Revision ID: 20260826_0075
Revises: 20260826_0074
Create Date: 2026-08-26
"""

from __future__ import annotations

from collections.abc import Sequence

from alembic import op


revision: str = "20260826_0075"
down_revision: str | Sequence[str] | None = "20260826_0074"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


_INDEX_NAME = "ix_job_candidates_workspace_run_first"


def upgrade() -> None:
    # This table can be large and receives crawler writes continuously. Build
    # the index without blocking INSERT/UPDATE/DELETE traffic.
    with op.get_context().autocommit_block():
        op.create_index(
            _INDEX_NAME,
            "job_candidates",
            (
                "workspace_id",
                "crawl_run_id",
                "first_discovered_at",
                "candidate_id",
            ),
            postgresql_concurrently=True,
        )


def downgrade() -> None:
    with op.get_context().autocommit_block():
        op.drop_index(
            _INDEX_NAME,
            table_name="job_candidates",
            postgresql_concurrently=True,
        )
