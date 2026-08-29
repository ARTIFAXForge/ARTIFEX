"""Index the source-dimension Dashboard reads.

Three indexes, one per query shape that Phase 4 adds or fixes:

``ix_raw_job_postings_workspace_event_time``
    ``/dashboard/role-growth`` filters on ``COALESCE(published_at, collected_at)``.
    A COALESCE over two columns is not sargable against a plain b-tree, so that
    filter has always fallen back to a scan. This is an *expression* index on
    exactly the expression the repository builds
    (``DashboardRepository._role_growth_event_time``); changing one without the
    other silently restores the scan.

``ix_raw_job_postings_workspace_collected``
    ``/dashboard/posting-trend?time_basis=collected`` and the published_at
    coverage query both range-filter ``collected_at``. Nothing indexed it before;
    the published half was already covered by
    ``ix_raw_job_postings_workspace_published_source``.

``ix_job_candidates_workspace_first_discovered``
    The dynamics record buckets range-filter ``first_discovered_at`` per
    workspace. The existing ``ix_job_candidates_workspace_run_first`` leads with
    ``crawl_run_id`` after the workspace, so a plain time range cannot use it.

All three build concurrently: these are large, hot tables and a blocking index
build would stall the collection workers.

Revision ID: 20260830_0080
Revises: 20260829_0079
"""

from __future__ import annotations

from collections.abc import Sequence

from alembic import op
import sqlalchemy as sa


revision: str = "20260830_0080"
down_revision: str | Sequence[str] | None = "20260829_0079"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


_EVENT_TIME_INDEX = "ix_raw_job_postings_workspace_event_time"
_COLLECTED_INDEX = "ix_raw_job_postings_workspace_collected"
_CANDIDATE_INDEX = "ix_job_candidates_workspace_first_discovered"


def upgrade() -> None:
    with op.get_context().autocommit_block():
        # Expression index: written as raw SQL because the expression has to
        # match the repository's COALESCE character for character.
        op.execute(
            sa.text(
                f"CREATE INDEX CONCURRENTLY IF NOT EXISTS {_EVENT_TIME_INDEX} "
                "ON raw_job_postings "
                "(workspace_id, (COALESCE(published_at, collected_at)), source_id)"
            )
        )
        op.create_index(
            _COLLECTED_INDEX,
            "raw_job_postings",
            ("workspace_id", "collected_at", "source_id"),
            postgresql_concurrently=True,
            if_not_exists=True,
        )
        op.create_index(
            _CANDIDATE_INDEX,
            "job_candidates",
            ("workspace_id", "first_discovered_at", "candidate_id"),
            postgresql_concurrently=True,
            if_not_exists=True,
        )


def downgrade() -> None:
    with op.get_context().autocommit_block():
        op.drop_index(
            _CANDIDATE_INDEX,
            table_name="job_candidates",
            postgresql_concurrently=True,
            if_exists=True,
        )
        op.drop_index(
            _COLLECTED_INDEX,
            table_name="raw_job_postings",
            postgresql_concurrently=True,
            if_exists=True,
        )
        op.execute(
            sa.text(f"DROP INDEX CONCURRENTLY IF EXISTS {_EVENT_TIME_INDEX}")
        )
