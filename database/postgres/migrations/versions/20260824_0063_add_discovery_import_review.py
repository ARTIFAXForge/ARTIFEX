"""add discovery import review batches

Revision ID: 20260824_0063
Revises: 20260824_0062
Create Date: 2026-08-24
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision: str = "20260824_0063"
down_revision: str | None = "20260824_0062"
branch_labels: str | None = None
depends_on: str | None = None


_IMPORT_TASK_COLUMNS = frozenset(
    {
        "origin",
        "review_status",
        "discovery_run_id",
        "reviewed_by_actor_id",
        "reviewed_at",
    }
)
_IMPORT_TASK_CHECKS = frozenset(
    {
        "ck_import_tasks_origin",
        "ck_import_tasks_review_status",
        "ck_import_tasks_review_origin",
        "ck_import_tasks_reviewer_pair",
    }
)
_REVIEW_INDEXES = {
    "import_tasks": frozenset(
        {
            "ix_import_tasks_discovery_run_id",
            "ix_import_tasks_review_status_created_at",
        }
    ),
    "import_task_items": frozenset({"ix_import_task_items_candidate_id"}),
}


def _constraint_names(inspector: sa.Inspector, table_name: str) -> set[str]:
    names = {
        constraint["name"]
        for constraint in inspector.get_check_constraints(table_name)
    }
    names.update(
        constraint["name"] for constraint in inspector.get_foreign_keys(table_name)
    )
    names.update(
        constraint["name"]
        for constraint in inspector.get_unique_constraints(table_name)
    )
    return {name for name in names if name is not None}


def _canonical_status_check_present(
    inspector: sa.Inspector,
    table_name: str,
    constraint_name: str,
    required_values: frozenset[str],
) -> bool:
    for constraint in inspector.get_check_constraints(table_name):
        if constraint["name"] != constraint_name:
            continue
        sqltext = str(constraint.get("sqltext") or "")
        return all(value in sqltext for value in required_values)
    return False


def _legacy_review_schema_state() -> str:
    inspector = sa.inspect(op.get_bind())
    present: set[str] = set()
    if inspector.has_table("import_tasks"):
        columns = {
            column["name"] for column in inspector.get_columns("import_tasks")
        }
        present.update(
            f"column:import_tasks.{column_name}"
            for column_name in _IMPORT_TASK_COLUMNS & columns
        )
        constraints = _constraint_names(inspector, "import_tasks")
        present.update(
            f"constraint:{constraint_name}"
            for constraint_name in _IMPORT_TASK_CHECKS & constraints
        )
        if "fk_import_tasks_discovery_run_id_crawl_runs" in constraints:
            present.add("constraint:fk_import_tasks_discovery_run_id_crawl_runs")
    if inspector.has_table("import_task_items"):
        columns = {
            column["name"] for column in inspector.get_columns("import_task_items")
        }
        if "candidate_id" in columns:
            present.add("column:import_task_items.candidate_id")
        constraints = _constraint_names(inspector, "import_task_items")
        for constraint_name in (
            "fk_import_task_items_candidate_id_job_candidates",
            "uq_import_task_items_candidate",
        ):
            if constraint_name in constraints:
                present.add(f"constraint:{constraint_name}")
        if _canonical_status_check_present(
            inspector,
            "import_task_items",
            "ck_import_task_items_status",
            frozenset({"pending_review", "accepted", "rejected"}),
        ):
            present.add("constraint:ck_import_task_items_status")
    if inspector.has_table("job_candidates") and _canonical_status_check_present(
        inspector,
        "job_candidates",
        "ck_job_candidates_status",
        frozenset({"pending_review", "approved", "dismissed"}),
    ):
        present.add("constraint:ck_job_candidates_status")
    for table_name, expected_indexes in _REVIEW_INDEXES.items():
        if not inspector.has_table(table_name):
            continue
        indexes = {index["name"] for index in inspector.get_indexes(table_name)}
        present.update(
            f"index:{index_name}" for index_name in expected_indexes & indexes
        )
    expected = {
        *(
            f"column:import_tasks.{column_name}"
            for column_name in _IMPORT_TASK_COLUMNS
        ),
        *(f"constraint:{constraint_name}" for constraint_name in _IMPORT_TASK_CHECKS),
        "constraint:fk_import_tasks_discovery_run_id_crawl_runs",
        "column:import_task_items.candidate_id",
        "constraint:fk_import_task_items_candidate_id_job_candidates",
        "constraint:uq_import_task_items_candidate",
        "constraint:ck_import_task_items_status",
        "constraint:ck_job_candidates_status",
        *(
            f"index:{index_name}"
            for index_names in _REVIEW_INDEXES.values()
            for index_name in index_names
        ),
    }
    if present == expected:
        return "complete"
    if not present:
        return "absent"
    return "partial"


def upgrade() -> None:
    # Before the branch merge this exact DDL shipped as revision 0060. Detect
    # that complete legacy shape so the renumbered 0063 can adopt it safely.
    legacy_state = _legacy_review_schema_state()
    if legacy_state == "complete":
        return
    if legacy_state == "partial":
        raise RuntimeError(
            "检测到旧版 discovery import review 结构仅部分存在；"
            "拒绝自动覆盖，请先审计数据库 schema"
        )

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
