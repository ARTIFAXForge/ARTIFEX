"""Add reversible, workspace-scoped matching-record archival."""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "20260825_0070"
down_revision: str | Sequence[str] | None = "20260825_0069_dashboard"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "match_results",
        sa.Column("archived_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.create_index(
        "ix_match_results_workspace_archived_created",
        "match_results",
        ["workspace_id", "archived_at", "created_at"],
    )


def downgrade() -> None:
    op.drop_index(
        "ix_match_results_workspace_archived_created", table_name="match_results"
    )
    op.drop_column("match_results", "archived_at")
