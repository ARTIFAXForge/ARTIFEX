"""Remove time budgets from candidate growth plans.

Revision ID: 20260827_0076
Revises: 20260826_0075
Create Date: 2026-08-27
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op


revision: str = "20260827_0076"
down_revision: str | Sequence[str] | None = "20260826_0075"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.drop_constraint(
        "ck_learning_path_steps_weeks",
        "learning_path_steps",
        type_="check",
    )
    op.drop_constraint(
        "ck_learning_paths_requested_weeks",
        "learning_paths",
        type_="check",
    )
    op.drop_constraint(
        "ck_learning_paths_total_weeks",
        "learning_paths",
        type_="check",
    )
    op.drop_constraint(
        "ck_learning_paths_weekly_hours",
        "learning_paths",
        type_="check",
    )

    op.drop_column("learning_path_steps", "estimated_weeks")
    op.drop_column("learning_path_steps", "weekly_hours")
    op.drop_column("learning_paths", "requested_time_budget_weeks")
    op.drop_column("learning_paths", "total_weeks")
    op.drop_column("learning_paths", "weekly_hours")


def downgrade() -> None:
    op.add_column(
        "learning_paths",
        sa.Column("requested_time_budget_weeks", sa.Integer(), nullable=True),
    )
    op.add_column(
        "learning_paths",
        sa.Column("total_weeks", sa.Integer(), nullable=True),
    )
    op.add_column(
        "learning_paths",
        sa.Column("weekly_hours", sa.Integer(), nullable=True),
    )
    op.add_column(
        "learning_path_steps",
        sa.Column("estimated_weeks", sa.Integer(), nullable=True),
    )
    op.add_column(
        "learning_path_steps",
        sa.Column("weekly_hours", sa.Integer(), nullable=True),
    )

    op.execute(
        sa.text(
            """
            UPDATE learning_paths
            SET total_weeks = 1,
                weekly_hours = 1
            """
        )
    )
    op.execute(
        sa.text(
            """
            UPDATE learning_path_steps
            SET estimated_weeks = 1,
                weekly_hours = 1
            """
        )
    )

    op.alter_column("learning_paths", "total_weeks", nullable=False)
    op.alter_column("learning_paths", "weekly_hours", nullable=False)
    op.alter_column("learning_path_steps", "estimated_weeks", nullable=False)
    op.alter_column("learning_path_steps", "weekly_hours", nullable=False)

    op.create_check_constraint(
        "ck_learning_paths_requested_weeks",
        "learning_paths",
        "requested_time_budget_weeks IS NULL OR requested_time_budget_weeks > 0",
    )
    op.create_check_constraint(
        "ck_learning_paths_total_weeks",
        "learning_paths",
        "total_weeks > 0",
    )
    op.create_check_constraint(
        "ck_learning_paths_weekly_hours",
        "learning_paths",
        "weekly_hours > 0",
    )
    op.create_check_constraint(
        "ck_learning_path_steps_weeks",
        "learning_path_steps",
        "estimated_weeks > 0",
    )
