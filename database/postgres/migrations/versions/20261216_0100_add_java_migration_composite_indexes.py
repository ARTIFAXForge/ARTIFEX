"""为 Java 业务中台高频查询补充复合/覆盖索引，消除 Sort 与 Seq Scan。

Revision ID: 20261216_0100
Revises: 20260904_0099
Create Date: 2026-12-16
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op


revision: str = "20261216_0100"
down_revision: str | Sequence[str] | None = "20260904_0099"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_index(
        "ix_jobs_workspace_status_updated_desc",
        "jobs",
        [
            "workspace_id",
            "status",
            sa.text("updated_at DESC"),
            "job_id",
        ],
    )
    op.create_index(
        "ix_job_versions_workspace_job_version_desc",
        "job_versions",
        [
            "workspace_id",
            "job_id",
            sa.text("version DESC"),
        ],
    )
    op.execute(
        """
        CREATE INDEX ix_job_version_skills_ws_jv_req_weight
        ON job_version_skills (workspace_id, job_version_id, requirement_type, weight DESC)
        INCLUDE (skill_id, confidence)
        """
    )
    op.create_index(
        "ix_import_tasks_ws_status_created_desc",
        "import_tasks",
        [
            "workspace_id",
            "status",
            sa.text("created_at DESC"),
        ],
        postgresql_where=sa.text("deleted_at IS NULL"),
    )
    op.create_index(
        "ix_skills_ws_category_status_name",
        "skills",
        [
            "workspace_id",
            "category",
            "status",
            "normalized_name",
        ],
    )
    op.create_index(
        "ix_match_results_ws_job_created_desc",
        "match_results",
        [
            "workspace_id",
            "target_job_id",
            sa.text("created_at DESC"),
        ],
    )


def downgrade() -> None:
    op.drop_index("ix_match_results_ws_job_created_desc", table_name="match_results")
    op.drop_index("ix_skills_ws_category_status_name", table_name="skills")
    op.drop_index("ix_import_tasks_ws_status_created_desc", table_name="import_tasks")
    op.drop_index("ix_job_version_skills_ws_jv_req_weight", table_name="job_version_skills")
    op.drop_index("ix_job_versions_workspace_job_version_desc", table_name="job_versions")
    op.drop_index("ix_jobs_workspace_status_updated_desc", table_name="jobs")
