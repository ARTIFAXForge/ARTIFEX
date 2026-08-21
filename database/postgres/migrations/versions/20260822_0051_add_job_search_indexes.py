"""add indexed published Job search paths after the quality branch

Revision ID: 20260822_0051
Revises: 20260821_0049
Create Date: 2026-08-22
"""

from collections.abc import Sequence

from alembic import op


revision: str = "20260822_0051"
down_revision: str | Sequence[str] | None = "20260821_0049"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    # pg_trgm is a trusted PostgreSQL extension. It makes literal substring
    # ILIKE predicates indexable without accepting caller-controlled SQL.
    op.execute("CREATE EXTENSION IF NOT EXISTS pg_trgm WITH SCHEMA public")
    op.create_index(
        "ix_jobs_normalized_name_trgm",
        "jobs",
        ["normalized_name"],
        postgresql_using="gin",
        postgresql_ops={"normalized_name": "public.gin_trgm_ops"},
    )
    op.create_index(
        "ix_job_versions_job_name_trgm",
        "job_versions",
        ["job_name"],
        postgresql_using="gin",
        postgresql_ops={"job_name": "public.gin_trgm_ops"},
    )
    op.create_index(
        "ix_jobs_workspace_published_search",
        "jobs",
        [
            "workspace_id",
            "status",
            "field",
            "level",
            "updated_at",
            "job_id",
        ],
    )
    op.create_index(
        "ix_job_version_skills_skill_workspace_lookup",
        "job_version_skills",
        [
            "skill_id",
            "workspace_id",
            "requirement_type",
            "job_version_id",
        ],
    )
    op.create_index(
        "ix_graph_projection_states_workspace_freshness",
        "graph_projection_states",
        [
            "workspace_id",
            "resource_type",
            "status",
            "desired_revision_no",
            "synced_revision_no",
            "resource_id",
        ],
    )


def downgrade() -> None:
    op.drop_index(
        "ix_graph_projection_states_workspace_freshness",
        table_name="graph_projection_states",
    )
    op.drop_index(
        "ix_job_version_skills_skill_workspace_lookup",
        table_name="job_version_skills",
    )
    op.drop_index(
        "ix_jobs_workspace_published_search",
        table_name="jobs",
    )
    op.drop_index(
        "ix_job_versions_job_name_trgm",
        table_name="job_versions",
    )
    op.drop_index(
        "ix_jobs_normalized_name_trgm",
        table_name="jobs",
    )
    # Do not drop pg_trgm: another schema or application may use the shared
    # extension even after these ARTIFEX indexes are removed.
