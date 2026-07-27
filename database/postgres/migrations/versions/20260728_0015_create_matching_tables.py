"""create matching, recommendations and learning paths tables

Revision ID: 20260728_0015
Revises: 20260727_0014
Create Date: 2026-07-28
"""

from collections.abc import Sequence

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql


revision: str = "20260728_0015"
down_revision: str | Sequence[str] | None = "20260727_0014"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "matches",
        sa.Column("match_id", sa.String(), nullable=False),
        sa.Column(
            "target_job_id",
            sa.String(),
            sa.ForeignKey("jobs.job_id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("resume_id", sa.String(), nullable=True),
        sa.Column(
            "overall_score",
            sa.Numeric(precision=5, scale=4),
            nullable=False,
            server_default="0",
        ),
        sa.Column(
            "dimension_scores",
            postgresql.JSONB(astext_type=sa.Text()),
            nullable=False,
            server_default=sa.text("'{}'::jsonb"),
        ),
        sa.Column(
            "status",
            sa.String(length=20),
            nullable=False,
            server_default=sa.text("'pending'"),
        ),
        sa.Column("error_message", sa.Text(), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("now()"),
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("now()"),
        ),
        sa.CheckConstraint(
            "status IN ('pending', 'running', 'succeeded', 'failed', 'cancelled')",
            name="ck_matches_status",
        ),
        sa.CheckConstraint(
            "overall_score >= 0 AND overall_score <= 1",
            name="ck_matches_overall_score",
        ),
        sa.PrimaryKeyConstraint("match_id"),
    )
    op.create_index("ix_matches_target_job_id", "matches", ["target_job_id"])
    op.create_index("ix_matches_resume_id", "matches", ["resume_id"])
    op.create_index("ix_matches_status_created_at", "matches", ["status", "created_at"])

    op.create_table(
        "match_matched_skills",
        sa.Column("id", sa.String(), nullable=False),
        sa.Column(
            "match_id",
            sa.String(),
            sa.ForeignKey("matches.match_id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "skill_id",
            sa.String(),
            sa.ForeignKey("skills.skill_id", ondelete="RESTRICT"),
            nullable=False,
        ),
        sa.Column("skill_name", sa.String(length=200), nullable=False),
        sa.Column("candidate_evidence", sa.Text(), nullable=True),
        sa.Column(
            "score",
            sa.Numeric(precision=5, scale=4),
            nullable=False,
            server_default="0",
        ),
        sa.Column(
            "job_evidence_ids",
            postgresql.JSONB(astext_type=sa.Text()),
            nullable=False,
            server_default=sa.text("'[]'::jsonb"),
        ),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("now()"),
        ),
        sa.CheckConstraint(
            "score >= 0 AND score <= 1",
            name="ck_match_matched_skills_score",
        ),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_match_matched_skills_match_id", "match_matched_skills", ["match_id"])
    op.create_index("ix_match_matched_skills_skill_id", "match_matched_skills", ["skill_id"])

    op.create_table(
        "match_missing_skills",
        sa.Column("id", sa.String(), nullable=False),
        sa.Column(
            "match_id",
            sa.String(),
            sa.ForeignKey("matches.match_id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "skill_id",
            sa.String(),
            sa.ForeignKey("skills.skill_id", ondelete="RESTRICT"),
            nullable=False,
        ),
        sa.Column("skill_name", sa.String(length=200), nullable=False),
        sa.Column(
            "importance",
            sa.Numeric(precision=5, scale=4),
            nullable=False,
            server_default="0",
        ),
        sa.Column("reason", sa.Text(), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("now()"),
        ),
        sa.CheckConstraint(
            "importance >= 0 AND importance <= 1",
            name="ck_match_missing_skills_importance",
        ),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_match_missing_skills_match_id", "match_missing_skills", ["match_id"])
    op.create_index("ix_match_missing_skills_skill_id", "match_missing_skills", ["skill_id"])

    op.create_table(
        "match_advantage_skills",
        sa.Column("id", sa.String(), nullable=False),
        sa.Column(
            "match_id",
            sa.String(),
            sa.ForeignKey("matches.match_id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "skill_id",
            sa.String(),
            sa.ForeignKey("skills.skill_id", ondelete="RESTRICT"),
            nullable=False,
        ),
        sa.Column("skill_name", sa.String(length=200), nullable=False),
        sa.Column("reason", sa.Text(), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("now()"),
        ),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_match_advantage_skills_match_id", "match_advantage_skills", ["match_id"])
    op.create_index("ix_match_advantage_skills_skill_id", "match_advantage_skills", ["skill_id"])

    op.create_table(
        "recommendations",
        sa.Column("recommendation_id", sa.String(), nullable=False),
        sa.Column(
            "match_id",
            sa.String(),
            sa.ForeignKey("matches.match_id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "target_job_id",
            sa.String(),
            sa.ForeignKey("jobs.job_id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("now()"),
        ),
        sa.PrimaryKeyConstraint("recommendation_id"),
    )
    op.create_index("ix_recommendations_match_id", "recommendations", ["match_id"])
    op.create_index("ix_recommendations_target_job_id", "recommendations", ["target_job_id"])
    op.create_index("ix_recommendations_created_at", "recommendations", ["created_at"])

    op.create_table(
        "recommendation_items",
        sa.Column("item_id", sa.String(), nullable=False),
        sa.Column(
            "recommendation_id",
            sa.String(),
            sa.ForeignKey("recommendations.recommendation_id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "skill_id",
            sa.String(),
            sa.ForeignKey("skills.skill_id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column("title", sa.String(length=500), nullable=False),
        sa.Column(
            "priority",
            sa.String(length=20),
            nullable=False,
            server_default=sa.text("'medium'"),
        ),
        sa.Column("reason", sa.Text(), nullable=False),
        sa.Column(
            "evidence_ids",
            postgresql.JSONB(astext_type=sa.Text()),
            nullable=False,
            server_default=sa.text("'[]'::jsonb"),
        ),
        sa.Column(
            "suggested_actions",
            postgresql.JSONB(astext_type=sa.Text()),
            nullable=False,
            server_default=sa.text("'[]'::jsonb"),
        ),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("now()"),
        ),
        sa.CheckConstraint(
            "priority IN ('high', 'medium', 'low')",
            name="ck_recommendation_items_priority",
        ),
        sa.PrimaryKeyConstraint("item_id"),
    )
    op.create_index(
        "ix_recommendation_items_recommendation_id",
        "recommendation_items",
        ["recommendation_id"],
    )
    op.create_index(
        "ix_recommendation_items_skill_id",
        "recommendation_items",
        ["skill_id"],
    )

    op.create_table(
        "learning_paths",
        sa.Column("learning_path_id", sa.String(), nullable=False),
        sa.Column(
            "match_id",
            sa.String(),
            sa.ForeignKey("matches.match_id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "target_job_id",
            sa.String(),
            sa.ForeignKey("jobs.job_id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("time_budget_weeks", sa.Integer(), nullable=True),
        sa.Column("weekly_hours", sa.Integer(), nullable=True),
        sa.Column("total_estimated_weeks", sa.Integer(), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("now()"),
        ),
        sa.PrimaryKeyConstraint("learning_path_id"),
    )
    op.create_index("ix_learning_paths_match_id", "learning_paths", ["match_id"])
    op.create_index("ix_learning_paths_target_job_id", "learning_paths", ["target_job_id"])
    op.create_index("ix_learning_paths_created_at", "learning_paths", ["created_at"])

    op.create_table(
        "learning_path_steps",
        sa.Column("step_id", sa.String(), nullable=False),
        sa.Column(
            "learning_path_id",
            sa.String(),
            sa.ForeignKey("learning_paths.learning_path_id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("order", sa.Integer(), nullable=False),
        sa.Column("title", sa.String(length=500), nullable=False),
        sa.Column(
            "target_skills",
            postgresql.JSONB(astext_type=sa.Text()),
            nullable=False,
            server_default=sa.text("'[]'::jsonb"),
        ),
        sa.Column(
            "estimated_weeks",
            sa.Integer(),
            nullable=False,
            server_default="1",
        ),
        sa.Column("deliverable", sa.Text(), nullable=False),
        sa.Column(
            "resources",
            postgresql.JSONB(astext_type=sa.Text()),
            nullable=False,
            server_default=sa.text("'[]'::jsonb"),
        ),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("now()"),
        ),
        sa.CheckConstraint(
            '"order" >= 1',
            name="ck_learning_path_steps_order",
        ),
        sa.CheckConstraint(
            "estimated_weeks > 0",
            name="ck_learning_path_steps_estimated_weeks",
        ),
        sa.PrimaryKeyConstraint("step_id"),
    )
    op.create_index(
        "ix_learning_path_steps_learning_path_id",
        "learning_path_steps",
        ["learning_path_id"],
    )
    op.create_index(
        "ix_learning_path_steps_order",
        "learning_path_steps",
        ["learning_path_id", "order"],
    )


def downgrade() -> None:
    op.drop_index("ix_learning_path_steps_order", table_name="learning_path_steps")
    op.drop_index("ix_learning_path_steps_learning_path_id", table_name="learning_path_steps")
    op.drop_table("learning_path_steps")
    op.drop_index("ix_learning_paths_created_at", table_name="learning_paths")
    op.drop_index("ix_learning_paths_target_job_id", table_name="learning_paths")
    op.drop_index("ix_learning_paths_match_id", table_name="learning_paths")
    op.drop_table("learning_paths")
    op.drop_index("ix_recommendation_items_skill_id", table_name="recommendation_items")
    op.drop_index(
        "ix_recommendation_items_recommendation_id",
        table_name="recommendation_items",
    )
    op.drop_table("recommendation_items")
    op.drop_index("ix_recommendations_created_at", table_name="recommendations")
    op.drop_index("ix_recommendations_target_job_id", table_name="recommendations")
    op.drop_index("ix_recommendations_match_id", table_name="recommendations")
    op.drop_table("recommendations")
    op.drop_index("ix_match_advantage_skills_skill_id", table_name="match_advantage_skills")
    op.drop_index("ix_match_advantage_skills_match_id", table_name="match_advantage_skills")
    op.drop_table("match_advantage_skills")
    op.drop_index("ix_match_missing_skills_skill_id", table_name="match_missing_skills")
    op.drop_index("ix_match_missing_skills_match_id", table_name="match_missing_skills")
    op.drop_table("match_missing_skills")
    op.drop_index("ix_match_matched_skills_skill_id", table_name="match_matched_skills")
    op.drop_index("ix_match_matched_skills_match_id", table_name="match_matched_skills")
    op.drop_table("match_matched_skills")
    op.drop_index("ix_matches_status_created_at", table_name="matches")
    op.drop_index("ix_matches_resume_id", table_name="matches")
    op.drop_index("ix_matches_target_job_id", table_name="matches")
    op.drop_table("matches")
