"""add job responsibilities, scenarios, version sources, skill aliases, and audit logs

Revision ID: 20260720_0008
Revises: 20260719_0007
Create Date: 2026-07-20
"""

from collections.abc import Sequence

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql


revision: str = "20260720_0008"
down_revision: str | None = "20260719_0007"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "audit_logs",
        sa.Column("audit_id", sa.String(), nullable=False),
        sa.Column("actor_type", sa.String(length=30), nullable=False),
        sa.Column("actor_id", sa.String(), nullable=False),
        sa.Column("action", sa.String(length=100), nullable=False),
        sa.Column("resource_type", sa.String(length=50), nullable=False),
        sa.Column("resource_id", sa.String(), nullable=False),
        sa.Column(
            "before_data",
            postgresql.JSONB(astext_type=sa.Text()),
            nullable=True,
        ),
        sa.Column(
            "after_data",
            postgresql.JSONB(astext_type=sa.Text()),
            nullable=True,
        ),
        sa.Column("request_id", sa.String(), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.PrimaryKeyConstraint("audit_id"),
    )
    op.create_index(
        "ix_audit_logs_resource",
        "audit_logs",
        ["resource_type", "resource_id", "created_at"],
    )
    op.create_index(
        "ix_audit_logs_actor",
        "audit_logs",
        ["actor_type", "actor_id", "created_at"],
    )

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

    op.create_table(
        "skill_aliases",
        sa.Column("alias_id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("skill_id", sa.String(), nullable=False),
        sa.Column("alias", sa.String(length=200), nullable=False),
        sa.Column("normalized_alias", sa.String(length=200), nullable=False),
        sa.Column("source", sa.String(length=50), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.ForeignKeyConstraint(
            ["skill_id"],
            ["skills.skill_id"],
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("alias_id"),
        sa.UniqueConstraint("normalized_alias", name="uq_skill_aliases_normalized"),
    )
    op.create_index(
        "ix_skill_aliases_skill_id",
        "skill_aliases",
        ["skill_id"],
    )

    op.add_column(
        "jobs",
        sa.Column(
            "published_version",
            sa.Integer(),
            nullable=True,
        ),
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

    op.drop_index("ix_skill_aliases_skill_id", table_name="skill_aliases")
    op.drop_table("skill_aliases")

    op.drop_index("ix_job_scenarios_job_version", table_name="job_scenarios")
    op.drop_table("job_scenarios")

    op.drop_index("ix_job_responsibilities_job_version", table_name="job_responsibilities")
    op.drop_table("job_responsibilities")

    op.drop_table("job_version_sources")

    op.drop_index("ix_audit_logs_actor", table_name="audit_logs")
    op.drop_index("ix_audit_logs_resource", table_name="audit_logs")
    op.drop_table("audit_logs")
