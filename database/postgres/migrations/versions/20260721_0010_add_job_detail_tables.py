"""add job detail tables and published version

Revision ID: 20260721_0010
Revises: 20260720_0009
Create Date: 2026-07-21
"""

from collections.abc import Sequence

from alembic import op
import sqlalchemy as sa


revision: str = "20260721_0010"
down_revision: str | Sequence[str] | None = "20260720_0009"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "job_version_sources",
        sa.Column("job_version_id", sa.String(), nullable=False),
        sa.Column("raw_posting_id", sa.String(), nullable=False),
        sa.Column(
            "contribution_weight",
            sa.Numeric(precision=5, scale=4),
            nullable=True,
        ),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.ForeignKeyConstraint(
            ["job_version_id"],
            ["job_versions.job_version_id"],
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["raw_posting_id"],
            ["raw_job_postings.raw_posting_id"],
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("job_version_id", "raw_posting_id"),
    )

    op.create_table(
        "job_responsibilities",
        sa.Column("responsibility_id", sa.String(), nullable=False),
        sa.Column("job_version_id", sa.String(), nullable=False),
        sa.Column("content", sa.Text(), nullable=False),
        sa.Column("sort_order", sa.Integer(), nullable=False, server_default="0"),
        sa.Column(
            "confidence",
            sa.Numeric(precision=5, scale=4),
            nullable=False,
            server_default="0",
        ),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.ForeignKeyConstraint(
            ["job_version_id"],
            ["job_versions.job_version_id"],
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("responsibility_id"),
    )
    op.create_index(
        "ix_job_responsibilities_job_version",
        "job_responsibilities",
        ["job_version_id", "sort_order"],
    )

    op.create_table(
        "job_scenarios",
        sa.Column("scenario_id", sa.String(), nullable=False),
        sa.Column("job_version_id", sa.String(), nullable=False),
        sa.Column("content", sa.Text(), nullable=False),
        sa.Column("sort_order", sa.Integer(), nullable=False, server_default="0"),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.ForeignKeyConstraint(
            ["job_version_id"],
            ["job_versions.job_version_id"],
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("scenario_id"),
    )
    op.create_index(
        "ix_job_scenarios_job_version",
        "job_scenarios",
        ["job_version_id", "sort_order"],
    )

    op.add_column(
        "jobs",
        sa.Column("published_version", sa.Integer(), nullable=True),
    )
    op.create_index(
        "idx_jobs_field_level_status",
        "jobs",
        ["field", "level", "status"],
    )
    op.create_index(
        "idx_job_versions_job_review_status",
        "job_versions",
        ["job_id", "review_status"],
    )
    op.create_index(
        "idx_skills_category_status",
        "skills",
        ["category", "status"],
    )


def downgrade() -> None:
    op.drop_index("idx_skills_category_status", table_name="skills")
    op.drop_index("idx_job_versions_job_review_status", table_name="job_versions")
    op.drop_index("idx_jobs_field_level_status", table_name="jobs")
    op.drop_column("jobs", "published_version")

    op.drop_index("ix_job_scenarios_job_version", table_name="job_scenarios")
    op.drop_table("job_scenarios")

    op.drop_index("ix_job_responsibilities_job_version", table_name="job_responsibilities")
    op.drop_table("job_responsibilities")

    op.drop_table("job_version_sources")
