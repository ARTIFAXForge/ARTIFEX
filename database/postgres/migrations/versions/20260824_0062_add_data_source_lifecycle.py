"""add data source update and lifecycle persistence

Revision ID: 20260824_0062
Revises: 20260824_0061
Create Date: 2026-08-24
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision: str = "20260824_0062"
down_revision: str | None = "20260824_0061"
branch_labels: str | None = None
depends_on: str | None = None


_LIFECYCLE_COLUMNS = frozenset({"status_before_archive", "archived_at"})
_LIFECYCLE_INDEXES = frozenset(
    {
        "ix_data_source_job_archive_states_workspace_id",
        "ix_data_source_job_archive_states_source",
    }
)


def _legacy_lifecycle_schema_state() -> str:
    inspector = sa.inspect(op.get_bind())
    present: set[str] = set()
    if inspector.has_table("data_sources"):
        columns = {column["name"] for column in inspector.get_columns("data_sources")}
        present.update(
            f"column:data_sources.{column_name}"
            for column_name in _LIFECYCLE_COLUMNS & columns
        )
        checks = {
            constraint["name"]
            for constraint in inspector.get_check_constraints("data_sources")
        }
        if "ck_data_sources_status_before_archive" in checks:
            present.add("constraint:ck_data_sources_status_before_archive")
    if inspector.has_table("data_source_job_archive_states"):
        present.add("table:data_source_job_archive_states")
        indexes = {
            index["name"]
            for index in inspector.get_indexes("data_source_job_archive_states")
        }
        present.update(
            f"index:{index_name}" for index_name in _LIFECYCLE_INDEXES & indexes
        )
    expected = {
        *(f"column:data_sources.{column_name}" for column_name in _LIFECYCLE_COLUMNS),
        "constraint:ck_data_sources_status_before_archive",
        "table:data_source_job_archive_states",
        *(f"index:{index_name}" for index_name in _LIFECYCLE_INDEXES),
    }
    if present == expected:
        return "complete"
    if not present:
        return "absent"
    return "partial"


def upgrade() -> None:
    # Before the branch merge this exact DDL shipped as revision 0059. A legacy
    # database can therefore already contain it while Alembic now schedules it
    # again as 0062.
    legacy_state = _legacy_lifecycle_schema_state()
    if legacy_state == "complete":
        return
    if legacy_state == "partial":
        raise RuntimeError(
            "检测到旧版 data-source lifecycle 结构仅部分存在；"
            "拒绝自动覆盖，请先审计数据库 schema"
        )

    op.drop_constraint("ck_data_sources_status", "data_sources", type_="check")
    op.alter_column(
        "data_sources",
        "status",
        existing_type=sa.String(length=20),
        type_=sa.String(length=30),
        existing_nullable=False,
    )
    op.add_column(
        "data_sources",
        sa.Column("status_before_archive", sa.String(length=30), nullable=True),
    )
    op.add_column(
        "data_sources",
        sa.Column("archived_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.create_check_constraint(
        "ck_data_sources_status",
        "data_sources",
        "status IN ('pending_probe', 'active', 'degraded', 'paused', "
        "'authorization_required', 'unsupported', 'inactive', 'archived')",
    )
    op.create_check_constraint(
        "ck_data_sources_status_before_archive",
        "data_sources",
        "status_before_archive IS NULL OR status_before_archive IN "
        "('pending_probe', 'active', 'degraded', 'paused', "
        "'authorization_required', 'unsupported', 'inactive')",
    )

    op.create_table(
        "data_source_job_archive_states",
        sa.Column("workspace_id", sa.String(), nullable=False),
        sa.Column("source_id", sa.String(), nullable=False),
        sa.Column("job_id", sa.String(), nullable=False),
        sa.Column("job_version_id", sa.String(), nullable=False),
        sa.Column("job_status", sa.String(length=30), nullable=False),
        sa.Column("published_version", sa.Integer(), nullable=True),
        sa.Column("version_review_status", sa.String(length=30), nullable=False),
        sa.Column(
            "archived_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.now(),
            nullable=False,
        ),
        sa.CheckConstraint(
            "job_status IN ('draft', 'needs_review', 'published', "
            "'archived', 'approved', 'rejected')",
            name="ck_data_source_job_archive_states_job_status",
        ),
        sa.CheckConstraint(
            "version_review_status IN ('draft', 'needs_review', 'published', "
            "'archived', 'approved', 'rejected')",
            name="ck_data_source_job_archive_states_version_status",
        ),
        sa.ForeignKeyConstraint(
            ["workspace_id"],
            ["workspaces.workspace_id"],
            name="fk_data_source_job_archive_states_workspace_id_workspaces",
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["source_id"],
            ["data_sources.source_id"],
            name="fk_data_source_job_archive_states_source_id_data_sources",
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["job_id"],
            ["jobs.job_id"],
            name="fk_data_source_job_archive_states_job_id_jobs",
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["job_version_id"],
            ["job_versions.job_version_id"],
            name="fk_data_source_job_archive_states_job_version_id_job_versions",
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("source_id", "job_id"),
    )
    op.create_index(
        "ix_data_source_job_archive_states_workspace_id",
        "data_source_job_archive_states",
        ["workspace_id"],
    )
    op.create_index(
        "ix_data_source_job_archive_states_source",
        "data_source_job_archive_states",
        ["workspace_id", "source_id"],
    )


def downgrade() -> None:
    op.drop_index(
        "ix_data_source_job_archive_states_source",
        table_name="data_source_job_archive_states",
    )
    op.drop_index(
        "ix_data_source_job_archive_states_workspace_id",
        table_name="data_source_job_archive_states",
    )
    op.drop_table("data_source_job_archive_states")

    op.execute(
        "UPDATE data_sources SET status = COALESCE(status_before_archive, 'inactive') "
        "WHERE status = 'archived'"
    )
    op.drop_constraint(
        "ck_data_sources_status_before_archive",
        "data_sources",
        type_="check",
    )
    op.drop_constraint("ck_data_sources_status", "data_sources", type_="check")
    op.drop_column("data_sources", "archived_at")
    op.drop_column("data_sources", "status_before_archive")
    op.alter_column(
        "data_sources",
        "status",
        existing_type=sa.String(length=30),
        type_=sa.String(length=20),
        existing_nullable=False,
    )
    op.create_check_constraint(
        "ck_data_sources_status",
        "data_sources",
        "status IN ('pending_probe', 'active', 'degraded', 'paused', "
        "'authorization_required', 'unsupported', 'inactive')",
    )
