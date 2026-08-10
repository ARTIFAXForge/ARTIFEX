"""create matching, recommendations and learning path tables

Revision ID: 20260809_0028
Revises: 20260809_0027
Create Date: 2026-08-09
"""

from collections.abc import Sequence

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql


revision: str = "20260809_0028"
down_revision: str | Sequence[str] | None = "20260809_0027"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "match_results",
        sa.Column("match_id", sa.String(length=64), nullable=False),
        sa.Column("workspace_id", sa.String(), nullable=False),
        sa.Column("target_job_id", sa.String(), nullable=False),
        sa.Column("resume_id", sa.String(length=64), nullable=True),
        sa.Column("candidate_name", sa.String(length=200), nullable=True),
        sa.Column("status", sa.String(length=20), nullable=False, server_default="pending"),
        sa.Column("overall_score", sa.Numeric(5, 4), nullable=True),
        sa.Column("dimension_scores", postgresql.JSONB(astext_type=sa.Text()), nullable=True),
        sa.Column("matched_skills", postgresql.JSONB(astext_type=sa.Text()), nullable=True),
        sa.Column("missing_skills", postgresql.JSONB(astext_type=sa.Text()), nullable=True),
        sa.Column("advantage_skills", postgresql.JSONB(astext_type=sa.Text()), nullable=True),
        sa.Column("project_experience", postgresql.JSONB(astext_type=sa.Text()), nullable=True),
        sa.Column("domain_experience", postgresql.JSONB(astext_type=sa.Text()), nullable=True),
        sa.Column("error_message", sa.Text(), nullable=True),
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
            "status IN ('pending', 'running', 'succeeded', 'failed')",
            name="ck_match_results_status",
        ),
        sa.CheckConstraint(
            "overall_score IS NULL OR (overall_score >= 0 AND overall_score <= 1)",
            name="ck_match_results_overall_score",
        ),
        sa.ForeignKeyConstraint(
            ["target_job_id"], ["jobs.job_id"], ondelete="CASCADE"
        ),
        sa.ForeignKeyConstraint(
            ["resume_id"], ["resumes.resume_id"], ondelete="SET NULL"
        ),
        sa.ForeignKeyConstraint(
            ["workspace_id"], ["workspaces.workspace_id"], ondelete="RESTRICT"
        ),
        sa.PrimaryKeyConstraint("match_id"),
    )
    op.create_index("ix_match_results_workspace", "match_results", ["workspace_id"])
    op.create_index("ix_match_results_job", "match_results", ["target_job_id"])
    op.create_index("ix_match_results_resume", "match_results", ["resume_id"])
    op.create_index("ix_match_results_status_created", "match_results", ["status", "created_at"])

    op.create_table(
        "recommendation_items",
        sa.Column("recommendation_item_id", sa.String(length=64), nullable=False),
        sa.Column("workspace_id", sa.String(), nullable=False),
        sa.Column("recommendation_id", sa.String(length=64), nullable=False),
        sa.Column("match_id", sa.String(length=64), nullable=False),
        sa.Column("skill_id", sa.String(), nullable=True),
        sa.Column("title", sa.String(length=300), nullable=False),
        sa.Column("priority", sa.String(length=20), nullable=False),
        sa.Column("reason", sa.Text(), nullable=False),
        sa.Column(
            "evidence_ids",
            postgresql.JSONB(astext_type=sa.Text()),
            server_default=sa.text("'[]'::jsonb"),
            nullable=False,
        ),
        sa.Column(
            "suggested_actions",
            postgresql.JSONB(astext_type=sa.Text()),
            server_default=sa.text("'[]'::jsonb"),
            nullable=False,
        ),
        sa.Column("score", sa.Numeric(5, 4), nullable=False, server_default="0"),
        sa.Column("sort_order", sa.Integer(), nullable=False, server_default="0"),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.now(),
            nullable=False,
        ),
        sa.CheckConstraint(
            "priority IN ('high', 'medium', 'low')",
            name="ck_recommendation_items_priority",
        ),
        sa.CheckConstraint(
            "score >= 0 AND score <= 1",
            name="ck_recommendation_items_score",
        ),
        sa.ForeignKeyConstraint(
            ["match_id"], ["match_results.match_id"], ondelete="CASCADE"
        ),
        sa.ForeignKeyConstraint(
            ["skill_id"], ["skills.skill_id"], ondelete="SET NULL"
        ),
        sa.ForeignKeyConstraint(
            ["workspace_id"], ["workspaces.workspace_id"], ondelete="RESTRICT"
        ),
        sa.PrimaryKeyConstraint("recommendation_item_id"),
    )
    op.create_index("ix_recommendation_items_workspace", "recommendation_items", ["workspace_id"])
    op.create_index("ix_recommendation_items_match", "recommendation_items", ["match_id"])
    op.create_index("ix_recommendation_items_recommendation", "recommendation_items", ["recommendation_id", "sort_order"])

    op.create_table(
        "learning_path_steps",
        sa.Column("learning_path_step_id", sa.String(length=64), nullable=False),
        sa.Column("workspace_id", sa.String(), nullable=False),
        sa.Column("learning_path_id", sa.String(length=64), nullable=False),
        sa.Column("match_id", sa.String(length=64), nullable=False),
        sa.Column("step_order", sa.Integer(), nullable=False),
        sa.Column("title", sa.String(length=300), nullable=False),
        sa.Column(
            "target_skills",
            postgresql.JSONB(astext_type=sa.Text()),
            server_default=sa.text("'[]'::jsonb"),
            nullable=False,
        ),
        sa.Column("estimated_weeks", sa.Integer(), nullable=False),
        sa.Column("weekly_hours", sa.Integer(), nullable=False, server_default="10"),
        sa.Column("deliverable", sa.Text(), nullable=False),
        sa.Column("resources", postgresql.JSONB(astext_type=sa.Text()), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.now(),
            nullable=False,
        ),
        sa.CheckConstraint(
            "step_order > 0",
            name="ck_learning_path_steps_order",
        ),
        sa.CheckConstraint(
            "estimated_weeks > 0",
            name="ck_learning_path_steps_weeks",
        ),
        sa.ForeignKeyConstraint(
            ["match_id"], ["match_results.match_id"], ondelete="CASCADE"
        ),
        sa.ForeignKeyConstraint(
            ["workspace_id"], ["workspaces.workspace_id"], ondelete="RESTRICT"
        ),
        sa.PrimaryKeyConstraint("learning_path_step_id"),
    )
    op.create_index("ix_learning_path_steps_workspace", "learning_path_steps", ["workspace_id"])
    op.create_index("ix_learning_path_steps_path", "learning_path_steps", ["learning_path_id", "step_order"])
    op.create_index("ix_learning_path_steps_match", "learning_path_steps", ["match_id"])


def downgrade() -> None:
    op.drop_table("learning_path_steps")
    op.drop_table("recommendation_items")
    op.drop_table("match_results")
