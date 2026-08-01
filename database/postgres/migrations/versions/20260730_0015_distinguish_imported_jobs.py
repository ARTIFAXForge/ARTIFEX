"""distinguish imported jobs with the same normalized name

Revision ID: 20260730_0015
Revises: 20260727_0014
Create Date: 2026-07-30
"""

from collections.abc import Sequence

from alembic import op
import sqlalchemy as sa


revision: str = "20260730_0015"
down_revision: str | Sequence[str] | None = "20260727_0014"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "jobs",
        sa.Column(
            "identity_type",
            sa.String(length=30),
            nullable=False,
            server_default=sa.text("'concept'"),
        ),
    )
    op.execute(
        """
        UPDATE jobs AS job
        SET identity_type = 'source_posting'
        WHERE EXISTS (
            SELECT 1
            FROM job_versions AS version
            JOIN job_version_sources AS source
              ON source.job_version_id = version.job_version_id
            WHERE version.job_id = job.job_id
        )
        """
    )
    op.create_check_constraint(
        "ck_jobs_identity_type",
        "jobs",
        "identity_type IN ('concept', 'source_posting')",
    )
    op.drop_index("ix_jobs_normalized_name", table_name="jobs")
    op.create_index(
        "ix_jobs_normalized_name",
        "jobs",
        ["normalized_name"],
    )
    op.create_index(
        "uq_jobs_concept_normalized_name",
        "jobs",
        ["normalized_name"],
        unique=True,
        postgresql_where=sa.text("identity_type = 'concept'"),
    )


def downgrade() -> None:
    duplicate_name = op.get_bind().execute(
        sa.text(
            """
            SELECT normalized_name
            FROM jobs
            GROUP BY normalized_name
            HAVING count(*) > 1
            LIMIT 1
            """
        )
    ).scalar()
    if duplicate_name is not None:
        raise RuntimeError(
            "无法降级：jobs 中已经存在同名岗位；请先合并或删除重复岗位"
        )

    op.drop_index(
        "uq_jobs_concept_normalized_name",
        table_name="jobs",
    )
    op.drop_constraint(
        "ck_jobs_identity_type",
        "jobs",
        type_="check",
    )
    op.drop_index("ix_jobs_normalized_name", table_name="jobs")
    op.create_index(
        "ix_jobs_normalized_name",
        "jobs",
        ["normalized_name"],
        unique=True,
    )
    op.drop_column("jobs", "identity_type")
