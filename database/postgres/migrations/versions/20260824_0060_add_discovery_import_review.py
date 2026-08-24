"""add discovery import review batches

Revision ID: 20260824_0060
Revises: 20260824_0059
Create Date: 2026-08-24
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op


revision: str = "20260824_0060"
down_revision: str | None = "20260824_0059"
branch_labels: str | None = None
depends_on: str | None = None


def upgrade() -> None:
    op.add_column(
        "import_tasks",
        sa.Column(
            "origin",
            sa.String(length=20),
            server_default=sa.text("'manual'"),
            nullable=False,
        ),
    )
    op.add_column(
        "import_tasks",
        sa.Column(
            "review_status",
            sa.String(length=20),
            server_default=sa.text("'not_required'"),
            nullable=False,
        ),
    )
    op.add_column(
        "import_tasks",
        sa.Column("discovery_run_id", sa.String(), nullable=True),
    )
    op.add_column(
        "import_tasks",
        sa.Column("reviewed_by_actor_id", sa.String(length=200), nullable=True),
    )
    op.add_column(
        "import_tasks",
        sa.Column("reviewed_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.create_foreign_key(
        "fk_import_tasks_discovery_run_id_crawl_runs",
        "import_tasks",
        "crawl_runs",
        ["discovery_run_id"],
        ["run_id"],
        ondelete="RESTRICT",
    )
    op.create_check_constraint(
        "ck_import_tasks_origin",
        "import_tasks",
        "origin IN ('manual', 'discovery')",
    )
    op.create_check_constraint(
        "ck_import_tasks_review_status",
        "import_tasks",
        "review_status IN ('not_required', 'pending', 'preparing', "
        "'approved', 'rejected')",
    )
    op.create_check_constraint(
        "ck_import_tasks_review_origin",
        "import_tasks",
        "(origin = 'manual' AND review_status = 'not_required' "
        "AND discovery_run_id IS NULL) OR "
        "(origin = 'discovery' AND review_status IN "
        "('pending', 'preparing', 'approved', 'rejected') "
        "AND discovery_run_id IS NOT NULL)",
    )
    op.create_check_constraint(
        "ck_import_tasks_reviewer_pair",
        "import_tasks",
        "(reviewed_at IS NULL) = (reviewed_by_actor_id IS NULL)",
    )
    op.create_index(
        "ix_import_tasks_discovery_run_id",
        "import_tasks",
        ["discovery_run_id"],
    )
    op.create_index(
        "ix_import_tasks_review_status_created_at",
        "import_tasks",
        ["review_status", "created_at"],
    )

    op.add_column(
        "import_task_items",
        sa.Column("candidate_id", sa.String(), nullable=True),
    )
    op.create_foreign_key(
        "fk_import_task_items_candidate_id_job_candidates",
        "import_task_items",
        "job_candidates",
        ["candidate_id"],
        ["candidate_id"],
        ondelete="SET NULL",
    )
    op.create_unique_constraint(
        "uq_import_task_items_candidate",
        "import_task_items",
        ["candidate_id"],
    )
    # The original import_task_items migration did not create a status check;
    # some long-lived databases may nevertheless have one from model-driven
    # bootstrap. Support both histories before installing the canonical check.
    op.execute(
        "ALTER TABLE import_task_items "
        "DROP CONSTRAINT IF EXISTS ck_import_task_items_status"
    )
    op.create_check_constraint(
        "ck_import_task_items_status",
        "import_task_items",
        "status IN ('pending_review', 'accepted', 'rejected', 'processing', "
        "'succeeded', 'failed')",
    )
    op.create_index(
        "ix_import_task_items_candidate_id",
        "import_task_items",
        ["candidate_id"],
    )

    op.drop_constraint("ck_job_candidates_status", "job_candidates", type_="check")
    op.create_check_constraint(
        "ck_job_candidates_status",
        "job_candidates",
        "candidate_status IN ('discovered', 'pending_review', 'approved', "
        "'queued', 'fetching', 'ingested', 'known', 'dismissed', "
        "'retryable_failed', 'permanent_failed')",
    )


def downgrade() -> None:
    op.execute(
        "UPDATE import_tasks SET status = 'cancelled', progress = 1, "
        "finished_at = COALESCE(finished_at, now()), locked_by = NULL, "
        "locked_until = NULL, message = '岗位发现待确认任务因版本回退已取消' "
        "WHERE origin = 'discovery' "
        "AND status IN ('pending', 'running')"
    )
    op.execute(
        "UPDATE import_task_items SET status = 'rejected', "
        "error_code = 'DISCOVERY_REVIEW_DOWNGRADED', "
        "error_message = '岗位发现待确认流程已回退，条目未导入' "
        "WHERE status = 'pending_review'"
    )
    op.execute(
        "UPDATE job_candidates SET candidate_status = 'permanent_failed', "
        "next_retry_at = NULL, locked_by = NULL, locked_until = NULL, "
        "last_error = 'Discovery import review workflow downgraded' "
        "WHERE candidate_status IN ('pending_review', 'approved', 'dismissed')"
    )

    op.drop_constraint("ck_job_candidates_status", "job_candidates", type_="check")
    op.create_check_constraint(
        "ck_job_candidates_status",
        "job_candidates",
        "candidate_status IN ('discovered', 'queued', 'fetching', 'ingested', "
        "'known', 'retryable_failed', 'permanent_failed')",
    )

    op.drop_index(
        "ix_import_task_items_candidate_id",
        table_name="import_task_items",
    )
    op.drop_constraint(
        "ck_import_task_items_status",
        "import_task_items",
        type_="check",
    )
    op.drop_constraint(
        "uq_import_task_items_candidate",
        "import_task_items",
        type_="unique",
    )
    op.drop_constraint(
        "fk_import_task_items_candidate_id_job_candidates",
        "import_task_items",
        type_="foreignkey",
    )
    op.drop_column("import_task_items", "candidate_id")

    op.drop_index(
        "ix_import_tasks_review_status_created_at",
        table_name="import_tasks",
    )
    op.drop_index(
        "ix_import_tasks_discovery_run_id",
        table_name="import_tasks",
    )
    op.drop_constraint(
        "ck_import_tasks_reviewer_pair",
        "import_tasks",
        type_="check",
    )
    op.drop_constraint(
        "ck_import_tasks_review_origin",
        "import_tasks",
        type_="check",
    )
    op.drop_constraint(
        "ck_import_tasks_review_status",
        "import_tasks",
        type_="check",
    )
    op.drop_constraint(
        "ck_import_tasks_origin",
        "import_tasks",
        type_="check",
    )
    op.drop_constraint(
        "fk_import_tasks_discovery_run_id_crawl_runs",
        "import_tasks",
        type_="foreignkey",
    )
    op.drop_column("import_tasks", "reviewed_at")
    op.drop_column("import_tasks", "reviewed_by_actor_id")
    op.drop_column("import_tasks", "discovery_run_id")
    op.drop_column("import_tasks", "review_status")
    op.drop_column("import_tasks", "origin")
