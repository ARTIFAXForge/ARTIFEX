"""add auditable WebSearch supplementation for leaf-role capability analysis

Revision ID: 20260824_0060
Revises: 20260824_0059
Create Date: 2026-08-24
"""

from __future__ import annotations

from importlib import util
from pathlib import Path

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "20260824_0060"
down_revision = "20260824_0059"
branch_labels = None
depends_on = None


_ROLE_CAPABILITY_BASE_TABLES = frozenset(
    {
        "role_capability_candidates",
        "role_capability_profile_versions",
        "role_capability_profile_items",
        "skill_profile_policies",
        "role_taxonomy_relations",
    }
)
_ROLE_CAPABILITY_BASE_COLUMNS = frozenset(
    {
        "analysis_config",
        "analysis_diagnostics",
        "analysis_events",
        "analysis_profile_hash",
        "ready",
        "applied_profile_version_id",
    }
)
_SUPPLEMENT_TABLES = frozenset(
    {
        "role_capability_supplement_runs",
        "role_capability_web_retrievals",
    }
)
_SUPPLEMENT_INDEXES = {
    "role_capability_supplement_runs": frozenset(
        {
            "ix_role_capability_supplement_runs_claim",
            "ix_role_capability_supplement_runs_job_created",
            "ix_role_capability_supplement_runs_workspace_id",
        }
    ),
    "role_capability_web_retrievals": frozenset(
        {
            "ix_role_capability_web_retrievals_run_status",
            "ix_role_capability_web_retrievals_extraction",
            "ix_role_capability_web_retrievals_workspace_id",
        }
    ),
}


def _schema_state(expected: set[str] | frozenset[str], present: set[str]) -> str:
    if present == expected:
        return "complete"
    if not present:
        return "absent"
    return "partial"


def _role_capability_base_state() -> str:
    inspector = sa.inspect(op.get_bind())
    present = {
        f"table:{table_name}"
        for table_name in _ROLE_CAPABILITY_BASE_TABLES
        if inspector.has_table(table_name)
    }
    if inspector.has_table("job_evolution_runs"):
        columns = {
            column["name"] for column in inspector.get_columns("job_evolution_runs")
        }
        present.update(
            f"column:job_evolution_runs.{column_name}"
            for column_name in _ROLE_CAPABILITY_BASE_COLUMNS & columns
        )
    expected = {
        *(f"table:{table_name}" for table_name in _ROLE_CAPABILITY_BASE_TABLES),
        *(
            f"column:job_evolution_runs.{column_name}"
            for column_name in _ROLE_CAPABILITY_BASE_COLUMNS
        ),
    }
    return _schema_state(expected, present)


def _supplement_schema_state() -> str:
    inspector = sa.inspect(op.get_bind())
    present = {
        f"table:{table_name}"
        for table_name in _SUPPLEMENT_TABLES
        if inspector.has_table(table_name)
    }
    for table_name, expected_indexes in _SUPPLEMENT_INDEXES.items():
        if not inspector.has_table(table_name):
            continue
        indexes = {index["name"] for index in inspector.get_indexes(table_name)}
        present.update(
            f"index:{index_name}" for index_name in expected_indexes & indexes
        )
    expected = {
        *(f"table:{table_name}" for table_name in _SUPPLEMENT_TABLES),
        *(
            f"index:{index_name}"
            for index_names in _SUPPLEMENT_INDEXES.values()
            for index_name in index_names
        ),
    }
    return _schema_state(expected, present)


def _run_revision_upgrade(filename: str) -> None:
    path = Path(__file__).with_name(filename)
    spec = util.spec_from_file_location(f"_artifex_reconcile_{path.stem}", path)
    if spec is None or spec.loader is None:
        raise RuntimeError(f"无法加载迁移脚本: {path}")
    module = util.module_from_spec(spec)
    spec.loader.exec_module(module)
    revision_upgrade = getattr(module, "upgrade", None)
    if not callable(revision_upgrade):
        raise RuntimeError(f"迁移脚本缺少 upgrade(): {path}")
    revision_upgrade()


