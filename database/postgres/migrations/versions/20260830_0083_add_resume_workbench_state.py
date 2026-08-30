"""Add durable resume workbench settings, reviews, and skill overrides.

Revision ID: 20260830_0083
Revises: 20260828_0082
Create Date: 2026-08-28

The development database received ``resume_parse_runs.trigger`` and its
canonical check constraint outside the checked-in Alembic chain.  Preserve
that column (and its existing retry/reparse values) when it is already present,
while still creating the complete workbench schema on clean databases.
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "20260830_0083"
down_revision: str | Sequence[str] | None = "20260828_0082"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def _column_names(table_name: str) -> set[str]:
    inspector = sa.inspect(op.get_bind())
    return {column["name"] for column in inspector.get_columns(table_name)}


def _check_constraint_names(table_name: str) -> set[str]:
    inspector = sa.inspect(op.get_bind())
    return {
        constraint["name"]
        for constraint in inspector.get_check_constraints(table_name)
        if constraint["name"] is not None
    }


def upgrade() -> None:
    op.add_column(
        "resumes",
        sa.Column(
            "workflow_disposition",
            sa.String(length=20),
            server_default=sa.text("'active'"),
            nullable=False,
        ),
    )
    op.create_check_constraint(
        "ck_resumes_workflow_disposition",
        "resumes",
        "workflow_disposition IN ('active', 'ignored', 'manual_entry')",
    )

    op.add_column(
        "resume_parse_runs",
        sa.Column("target_job_id", sa.String(), nullable=True),
    )
    op.add_column(
        "resume_parse_runs",
        sa.Column(
            "normalize_skills", sa.Boolean(), server_default=sa.true(), nullable=False
        ),
    )
    op.add_column(
        "resume_parse_runs",
        sa.Column(
            "hallucination_guard",
            sa.Boolean(),
            server_default=sa.true(),
            nullable=False,
        ),
    )
    op.add_column(
        "resume_parse_runs",
        sa.Column(
            "request_variant",
            sa.String(length=64),
            server_default=sa.text("''"),
            nullable=False,
        ),
    )
    if "trigger" not in _column_names("resume_parse_runs"):
        op.add_column(
            "resume_parse_runs",
            sa.Column(
                "trigger",
                sa.String(length=20),
                server_default=sa.text("'upload'"),
                nullable=False,
            ),
        )
    op.add_column(
        "resume_parse_runs",
        sa.Column(
            "manual_retry_count",
            sa.Integer(),
            server_default=sa.text("0"),
            nullable=False,
        ),
    )
    # 存量行的 trigger 由 server_default 一律写成 'upload'，按 trigger='retry'
    # 统计的回填只会算出 0，与 server_default 相同，因此不做这次全表 UPDATE。
    op.create_check_constraint(
        "ck_resume_parse_runs_manual_retry_count",
        "resume_parse_runs",
        "manual_retry_count >= 0",
    )
    op.add_column(
        "resume_parse_runs",
        sa.Column("parent_parse_run_id", sa.String(length=64), nullable=True),
    )
    op.add_column(
        "resume_parse_runs",
        sa.Column("source_object_key", sa.Text(), nullable=True),
    )
    op.add_column(
        "resume_parse_runs",
        sa.Column("source_file_name", sa.String(length=500), nullable=True),
    )
    op.add_column(
        "resume_parse_runs",
        sa.Column("source_content_type", sa.String(length=100), nullable=True),
    )
    op.add_column(
        "resume_parse_runs",
        sa.Column("source_file_sha256", sa.String(length=64), nullable=True),
    )
    op.add_column(
        "resume_parse_runs",
        sa.Column("source_file_size", sa.BigInteger(), nullable=True),
    )
    op.execute(
        sa.text(
            """
            UPDATE resume_parse_runs AS parse_run
            SET source_object_key = resume.object_key,
                source_file_name = resume.original_file_name,
                source_content_type = resume.detected_content_type,
                source_file_sha256 = resume.file_sha256,
                source_file_size = resume.file_size
            FROM resumes AS resume
            WHERE resume.resume_id = parse_run.resume_id
            """
        )
    )
    for column_name in (
        "source_object_key",
        "source_file_name",
        "source_content_type",
        "source_file_sha256",
        "source_file_size",
    ):
        op.alter_column("resume_parse_runs", column_name, nullable=False)
    op.create_check_constraint(
        "ck_resume_parse_runs_source_file_size",
        "resume_parse_runs",
        "source_file_size > 0",
    )
    op.create_check_constraint(
        "ck_resume_parse_runs_source_file_sha256_length",
        "resume_parse_runs",
        "char_length(source_file_sha256) = 64",
    )
    op.create_unique_constraint(
        "uq_jobs_workspace_job_id",
        "jobs",
        ["workspace_id", "job_id"],
    )
    op.create_foreign_key(
        "fk_resume_parse_runs_workspace_target_job",
        "resume_parse_runs",
        "jobs",
        ["workspace_id", "target_job_id"],
        ["workspace_id", "job_id"],
        ondelete="RESTRICT",
    )
    op.create_foreign_key(
        "fk_resume_parse_runs_parent_parse_run_id",
        "resume_parse_runs",
        "resume_parse_runs",
        ["parent_parse_run_id"],
        ["parse_run_id"],
        ondelete="SET NULL",
    )
    if "ck_resume_parse_runs_trigger" not in _check_constraint_names(
        "resume_parse_runs"
    ):
        op.create_check_constraint(
            "ck_resume_parse_runs_trigger",
            "resume_parse_runs",
            "trigger IN ('upload', 'retry', 'reparse')",
        )
    op.create_index(
        "ix_resume_parse_parent",
        "resume_parse_runs",
        ["parent_parse_run_id"],
    )

    op.create_table(
        "resume_reviews",
        sa.Column("review_id", sa.String(length=64), nullable=False),
        sa.Column("resume_id", sa.String(length=64), nullable=False),
        sa.Column("parse_run_id", sa.String(length=64), nullable=False),
        sa.Column(
            "status",
            sa.String(length=20),
            server_default=sa.text("'pending'"),
            nullable=False,
        ),
        sa.Column(
            "auto_confirm_threshold",
            sa.Numeric(precision=5, scale=4),
            server_default=sa.text("0.9"),
            nullable=False,
        ),
        sa.Column(
            "profile_overrides",
            postgresql.JSONB(astext_type=sa.Text()),
            server_default=sa.text("'{}'::jsonb"),
            nullable=False,
        ),
        sa.Column(
            "confirmed_target_ids",
            postgresql.JSONB(astext_type=sa.Text()),
            server_default=sa.text("'[]'::jsonb"),
            nullable=False,
        ),
        sa.Column(
            "revision", sa.BigInteger(), server_default=sa.text("0"), nullable=False
        ),
        sa.Column("updated_by_actor_id", sa.String(length=200), nullable=True),
        sa.Column("confirmation_source", sa.String(length=20), nullable=True),
        sa.Column("confirmed_by_actor_id", sa.String(length=200), nullable=True),
        sa.Column("confirmed_at", sa.DateTime(timezone=True), nullable=True),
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
        sa.Column("workspace_id", sa.String(), nullable=False),
        sa.CheckConstraint(
            "status IN ('pending', 'confirmed')", name="ck_resume_reviews_status"
        ),
        sa.CheckConstraint(
            "auto_confirm_threshold > 0 AND auto_confirm_threshold <= 1",
            name="ck_resume_reviews_auto_confirm_threshold",
        ),
        sa.CheckConstraint("revision >= 0", name="ck_resume_reviews_revision"),
        sa.CheckConstraint(
            "jsonb_typeof(profile_overrides) = 'object'",
            name="ck_resume_reviews_profile_overrides",
        ),
        sa.CheckConstraint(
            "jsonb_typeof(confirmed_target_ids) = 'array'",
            name="ck_resume_reviews_confirmed_target_ids",
        ),
        sa.CheckConstraint(
            "(status = 'pending' AND confirmation_source IS NULL "
            "AND confirmed_at IS NULL) OR "
            "(status = 'confirmed' AND confirmation_source IN ('auto', 'manual') "
            "AND confirmed_at IS NOT NULL)",
            name="ck_resume_reviews_confirmation_state",
        ),
        sa.CheckConstraint(
            "confirmation_source <> 'manual' OR confirmed_by_actor_id IS NOT NULL",
            name="ck_resume_reviews_manual_actor",
        ),
        sa.ForeignKeyConstraint(
            ["workspace_id"],
            ["workspaces.workspace_id"],
            name="fk_resume_reviews_workspace_id_workspaces",
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["workspace_id", "resume_id", "parse_run_id"],
            [
                "resume_parse_runs.workspace_id",
                "resume_parse_runs.resume_id",
                "resume_parse_runs.parse_run_id",
            ],
            name="fk_resume_reviews_workspace_parse_run",
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("review_id"),
        sa.UniqueConstraint(
            "workspace_id",
            "parse_run_id",
            name="uq_resume_reviews_workspace_parse_run",
        ),
    )
    op.create_index(
        "ix_resume_reviews_workspace_id",
        "resume_reviews",
        ["workspace_id"],
    )
    op.create_index(
        "ix_resume_reviews_workspace_status_updated",
        "resume_reviews",
        ["workspace_id", "status", sa.text("updated_at DESC")],
    )
    op.create_index(
        "ix_resume_reviews_resume",
        "resume_reviews",
        ["resume_id", "parse_run_id"],
    )
    op.execute(
        sa.text(
            """
            INSERT INTO resume_reviews (
                review_id, workspace_id, resume_id, parse_run_id, status,
                auto_confirm_threshold, profile_overrides, confirmed_target_ids,
                revision, confirmation_source, confirmed_at, created_at, updated_at
            )
            SELECT
                'review_' || md5(parse_run_id), workspace_id, resume_id,
                parse_run_id,
                CASE WHEN status = 'succeeded' THEN 'confirmed' ELSE 'pending' END,
                0.9, '{}'::jsonb, '[]'::jsonb, 0,
                CASE WHEN status = 'succeeded' THEN 'auto' ELSE NULL END,
                CASE
                    WHEN status = 'succeeded' THEN COALESCE(finished_at, updated_at)
                    ELSE NULL
                END,
                COALESCE(finished_at, created_at), COALESCE(finished_at, updated_at)
            FROM resume_parse_runs
            WHERE status IN ('pending', 'running', 'succeeded')
            ON CONFLICT (workspace_id, parse_run_id) DO NOTHING
            """
        )
    )

    op.add_column(
        "resume_run_skills",
        sa.Column(
            "review_status",
            sa.String(length=20),
            server_default=sa.text("'unreviewed'"),
            nullable=False,
        ),
    )
    op.add_column(
        "resume_run_skills", sa.Column("name_override", sa.String(length=200))
    )
    op.add_column(
        "resume_run_skills", sa.Column("level_override", sa.String(length=30))
    )
    op.add_column(
        "resume_run_skills",
        sa.Column("is_manual", sa.Boolean(), server_default=sa.false(), nullable=False),
    )
    op.add_column(
        "resume_run_skills",
        sa.Column("reviewed_by_actor_id", sa.String(length=200)),
    )
    op.add_column(
        "resume_run_skills",
        sa.Column("reviewed_at", sa.DateTime(timezone=True)),
    )
    op.create_check_constraint(
        "ck_resume_run_skills_review_status",
        "resume_run_skills",
        "review_status IN ('unreviewed', 'confirmed', 'removed')",
    )
    op.create_check_constraint(
        "ck_resume_run_skills_name_override",
        "resume_run_skills",
        "name_override IS NULL OR char_length(trim(name_override)) > 0",
    )


def downgrade() -> None:
    op.drop_constraint(
        "ck_resume_run_skills_name_override", "resume_run_skills", type_="check"
    )
    op.drop_constraint(
        "ck_resume_run_skills_review_status", "resume_run_skills", type_="check"
    )
    op.drop_column("resume_run_skills", "reviewed_at")
    op.drop_column("resume_run_skills", "reviewed_by_actor_id")
    op.drop_column("resume_run_skills", "is_manual")
    op.drop_column("resume_run_skills", "level_override")
    op.drop_column("resume_run_skills", "name_override")
    op.drop_column("resume_run_skills", "review_status")

    op.drop_index("ix_resume_reviews_resume", table_name="resume_reviews")
    op.drop_index(
        "ix_resume_reviews_workspace_status_updated", table_name="resume_reviews"
    )
    op.drop_index("ix_resume_reviews_workspace_id", table_name="resume_reviews")
    op.drop_table("resume_reviews")

    op.drop_index("ix_resume_parse_parent", table_name="resume_parse_runs")
    op.drop_constraint(
        "ck_resume_parse_runs_manual_retry_count",
        "resume_parse_runs",
        type_="check",
    )
    op.drop_constraint(
        "ck_resume_parse_runs_trigger", "resume_parse_runs", type_="check"
    )
    op.drop_constraint(
        "fk_resume_parse_runs_parent_parse_run_id",
        "resume_parse_runs",
        type_="foreignkey",
    )
    op.drop_constraint(
        "fk_resume_parse_runs_workspace_target_job",
        "resume_parse_runs",
        type_="foreignkey",
    )
    op.drop_constraint("uq_jobs_workspace_job_id", "jobs", type_="unique")
    op.drop_constraint(
        "ck_resume_parse_runs_source_file_sha256_length",
        "resume_parse_runs",
        type_="check",
    )
    op.drop_constraint(
        "ck_resume_parse_runs_source_file_size",
        "resume_parse_runs",
        type_="check",
    )
    op.drop_column("resume_parse_runs", "source_file_size")
    op.drop_column("resume_parse_runs", "source_file_sha256")
    op.drop_column("resume_parse_runs", "source_content_type")
    op.drop_column("resume_parse_runs", "source_file_name")
    op.drop_column("resume_parse_runs", "source_object_key")
    op.drop_column("resume_parse_runs", "parent_parse_run_id")
    op.drop_column("resume_parse_runs", "manual_retry_count")
    op.drop_column("resume_parse_runs", "trigger")
    op.drop_column("resume_parse_runs", "request_variant")
    op.drop_column("resume_parse_runs", "hallucination_guard")
    op.drop_column("resume_parse_runs", "normalize_skills")
    op.drop_column("resume_parse_runs", "target_job_id")

    op.drop_constraint("ck_resumes_workflow_disposition", "resumes", type_="check")
    op.drop_column("resumes", "workflow_disposition")
