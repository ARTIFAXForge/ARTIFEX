"""create job skill evidence tables

Revision ID: 20260719_0006
Revises: 20260719_0005
Create Date: 2026-07-19
"""

from collections.abc import Sequence

from alembic import op
import sqlalchemy as sa


revision: str = "20260719_0006"
down_revision: str | None = "20260719_0005"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "jobs",
        sa.Column("job_id", sa.String(), nullable=False),
        sa.Column("normalized_name", sa.String(length=300), nullable=False),
        sa.Column("field", sa.String(length=50), nullable=False),
        sa.Column("level", sa.String(length=30), nullable=False),
        sa.Column("status", sa.String(length=30), nullable=False),
        sa.Column("current_version", sa.Integer(), nullable=False),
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
        sa.CheckConstraint("current_version > 0", name="ck_jobs_current_version"),
        sa.CheckConstraint(
            "field IN ('artificial_intelligence', 'big_data', "
            "'intelligent_system', 'iot', 'cloud_computing', "
            "'software_engineering')",
            name="ck_jobs_field",
        ),
        sa.CheckConstraint(
            "level IN ('intern', 'junior', 'intermediate', 'senior', 'expert')",
            name="ck_jobs_level",
        ),
        sa.CheckConstraint(
            "status IN ('draft', 'needs_review', 'published', 'archived', "
            "'approved', 'rejected')",
            name="ck_jobs_status",
        ),
        sa.PrimaryKeyConstraint("job_id"),
    )
    op.create_index("ix_jobs_normalized_name", "jobs", ["normalized_name"])
    op.create_index(
        "ix_jobs_status_updated_at",
        "jobs",
        ["status", "updated_at"],
    )

    op.create_table(
        "skills",
        sa.Column("skill_id", sa.String(), nullable=False),
        sa.Column("name", sa.String(length=200), nullable=False),
        sa.Column("normalized_name", sa.String(length=200), nullable=False),
        sa.Column("category", sa.String(length=50), nullable=False),
        sa.Column("description", sa.Text(), nullable=True),
        sa.Column("status", sa.String(length=20), nullable=False),
        sa.Column("merged_into_skill_id", sa.String(), nullable=True),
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
            "category IN ('programming_language', 'framework', 'database', "
            "'cloud_native', 'ai_foundation', 'ai_application', "
            "'data_engineering', 'iot', 'engineering_practice', 'soft_skill')",
            name="ck_skills_category",
        ),
        sa.CheckConstraint(
            "merged_into_skill_id IS NULL OR status = 'archived'",
            name="ck_skills_merged_status",
        ),
        sa.CheckConstraint(
            "merged_into_skill_id IS NULL OR merged_into_skill_id <> skill_id",
            name="ck_skills_not_self_merged",
        ),
        sa.CheckConstraint(
            "status IN ('draft', 'needs_review', 'published', 'archived', "
            "'approved', 'rejected')",
            name="ck_skills_status",
        ),
        sa.ForeignKeyConstraint(
            ["merged_into_skill_id"],
            ["skills.skill_id"],
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("skill_id"),
        sa.UniqueConstraint("normalized_name", name="uq_skills_normalized_name"),
    )
    op.create_index(
        "ix_skills_category_status",
        "skills",
        ["category", "status"],
    )

    op.create_table(
        "job_versions",
        sa.Column("job_version_id", sa.String(), nullable=False),
        sa.Column("job_id", sa.String(), nullable=False),
        sa.Column("version", sa.Integer(), nullable=False),
        sa.Column("job_name", sa.String(length=300), nullable=False),
        sa.Column("definition", sa.Text(), nullable=False),
        sa.Column("confidence", sa.Numeric(precision=5, scale=4), nullable=False),
        sa.Column("review_status", sa.String(length=30), nullable=False),
        sa.Column("change_reason", sa.Text(), nullable=True),
        sa.Column("reviewer", sa.String(length=200), nullable=True),
        sa.Column("review_note", sa.Text(), nullable=True),
        sa.Column("published_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint(
            "confidence >= 0 AND confidence <= 1",
            name="ck_job_versions_confidence",
        ),
        sa.CheckConstraint(
            "review_status IN ('draft', 'needs_review', 'published', 'archived', "
            "'approved', 'rejected')",
            name="ck_job_versions_review_status",
        ),
        sa.CheckConstraint("version > 0", name="ck_job_versions_version"),
        sa.ForeignKeyConstraint(
            ["job_id"], ["jobs.job_id"], ondelete="CASCADE"
        ),
        sa.PrimaryKeyConstraint("job_version_id"),
        sa.UniqueConstraint("job_id", "version", name="uq_job_versions_job_version"),
    )
    op.create_index(
        "ix_job_versions_job_review_status",
        "job_versions",
        ["job_id", "review_status"],
    )

    op.create_table(
        "job_version_skills",
        sa.Column("job_version_skill_id", sa.String(), nullable=False),
        sa.Column("job_version_id", sa.String(), nullable=False),
        sa.Column("skill_id", sa.String(), nullable=False),
        sa.Column("requirement_type", sa.String(length=20), nullable=False),
        sa.Column("weight", sa.Numeric(precision=5, scale=4), nullable=False),
        sa.Column("confidence", sa.Numeric(precision=5, scale=4), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint(
            "confidence >= 0 AND confidence <= 1",
            name="ck_job_version_skills_confidence",
        ),
        sa.CheckConstraint(
            "requirement_type IN ('required', 'preferred')",
            name="ck_job_version_skills_requirement_type",
        ),
        sa.CheckConstraint(
            "weight >= 0 AND weight <= 1",
            name="ck_job_version_skills_weight",
        ),
        sa.ForeignKeyConstraint(
            ["job_version_id"],
            ["job_versions.job_version_id"],
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["skill_id"], ["skills.skill_id"], ondelete="RESTRICT"
        ),
        sa.PrimaryKeyConstraint("job_version_skill_id"),
        sa.UniqueConstraint(
            "job_version_id",
            "skill_id",
            name="uq_job_version_skills_job_version_skill",
        ),
    )
    op.create_index(
        "ix_job_version_skills_job_version_requirement",
        "job_version_skills",
        ["job_version_id", "requirement_type"],
    )
    op.create_index(
        "ix_job_version_skills_skill_id",
        "job_version_skills",
        ["skill_id"],
    )

    op.create_table(
        "job_skill_evidences",
        sa.Column("job_version_skill_id", sa.String(), nullable=False),
        sa.Column("evidence_id", sa.String(), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.ForeignKeyConstraint(
            ["evidence_id"],
            ["evidences.evidence_id"],
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["job_version_skill_id"],
            ["job_version_skills.job_version_skill_id"],
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("job_version_skill_id", "evidence_id"),
    )
    op.create_index(
        "ix_job_skill_evidences_evidence_id",
        "job_skill_evidences",
        ["evidence_id"],
    )


def downgrade() -> None:
    op.drop_index(
        "ix_job_skill_evidences_evidence_id",
        table_name="job_skill_evidences",
    )
    op.drop_table("job_skill_evidences")
    op.drop_index(
        "ix_job_version_skills_skill_id",
        table_name="job_version_skills",
    )
    op.drop_index(
        "ix_job_version_skills_job_version_requirement",
        table_name="job_version_skills",
    )
    op.drop_table("job_version_skills")
    op.drop_index(
        "ix_job_versions_job_review_status",
        table_name="job_versions",
    )
    op.drop_table("job_versions")
    op.drop_index("ix_skills_category_status", table_name="skills")
    op.drop_table("skills")
    op.drop_index("ix_jobs_status_updated_at", table_name="jobs")
    op.drop_index("ix_jobs_normalized_name", table_name="jobs")
    op.drop_table("jobs")