def _ensure_role_capability_base_schema() -> None:
    state = _role_capability_base_state()
    if state == "complete":
        return
    if state == "partial":
        raise RuntimeError(
            "检测到 20260824_0059 role-capability 结构仅部分存在；"
            "拒绝自动覆盖，请先审计数据库 schema"
        )
    _run_revision_upgrade("20260824_0059_refactor_role_capability_evolution.py")
    if _role_capability_base_state() != "complete":
        raise RuntimeError("补建 20260824_0059 role-capability 结构后完整性校验失败")


def upgrade() -> None:
    # The source-discovery branch previously shipped different migrations under
    # revision IDs 0059/0060. After the branches were merged, a database at that
    # legacy 0059 is interpreted as if the role-capability 0059 had run. Repair
    # that exact collision before applying this revision.
    _ensure_role_capability_base_schema()
    supplement_state = _supplement_schema_state()
    if supplement_state == "complete":
        return
    if supplement_state == "partial":
        raise RuntimeError(
            "检测到 20260824_0060 role-capability supplement 结构仅部分存在；"
            "拒绝自动覆盖，请先审计数据库 schema"
        )

    op.create_table(
        "role_capability_supplement_runs",
        sa.Column("supplement_run_id", sa.String(length=64), nullable=False),
        sa.Column("workspace_id", sa.String(), nullable=False),
        sa.Column("source_evolution_id", sa.String(length=64), nullable=False),
        sa.Column("result_evolution_id", sa.String(length=64), nullable=True),
        sa.Column("job_id", sa.String(), nullable=False),
        sa.Column("job_name", sa.String(length=300), nullable=False),
        sa.Column("role_field", sa.String(length=64), nullable=False),
        sa.Column("role_level", sa.String(length=30), nullable=False),
        sa.Column("baseline_start", sa.Date(), nullable=False),
        sa.Column("baseline_end", sa.Date(), nullable=False),
        sa.Column("current_start", sa.Date(), nullable=False),
        sa.Column("current_end", sa.Date(), nullable=False),
        sa.Column("min_confidence", sa.Numeric(5, 4), nullable=False),
        sa.Column(
            "status",
            sa.String(length=30),
            server_default="pending",
            nullable=False,
        ),
        sa.Column("dedupe_key", sa.String(length=64), nullable=False),
        sa.Column(
            "trigger_reason_codes",
            postgresql.JSONB(astext_type=sa.Text()),
            server_default=sa.text("'[]'::jsonb"),
            nullable=False,
        ),
        sa.Column(
            "trigger_diagnostics",
            postgresql.JSONB(astext_type=sa.Text()),
            server_default=sa.text("'{}'::jsonb"),
            nullable=False,
        ),
        sa.Column(
            "search_log",
            postgresql.JSONB(astext_type=sa.Text()),
            server_default=sa.text("'[]'::jsonb"),
            nullable=False,
        ),
        sa.Column(
            "result_ready",
            sa.Boolean(),
            server_default=sa.text("false"),
            nullable=False,
        ),
        sa.Column("error_code", sa.String(length=100), nullable=True),
        sa.Column("error_message", sa.Text(), nullable=True),
        sa.Column("next_check_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("locked_by", sa.String(length=200), nullable=True),
        sa.Column("locked_until", sa.DateTime(timezone=True), nullable=True),
        sa.Column(
            "attempt_count", sa.Integer(), server_default=sa.text("0"), nullable=False
        ),
        sa.Column(
            "failure_count", sa.Integer(), server_default=sa.text("0"), nullable=False
        ),
        sa.Column("started_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("finished_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint(
            "status IN ('pending', 'running', 'waiting_imports', 'succeeded', "
            "'failed', 'cancelled')",
            name="ck_role_capability_supplement_runs_status",
        ),
        sa.CheckConstraint(
            "baseline_start <= baseline_end AND current_start <= current_end "
            "AND baseline_end < current_start",
            name="ck_role_capability_supplement_runs_windows",
        ),
        sa.CheckConstraint(
            "min_confidence >= 0 AND min_confidence <= 1",
            name="ck_role_capability_supplement_runs_confidence",
        ),
        sa.CheckConstraint(
            "attempt_count >= 0",
            name="ck_role_capability_supplement_runs_attempt_count",
        ),
        sa.CheckConstraint(
            "failure_count >= 0",
            name="ck_role_capability_supplement_runs_failure_count",
        ),
        sa.CheckConstraint(
            "(locked_by IS NULL) = (locked_until IS NULL)",
            name="ck_role_capability_supplement_runs_lease_pair",
        ),
        sa.ForeignKeyConstraint(
            ["workspace_id"], ["workspaces.workspace_id"], ondelete="RESTRICT"
        ),
        sa.ForeignKeyConstraint(
            ["source_evolution_id"],
            ["job_evolution_runs.evolution_id"],
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["result_evolution_id"],
            ["job_evolution_runs.evolution_id"],
            ondelete="SET NULL",
        ),
        sa.ForeignKeyConstraint(["job_id"], ["jobs.job_id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("supplement_run_id"),
        sa.UniqueConstraint(
            "workspace_id",
            "dedupe_key",
            name="uq_role_capability_supplement_runs_dedupe",
        ),
    )
    op.create_index(
        "ix_role_capability_supplement_runs_claim",
        "role_capability_supplement_runs",
        ["status", "next_check_at", "locked_until", "created_at"],
    )
    op.create_index(
        "ix_role_capability_supplement_runs_job_created",
        "role_capability_supplement_runs",
        ["workspace_id", "job_id", "created_at"],
    )
    op.create_index(
        "ix_role_capability_supplement_runs_workspace_id",
        "role_capability_supplement_runs",
        ["workspace_id"],
    )

    op.create_table(
        "role_capability_web_retrievals",
        sa.Column("retrieval_id", sa.String(length=64), nullable=False),
        sa.Column("workspace_id", sa.String(), nullable=False),
        sa.Column("supplement_run_id", sa.String(length=64), nullable=False),
        sa.Column("target_window", sa.String(length=20), nullable=False),
        sa.Column("observed_window", sa.String(length=20), nullable=True),
        sa.Column("query", sa.String(length=300), nullable=False),
        sa.Column("provider", sa.String(length=100), nullable=False),
        sa.Column("search_rank", sa.Integer(), nullable=False),
        sa.Column("result_title", sa.String(length=300), nullable=False),
        sa.Column("result_snippet", sa.String(length=500), nullable=False),
        sa.Column("result_source", sa.String(length=100), nullable=False),
        sa.Column("requested_url", sa.Text(), nullable=False),
        sa.Column("final_url", sa.Text(), nullable=True),
        sa.Column("source_domain", sa.String(length=253), nullable=False),
        sa.Column(
            "status",
            sa.String(length=30),
            server_default="discovered",
            nullable=False,
        ),
        sa.Column("http_status_code", sa.Integer(), nullable=True),
        sa.Column("content_type", sa.String(length=200), nullable=True),
        sa.Column("content_digest", sa.String(length=80), nullable=True),
        sa.Column("content_bytes", sa.Integer(), nullable=True),
        sa.Column("observed_title", sa.String(length=300), nullable=True),
        sa.Column("observed_company", sa.String(length=300), nullable=True),
        sa.Column("observed_location", sa.String(length=300), nullable=True),
        sa.Column("observed_published_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("source_id", sa.String(), nullable=True),
        sa.Column("import_task_id", sa.String(), nullable=True),
        sa.Column(
            "import_retry_count",
            sa.Integer(),
            server_default=sa.text("0"),
            nullable=False,
        ),
        sa.Column(
            "import_attempts",
            postgresql.JSONB(astext_type=sa.Text()),
            server_default=sa.text("'[]'::jsonb"),
            nullable=False,
        ),
        sa.Column("next_import_retry_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("raw_posting_id", sa.String(), nullable=True),
        sa.Column("extraction_id", sa.String(), nullable=True),
        sa.Column("matched_job_id", sa.String(), nullable=True),
        sa.Column("job_version_id", sa.String(), nullable=True),
        sa.Column("fetch_mode", sa.String(length=20), nullable=True),
        sa.Column(
            "crawl4ai_used",
            sa.Boolean(),
            server_default=sa.text("false"),
            nullable=False,
        ),
        sa.Column(
            "duplicate_content",
            sa.Boolean(),
            server_default=sa.text("false"),
            nullable=False,
        ),
        sa.Column("role_match_confidence", sa.Numeric(7, 6), nullable=True),
        sa.Column(
            "decision_reason_codes",
            postgresql.JSONB(astext_type=sa.Text()),
            server_default=sa.text("'[]'::jsonb"),
            nullable=False,
        ),
        sa.Column("error_code", sa.String(length=100), nullable=True),
        sa.Column("error_message", sa.Text(), nullable=True),
        sa.Column("searched_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("fetched_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint(
            "target_window IN ('baseline', 'current')",
            name="ck_role_capability_web_retrievals_window",
        ),
        sa.CheckConstraint(
            "observed_window IS NULL OR observed_window IN ('baseline', 'current')",
            name="ck_role_capability_web_retrievals_observed_window",
        ),
        sa.CheckConstraint(
            "status IN ('discovered', 'fetch_failed', 'rejected', "
            "'import_queued', 'import_failed', 'import_succeeded', 'included')",
            name="ck_role_capability_web_retrievals_status",
        ),
        sa.CheckConstraint(
            "search_rank > 0", name="ck_role_capability_web_retrievals_rank"
        ),
        sa.CheckConstraint(
            "content_bytes IS NULL OR content_bytes >= 0",
            name="ck_role_capability_web_retrievals_content_bytes",
        ),
        sa.CheckConstraint(
            "import_retry_count >= 0",
            name="ck_role_capability_web_retrievals_import_retry_count",
        ),
        sa.CheckConstraint(
            "role_match_confidence IS NULL OR "
            "(role_match_confidence >= 0 AND role_match_confidence <= 1)",
            name="ck_role_capability_web_retrievals_role_confidence",
        ),
        sa.ForeignKeyConstraint(
            ["workspace_id"], ["workspaces.workspace_id"], ondelete="RESTRICT"
        ),
        sa.ForeignKeyConstraint(
            ["supplement_run_id"],
            ["role_capability_supplement_runs.supplement_run_id"],
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["source_id"], ["data_sources.source_id"], ondelete="SET NULL"
        ),
        sa.ForeignKeyConstraint(
            ["import_task_id"], ["import_tasks.task_id"], ondelete="SET NULL"
        ),
        sa.ForeignKeyConstraint(
            ["raw_posting_id"],
            ["raw_job_postings.raw_posting_id"],
            ondelete="SET NULL",
        ),
        sa.ForeignKeyConstraint(
            ["extraction_id"],
            ["extraction_runs.extraction_id"],
            ondelete="SET NULL",
        ),
        sa.ForeignKeyConstraint(
            ["matched_job_id"], ["jobs.job_id"], ondelete="SET NULL"
        ),
        sa.ForeignKeyConstraint(
            ["job_version_id"],
            ["job_versions.job_version_id"],
            ondelete="SET NULL",
        ),
        sa.PrimaryKeyConstraint("retrieval_id"),
        sa.UniqueConstraint(
            "workspace_id",
            "supplement_run_id",
            "target_window",
            "query",
            "requested_url",
            name="uq_role_capability_web_retrievals_run_query_url",
        ),
    )
    op.create_index(
        "ix_role_capability_web_retrievals_run_status",
        "role_capability_web_retrievals",
        ["workspace_id", "supplement_run_id", "status"],
    )
    op.create_index(
        "ix_role_capability_web_retrievals_extraction",
        "role_capability_web_retrievals",
        ["workspace_id", "extraction_id"],
    )
    op.create_index(
        "ix_role_capability_web_retrievals_workspace_id",
        "role_capability_web_retrievals",
        ["workspace_id"],
    )


def downgrade() -> None:
    op.drop_index(
        "ix_role_capability_web_retrievals_workspace_id",
        table_name="role_capability_web_retrievals",
    )
    op.drop_index(
        "ix_role_capability_web_retrievals_extraction",
        table_name="role_capability_web_retrievals",
    )
    op.drop_index(
        "ix_role_capability_web_retrievals_run_status",
        table_name="role_capability_web_retrievals",
    )
    op.drop_table("role_capability_web_retrievals")
    op.drop_index(
        "ix_role_capability_supplement_runs_workspace_id",
        table_name="role_capability_supplement_runs",
    )
    op.drop_index(
        "ix_role_capability_supplement_runs_job_created",
        table_name="role_capability_supplement_runs",
    )
    op.drop_index(
        "ix_role_capability_supplement_runs_claim",
        table_name="role_capability_supplement_runs",
    )
    op.drop_table("role_capability_supplement_runs")
