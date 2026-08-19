"""add recommendation and learning path aggregates

Revision ID: 20260819_0041
Revises: 20260818_0040
Create Date: 2026-08-19
"""

from collections.abc import Sequence

from alembic import op
import sqlalchemy as sa


revision: str = "20260819_0041"
down_revision: str | Sequence[str] | None = "20260818_0040"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "recommendations",
        sa.Column("recommendation_id", sa.String(length=64), nullable=False),
        sa.Column("workspace_id", sa.String(), nullable=False),
        sa.Column("match_id", sa.String(length=64), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.now(),
            nullable=False,
        ),
        sa.ForeignKeyConstraint(
            ["match_id"], ["match_results.match_id"], ondelete="CASCADE"
        ),
        sa.ForeignKeyConstraint(
            ["workspace_id"], ["workspaces.workspace_id"], ondelete="RESTRICT"
        ),
        sa.PrimaryKeyConstraint("recommendation_id"),
        sa.UniqueConstraint(
            "workspace_id",
            "recommendation_id",
            name="uq_recommendations_workspace_recommendation",
        ),
    )
    op.create_index(
        "ix_recommendations_workspace_id",
        "recommendations",
        ["workspace_id"],
    )
    op.create_index(
        "ix_recommendations_match_created",
        "recommendations",
        ["match_id", "created_at"],
    )
    op.execute(
        sa.text(
            """
            INSERT INTO recommendations (
                recommendation_id,
                workspace_id,
                match_id,
                created_at
            )
            SELECT
                recommendation_id,
                workspace_id,
                match_id,
                MIN(created_at)
            FROM recommendation_items
            GROUP BY recommendation_id, workspace_id, match_id
            """
        )
    )
    op.create_foreign_key(
        "fk_recommendation_items_workspace_recommendation",
        "recommendation_items",
        "recommendations",
        ["workspace_id", "recommendation_id"],
        ["workspace_id", "recommendation_id"],
        ondelete="CASCADE",
    )

    op.create_table(
        "learning_paths",
        sa.Column("learning_path_id", sa.String(length=64), nullable=False),
        sa.Column("workspace_id", sa.String(), nullable=False),
        sa.Column("match_id", sa.String(length=64), nullable=False),
        sa.Column("requested_time_budget_weeks", sa.Integer(), nullable=True),
        sa.Column("total_weeks", sa.Integer(), nullable=False),
        sa.Column("weekly_hours", sa.Integer(), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.now(),
            nullable=False,
        ),
        sa.CheckConstraint(
            "requested_time_budget_weeks IS NULL OR requested_time_budget_weeks > 0",
            name="ck_learning_paths_requested_weeks",
        ),
        sa.CheckConstraint("total_weeks > 0", name="ck_learning_paths_total_weeks"),
        sa.CheckConstraint("weekly_hours > 0", name="ck_learning_paths_weekly_hours"),
        sa.ForeignKeyConstraint(
            ["match_id"], ["match_results.match_id"], ondelete="CASCADE"
        ),
        sa.ForeignKeyConstraint(
            ["workspace_id"], ["workspaces.workspace_id"], ondelete="RESTRICT"
        ),
        sa.PrimaryKeyConstraint("learning_path_id"),
        sa.UniqueConstraint(
            "workspace_id",
            "learning_path_id",
            name="uq_learning_paths_workspace_path",
        ),
    )
    op.create_index(
        "ix_learning_paths_workspace_id",
        "learning_paths",
        ["workspace_id"],
    )
    op.create_index(
        "ix_learning_paths_match_created",
        "learning_paths",
        ["match_id", "created_at"],
    )
    op.execute(
        sa.text(
            """
            INSERT INTO learning_paths (
                learning_path_id,
                workspace_id,
                match_id,
                requested_time_budget_weeks,
                total_weeks,
                weekly_hours,
                created_at
            )
            SELECT
                learning_path_id,
                workspace_id,
                match_id,
                NULL,
                SUM(estimated_weeks),
                MIN(weekly_hours),
                MIN(created_at)
            FROM learning_path_steps
            GROUP BY learning_path_id, workspace_id, match_id
            """
        )
    )
    op.create_foreign_key(
        "fk_learning_path_steps_workspace_path",
        "learning_path_steps",
        "learning_paths",
        ["workspace_id", "learning_path_id"],
        ["workspace_id", "learning_path_id"],
        ondelete="CASCADE",
    )


def downgrade() -> None:
    op.drop_constraint(
        "fk_learning_path_steps_workspace_path",
        "learning_path_steps",
        type_="foreignkey",
    )
    op.drop_table("learning_paths")
    op.drop_constraint(
        "fk_recommendation_items_workspace_recommendation",
        "recommendation_items",
        type_="foreignkey",
    )
    op.drop_table("recommendations")
