"""group pending discovery reviews by data source

Revision ID: 20260830_0081
Revises: 20260830_0080
Create Date: 2026-08-30

Pending discovery candidates used to create one import task per crawl run.  The
review surface is source-owned, so this migration consolidates still-pending
tasks for the same Workspace and data source, records how many crawl runs are
represented, and prevents concurrent workers from creating duplicate pending
review rows.

Discovery packaging locks ``crawl_runs`` before ``data_sources`` and then
``import_tasks``.  Take the same parent-table lock order before the task-table
DDL so an active worker finishes before the migration holds the task lock,
instead of deadlocking while PostgreSQL checks the source foreign key.
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "20260830_0081"
down_revision: str | Sequence[str] | None = "20260830_0080"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


_TASK_TABLE = "import_tasks"
_ORIGIN_CHECK = "ck_import_tasks_review_origin"
_RUN_COUNT_CHECK = "ck_import_tasks_discovery_run_count"
_PENDING_SOURCE_INDEX = "uq_import_tasks_pending_discovery_source"
_UNASSIGNED_CANDIDATE_INDEX = "ix_job_candidates_unassigned_review_source"
_CURRENT_ORIGIN_CHECK = (
    "(origin = 'manual' AND review_status = 'not_required' "
    "AND discovery_run_id IS NULL AND discovery_run_count = 0) OR "
    "(origin = 'discovery' AND review_status IN "
    "('pending', 'preparing', 'approved', 'rejected') "
    "AND discovery_run_count >= 1 AND "
    "((discovery_run_count = 1 AND discovery_run_id IS NOT NULL) OR "
    "(discovery_run_count > 1 AND discovery_run_id IS NULL)))"
)
_LEGACY_ORIGIN_CHECK = (
    "(origin = 'manual' AND review_status = 'not_required' "
    "AND discovery_run_id IS NULL) OR "
    "(origin = 'discovery' AND review_status IN "
    "('pending', 'preparing', 'approved', 'rejected') "
    "AND discovery_run_id IS NOT NULL)"
)


def upgrade() -> None:
    # EXCLUSIVE still allows plain SELECTs, but blocks new SELECT ... FOR UPDATE
    # and writes while this short consolidation transaction owns import_tasks.
    op.execute(sa.text("LOCK TABLE crawl_runs IN EXCLUSIVE MODE"))
    op.execute(sa.text("LOCK TABLE data_sources IN EXCLUSIVE MODE"))

    op.add_column(
        _TASK_TABLE,
        sa.Column(
            "discovery_run_count",
            sa.Integer(),
            nullable=False,
            server_default=sa.text("0"),
        ),
    )
    op.execute(
        sa.text(
            """
            UPDATE import_tasks
            SET discovery_run_count = 1
            WHERE origin = 'discovery'
            """
        )
    )
    op.drop_constraint(_ORIGIN_CHECK, _TASK_TABLE, type_="check")

    # Move pending review items and candidate ownership to the oldest visible
    # task for each Workspace/source pair.  Candidate identity is already
    # unique per source, so the existing task/external-id uniqueness remains
    # valid after this set-based reassignment.
    op.execute(
        sa.text(
            """
            WITH ranked AS (
                SELECT
                    task_id,
                    first_value(task_id) OVER (
                        PARTITION BY workspace_id, source_id
                        ORDER BY created_at ASC, task_id ASC
                    ) AS canonical_task_id
                FROM import_tasks
                WHERE origin = 'discovery'
                  AND review_status = 'pending'
                  AND deleted_at IS NULL
            )
            UPDATE import_task_items AS item
            SET task_id = ranked.canonical_task_id
            FROM ranked
            WHERE item.task_id = ranked.task_id
              AND ranked.task_id <> ranked.canonical_task_id
            """
        )
    )
    op.execute(
        sa.text(
            """
            WITH ranked AS (
                SELECT
                    task_id,
                    first_value(task_id) OVER (
                        PARTITION BY workspace_id, source_id
                        ORDER BY created_at ASC, task_id ASC
                    ) AS canonical_task_id
                FROM import_tasks
                WHERE origin = 'discovery'
                  AND review_status = 'pending'
                  AND deleted_at IS NULL
            )
            UPDATE job_candidates AS candidate
            SET import_task_id = ranked.canonical_task_id
            FROM ranked
            WHERE candidate.import_task_id = ranked.task_id
              AND ranked.task_id <> ranked.canonical_task_id
            """
        )
    )
    op.execute(
        sa.text(
            """
            WITH ranked AS (
                SELECT
                    task_id,
                    workspace_id,
                    source_id,
                    discovery_run_id,
                    created_at,
                    updated_at,
                    first_value(task_id) OVER (
                        PARTITION BY workspace_id, source_id
                        ORDER BY created_at ASC, task_id ASC
                    ) AS canonical_task_id
                FROM import_tasks
                WHERE origin = 'discovery'
                  AND review_status = 'pending'
                  AND deleted_at IS NULL
            ), grouped AS (
                SELECT
                    canonical_task_id,
                    greatest(count(DISTINCT discovery_run_id), 1)::integer
                        AS run_count,
                    min(created_at) AS first_created_at,
                    max(updated_at) AS last_updated_at
                FROM ranked
                GROUP BY canonical_task_id
            ), item_counts AS (
                SELECT task_id, count(*)::integer AS item_count
                FROM import_task_items
                GROUP BY task_id
            )
            UPDATE import_tasks AS task
            SET
                discovery_run_count = grouped.run_count,
                discovery_run_id = CASE
                    WHEN grouped.run_count = 1 THEN task.discovery_run_id
                    ELSE NULL
                END,
                status = 'pending',
                progress = 0,
                finished_at = NULL,
                locked_by = NULL,
                locked_until = NULL,
                created_at = grouped.first_created_at,
                updated_at = grouped.last_updated_at,
                message = format(
                    '该数据源共汇总 %s 条岗位发现结果（%s 次运行），等待人工确认；默认导入 0 条',
                    coalesce(item_counts.item_count, 0),
                    grouped.run_count
                )
            FROM grouped
            LEFT JOIN item_counts
              ON item_counts.task_id = grouped.canonical_task_id
            WHERE task.task_id = grouped.canonical_task_id
            """
        )
    )
    op.execute(
        sa.text(
            """
            WITH ranked AS (
                SELECT
                    task_id,
                    first_value(task_id) OVER (
                        PARTITION BY workspace_id, source_id
                        ORDER BY created_at ASC, task_id ASC
                    ) AS canonical_task_id
                FROM import_tasks
                WHERE origin = 'discovery'
                  AND review_status = 'pending'
                  AND deleted_at IS NULL
            )
            UPDATE import_tasks AS task
            SET
                status = 'cancelled',
                review_status = 'rejected',
                progress = 1,
                message = '待确认结果已合并到同数据源汇总任务',
                finished_at = now(),
                deleted_at = now(),
                locked_by = NULL,
                locked_until = NULL,
                updated_at = now()
            FROM ranked
            WHERE task.task_id = ranked.task_id
              AND ranked.task_id <> ranked.canonical_task_id
            """
        )
    )

    op.create_check_constraint(
        _ORIGIN_CHECK,
        _TASK_TABLE,
        _CURRENT_ORIGIN_CHECK,
    )
    op.create_check_constraint(
        _RUN_COUNT_CHECK,
        _TASK_TABLE,
        "discovery_run_count >= 0",
    )
    op.create_index(
        _PENDING_SOURCE_INDEX,
        _TASK_TABLE,
        ["workspace_id", "source_id"],
        unique=True,
        postgresql_where=sa.text(
            "origin = 'discovery' AND review_status = 'pending' "
            "AND deleted_at IS NULL"
        ),
    )
    op.create_index(
        _UNASSIGNED_CANDIDATE_INDEX,
        "job_candidates",
        ["workspace_id", "source_id", "crawl_run_id"],
        postgresql_where=sa.text(
            "import_task_id IS NULL AND candidate_status IN "
            "('discovered', 'retryable_failed')"
        ),
    )


def downgrade() -> None:
    op.drop_index(_UNASSIGNED_CANDIDATE_INDEX, table_name="job_candidates")
    op.drop_index(_PENDING_SOURCE_INDEX, table_name=_TASK_TABLE)
    op.drop_constraint(_RUN_COUNT_CHECK, _TASK_TABLE, type_="check")
    op.drop_constraint(_ORIGIN_CHECK, _TASK_TABLE, type_="check")

    # A grouped task cannot be split back into its former rows without
    # recreating historical identifiers.  Restore the legacy representative
    # run reference so the previous schema remains valid and all items stay
    # reviewable/traceable through their JobCandidate rows.
    op.execute(
        sa.text(
            """
            WITH representatives AS (
                SELECT
                    item.task_id,
                    min(candidate.crawl_run_id) AS run_id
                FROM import_task_items AS item
                JOIN job_candidates AS candidate
                  ON candidate.candidate_id = item.candidate_id
                GROUP BY item.task_id
            )
            UPDATE import_tasks AS task
            SET discovery_run_id = representatives.run_id
            FROM representatives
            WHERE task.origin = 'discovery'
              AND task.task_id = representatives.task_id
              AND task.discovery_run_id IS NULL
              AND task.discovery_run_count > 1
              AND representatives.run_id IS NOT NULL
            """
        )
    )
    bind = op.get_bind()
    unresolved_count = bind.scalar(
        sa.text(
            """
            SELECT count(*)
            FROM import_tasks
            WHERE origin = 'discovery'
              AND discovery_run_id IS NULL
            """
        )
    )
    if unresolved_count:
        raise RuntimeError(
            "存在无法恢复代表发现运行的聚合导入任务，拒绝降级旧约束"
        )

    op.create_check_constraint(
        _ORIGIN_CHECK,
        _TASK_TABLE,
        _LEGACY_ORIGIN_CHECK,
    )
    op.drop_column(_TASK_TABLE, "discovery_run_count")
