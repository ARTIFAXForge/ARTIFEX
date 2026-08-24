"""reconcile extraction run history cleanup schema

Revision ID: 20260824_0065
Revises: 20260824_0064
Create Date: 2026-08-24

Some development databases may already contain this DDL from an earlier
working copy of revision 0064. Keep the upgrade idempotent so both states
converge safely while revision 0065 remains the owner of this schema change.
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "20260824_0065"
down_revision: str | None = "20260824_0064"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def _has_column(table_name: str, column_name: str) -> bool:
    inspector = sa.inspect(op.get_bind())
    return any(
        column["name"] == column_name
        for column in inspector.get_columns(table_name)
    )


def _has_index(table_name: str, index_name: str) -> bool:
    inspector = sa.inspect(op.get_bind())
    return any(
        index["name"] == index_name
        for index in inspector.get_indexes(table_name)
    )


def upgrade() -> None:
    if not _has_column("extraction_runs", "deleted_at"):
        op.add_column(
            "extraction_runs",
            sa.Column("deleted_at", sa.DateTime(timezone=True), nullable=True),
        )
    if not _has_index("extraction_runs", "ix_extraction_runs_visible_created_at"):
        op.create_index(
            "ix_extraction_runs_visible_created_at",
            "extraction_runs",
            ["workspace_id", "created_at", "extraction_id"],
            postgresql_where=sa.text("deleted_at IS NULL"),
        )


def downgrade() -> None:
    if _has_index("extraction_runs", "ix_extraction_runs_visible_created_at"):
        op.drop_index(
            "ix_extraction_runs_visible_created_at",
            table_name="extraction_runs",
        )
    if _has_column("extraction_runs", "deleted_at"):
        op.drop_column("extraction_runs", "deleted_at")
