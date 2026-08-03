"""create resume parsing and independent skill domain

Revision ID: 20260803_0019
Revises: 20260803_0018
Create Date: 2026-08-03
"""

from collections.abc import Sequence

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql


revision: str = "20260803_0019"
down_revision: str | Sequence[str] | None = "20260803_0018"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "resumes",
        sa.Column("resume_id", sa.String(length=64), nullable=False),
        sa.Column("original_file_name", sa.String(length=500), nullable=False),
        sa.Column("declared_content_type", sa.String(length=100)),
        sa.Column("detected_content_type", sa.String(length=100), nullable=False),
        sa.Column("file_size", sa.BigInteger(), nullable=False),
        sa.Column("file_sha256", sa.String(length=64), nullable=False),
        sa.Column("object_key", sa.Text(), nullable=False),
        sa.Column("deleted_at", sa.DateTime(timezone=True)),
        sa.Column("purge_after", sa.DateTime(timezone=True)),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.now(),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.now(),
            nullable=False,
        ),
        sa.CheckConstraint("file_size > 0", name="ck_resumes_file_size"),
        sa.CheckConstraint(
            "char_length(file_sha256) = 64",
            name="ck_resumes_file_sha256_length",
        ),
        sa.CheckConstraint(
            "purge_after IS NULL OR deleted_at IS NOT NULL",
            name="ck_resumes_purge_after_deleted",
        ),
        sa.PrimaryKeyConstraint("resume_id"),
        sa.UniqueConstraint("object_key", name="uq_resumes_object_key"),
    )
    op.create_index("ix_resumes_sha256", "resumes", ["file_sha256"])
    op.create_index(
        "ix_resumes_active_created",
        "resumes",
        [sa.text("created_at DESC"), "resume_id"],
        postgresql_where=sa.text("deleted_at IS NULL"),
    )

    op.create_table(
        "resume_parse_runs",
        sa.Column("parse_run_id", sa.String(length=64), nullable=False),
        sa.Column("resume_id", sa.String(length=64), nullable=False),
        sa.Column("run_no", sa.Integer(), nullable=False),
        sa.Column("status", sa.String(length=20), nullable=False),
        sa.Column("attempt_count", sa.Integer(), server_default="0", nullable=False),
        sa.Column("cleaning_result", postgresql.JSONB(astext_type=sa.Text())),
        sa.Column("cleaned_content_hash", sa.String(length=64)),
        sa.Column("model_name", sa.String(length=200), nullable=False),
        sa.Column("parser_version", sa.String(length=50), nullable=False),
        sa.Column("prompt_version", sa.String(length=50), nullable=False),
        sa.Column("schema_version", sa.String(length=50), nullable=False),
        sa.Column("extractor_version", sa.String(length=50), nullable=False),
        sa.Column("extraction_fingerprint", sa.String(length=64), nullable=False),
        sa.Column("parsed_result", postgresql.JSONB(astext_type=sa.Text())),
        sa.Column("overall_confidence", sa.Numeric(5, 4)),
        sa.Column(
            "warnings",
            postgresql.JSONB(astext_type=sa.Text()),
            server_default=sa.text("'[]'::jsonb"),
            nullable=False,
        ),
        sa.Column("input_tokens", sa.Integer()),
        sa.Column("output_tokens", sa.Integer()),
        sa.Column("latency_ms", sa.Integer()),
        sa.Column("error_code", sa.String(length=100)),
        sa.Column("error_message", sa.Text()),
        sa.Column("locked_by", sa.String(length=200)),
        sa.Column("locked_until", sa.DateTime(timezone=True)),
        sa.Column("started_at", sa.DateTime(timezone=True)),
        sa.Column("finished_at", sa.DateTime(timezone=True)),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.now(),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.now(),
            nullable=False,
        ),
        sa.CheckConstraint("run_no > 0", name="ck_resume_parse_runs_run_no"),
        sa.CheckConstraint(
            "attempt_count >= 0", name="ck_resume_parse_runs_attempt_count"
        ),
        sa.CheckConstraint(
            "status IN ('pending', 'running', 'succeeded', 'failed', 'cancelled')",
            name="ck_resume_parse_runs_status",
        ),
        sa.CheckConstraint(
            "overall_confidence IS NULL OR "
            "(overall_confidence >= 0 AND overall_confidence <= 1)",
            name="ck_resume_parse_runs_confidence",
        ),
        sa.CheckConstraint(
            "status <> 'succeeded' OR parsed_result IS NOT NULL",
            name="ck_resume_parse_runs_succeeded_result",
        ),
        sa.CheckConstraint(
            "(locked_by IS NULL) = (locked_until IS NULL)",
            name="ck_resume_parse_runs_lease_pair",
        ),
        sa.ForeignKeyConstraint(
            ["resume_id"], ["resumes.resume_id"], ondelete="CASCADE"
        ),
        sa.PrimaryKeyConstraint("parse_run_id"),
        sa.UniqueConstraint(
            "resume_id", "run_no", name="uq_resume_parse_runs_resume_no"
        ),
    )
    op.create_index(
        "ix_resume_parse_latest",
        "resume_parse_runs",
        ["resume_id", sa.text("run_no DESC")],
    )
    op.create_index(
        "ix_resume_parse_pending",
        "resume_parse_runs",
        ["created_at", "parse_run_id"],
        postgresql_where=sa.text("status = 'pending'"),
    )
    op.create_index(
        "ix_resume_parse_expired",
        "resume_parse_runs",
        ["locked_until"],
        postgresql_where=sa.text("status = 'running'"),
    )
    op.create_index(
        "uq_resume_parse_fingerprint",
        "resume_parse_runs",
        ["resume_id", "extraction_fingerprint"],
        unique=True,
        postgresql_where=sa.text("status = 'succeeded'"),
    )

    op.create_table(
        "resume_skills",
        sa.Column("resume_skill_id", sa.String(length=64), nullable=False),
        sa.Column("name", sa.String(length=200), nullable=False),
        sa.Column("normalized_name", sa.String(length=200), nullable=False),
        sa.Column("category", sa.String(length=100), nullable=False),
        sa.Column("description", sa.Text()),
        sa.Column("source", sa.String(length=100), nullable=False),
        sa.Column("is_active", sa.Boolean(), server_default=sa.true(), nullable=False),
        sa.Column("merged_into_skill_id", sa.String(length=64)),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.now(),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.now(),
            nullable=False,
        ),
        sa.CheckConstraint(
            "merged_into_skill_id IS NULL OR merged_into_skill_id <> resume_skill_id",
            name="ck_resume_skills_not_self_merged",
        ),
        sa.CheckConstraint(
            "merged_into_skill_id IS NULL OR is_active = false",
            name="ck_resume_skills_merged_inactive",
        ),
        sa.ForeignKeyConstraint(
            ["merged_into_skill_id"],
            ["resume_skills.resume_skill_id"],
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("resume_skill_id"),
        sa.UniqueConstraint(
            "normalized_name", name="uq_resume_skills_normalized_name"
        ),
    )
    op.create_index(
        "ix_resume_skills_category_active",
        "resume_skills",
        ["category", "is_active"],
    )
    op.create_index(
        "ix_resume_skills_merged_into",
        "resume_skills",
        ["merged_into_skill_id"],
        postgresql_where=sa.text("merged_into_skill_id IS NOT NULL"),
    )

    op.create_table(
        "resume_skill_aliases",
        sa.Column("alias_id", sa.BigInteger(), autoincrement=True, nullable=False),
        sa.Column("resume_skill_id", sa.String(length=64), nullable=False),
        sa.Column("alias", sa.String(length=200), nullable=False),
        sa.Column("normalized_alias", sa.String(length=200), nullable=False),
        sa.Column("source", sa.String(length=100), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.now(),
            nullable=False,
        ),
        sa.ForeignKeyConstraint(
            ["resume_skill_id"],
            ["resume_skills.resume_skill_id"],
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("alias_id"),
        sa.UniqueConstraint(
            "resume_skill_id",
            "normalized_alias",
            name="uq_resume_skill_aliases_skill_normalized",
        ),
    )
    op.create_index(
        "ix_resume_skill_alias_normalized",
        "resume_skill_aliases",
        ["normalized_alias"],
    )
    op.create_index(
        "ix_resume_skill_alias_skill",
        "resume_skill_aliases",
        ["resume_skill_id"],
    )

    op.create_table(
        "resume_run_skills",
        sa.Column("resume_run_skill_id", sa.String(length=64), nullable=False),
        sa.Column("parse_run_id", sa.String(length=64), nullable=False),
        sa.Column("source_skill_index", sa.Integer(), nullable=False),
        sa.Column("resume_skill_id", sa.String(length=64)),
        sa.Column("extracted_name", sa.String(length=200), nullable=False),
        sa.Column("normalized_name", sa.String(length=200), nullable=False),
        sa.Column("extracted_category", sa.String(length=100)),
        sa.Column("level", sa.String(length=30)),
        sa.Column("experience_months", sa.Integer()),
        sa.Column("confidence", sa.Numeric(5, 4), nullable=False),
        sa.Column(
            "evidence_segment_ids",
            postgresql.JSONB(astext_type=sa.Text()),
            nullable=False,
        ),
        sa.Column("resolution_status", sa.String(length=20), nullable=False),
        sa.Column("resolution_method", sa.String(length=30)),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.now(),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.now(),
            nullable=False,
        ),
        sa.CheckConstraint(
            "source_skill_index >= 0", name="ck_resume_run_skills_source_index"
        ),
        sa.CheckConstraint(
            "experience_months IS NULL OR experience_months >= 0",
            name="ck_resume_run_skills_experience_months",
        ),
        sa.CheckConstraint(
            "confidence >= 0 AND confidence <= 1",
            name="ck_resume_run_skills_confidence",
        ),
        sa.CheckConstraint(
            "resolution_status IN ('resolved', 'unresolved', 'ambiguous')",
            name="ck_resume_run_skills_resolution_status",
        ),
        sa.CheckConstraint(
            "resolution_method IS NULL OR resolution_method IN ('exact_name', 'alias')",
            name="ck_resume_run_skills_resolution_method",
        ),
        sa.CheckConstraint(
            "(resolution_status = 'resolved' AND resume_skill_id IS NOT NULL) OR "
            "(resolution_status <> 'resolved' AND resume_skill_id IS NULL)",
            name="ck_resume_run_skills_resolution_target",
        ),
        sa.ForeignKeyConstraint(
            ["parse_run_id"],
            ["resume_parse_runs.parse_run_id"],
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["resume_skill_id"],
            ["resume_skills.resume_skill_id"],
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("resume_run_skill_id"),
        sa.UniqueConstraint(
            "parse_run_id",
            "source_skill_index",
            name="uq_resume_run_skills_run_index",
        ),
    )
    op.create_index(
        "ix_resume_run_skills_run",
        "resume_run_skills",
        ["parse_run_id", "source_skill_index"],
    )
    op.create_index(
        "ix_resume_run_skills_skill",
        "resume_run_skills",
        ["resume_skill_id", "parse_run_id"],
    )
    op.create_index(
        "ix_resume_run_skills_unresolved",
        "resume_run_skills",
        ["normalized_name", "created_at"],
        postgresql_where=sa.text(
            "resolution_status IN ('unresolved', 'ambiguous')"
        ),
    )
    op.create_index(
        "uq_resume_run_resolved_skill",
        "resume_run_skills",
        ["parse_run_id", "resume_skill_id"],
        unique=True,
        postgresql_where=sa.text("resume_skill_id IS NOT NULL"),
    )

    op.create_table(
        "resume_job_skill_mappings",
        sa.Column("resume_skill_id", sa.String(length=64), nullable=False),
        sa.Column("job_skill_id", sa.String(), nullable=False),
        sa.Column("mapping_type", sa.String(length=30), nullable=False),
        sa.Column("confidence", sa.Numeric(5, 4), nullable=False),
        sa.Column("mapping_source", sa.String(length=100), nullable=False),
        sa.Column("is_active", sa.Boolean(), server_default=sa.true(), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.now(),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.now(),
            nullable=False,
        ),
        sa.CheckConstraint(
            "mapping_type IN ('exact', 'equivalent', 'narrower', 'broader', 'related')",
            name="ck_resume_job_skill_mappings_type",
        ),
        sa.CheckConstraint(
            "confidence >= 0 AND confidence <= 1",
            name="ck_resume_job_skill_mappings_confidence",
        ),
        sa.ForeignKeyConstraint(
            ["job_skill_id"], ["skills.skill_id"], ondelete="RESTRICT"
        ),
        sa.ForeignKeyConstraint(
            ["resume_skill_id"],
            ["resume_skills.resume_skill_id"],
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("resume_skill_id", "job_skill_id"),
    )
    op.create_index(
        "ix_resume_job_mapping_job_skill",
        "resume_job_skill_mappings",
        ["job_skill_id", "resume_skill_id"],
        postgresql_where=sa.text("is_active = true"),
    )


def downgrade() -> None:
    op.drop_table("resume_job_skill_mappings")
    op.drop_table("resume_run_skills")
    op.drop_table("resume_skill_aliases")
    op.drop_table("resume_skills")
    op.drop_table("resume_parse_runs")
    op.drop_table("resumes")
