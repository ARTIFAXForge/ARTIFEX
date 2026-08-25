"""Persist rich evidence-grounded recommendation and learning-plan details."""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql


revision: str = "20260825_0071"
down_revision: str | Sequence[str] | None = "20260825_0070"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def _planning_column(name: str) -> sa.Column[dict]:
    return sa.Column(
        name,
        postgresql.JSONB(astext_type=sa.Text()),
        nullable=False,
        server_default=sa.text("'{}'::jsonb"),
    )


def upgrade() -> None:
    op.add_column("recommendations", _planning_column("planning_metadata"))
    op.add_column("recommendation_items", _planning_column("planning_details"))
    op.add_column("learning_paths", _planning_column("planning_metadata"))
    op.add_column("learning_path_steps", _planning_column("planning_details"))


def downgrade() -> None:
    op.drop_column("learning_path_steps", "planning_details")
    op.drop_column("learning_paths", "planning_metadata")
    op.drop_column("recommendation_items", "planning_details")
    op.drop_column("recommendations", "planning_metadata")
