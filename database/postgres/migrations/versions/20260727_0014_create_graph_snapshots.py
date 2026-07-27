"""create graph snapshots

Revision ID: 20260727_0014
Revises: 20260724_0013
Create Date: 2026-07-27
"""

from collections.abc import Sequence

from alembic import op
from sqlalchemy.dialects import postgresql
import sqlalchemy as sa


revision: str = "20260727_0014"
down_revision: str | Sequence[str] | None = "20260724_0013"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "graph_snapshots",
        sa.Column("snapshot_id", sa.String(), nullable=False),
        sa.Column("field", sa.String(length=64), nullable=False),
        sa.Column(
            "source_ids",
            postgresql.JSONB(astext_type=sa.Text()),
            nullable=False,
        ),
        sa.Column(
            "include_statuses",
            postgresql.JSONB(astext_type=sa.Text()),
            nullable=False,
        ),
        sa.Column("snapshot_note", sa.Text(), nullable=True),
        sa.Column(
            "graph_data",
            postgresql.JSONB(astext_type=sa.Text()),
            nullable=False,
        ),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint(
            "snapshot_id LIKE 'snapshot_%'",
            name="ck_graph_snapshots_id",
        ),
        sa.CheckConstraint(
            "field ~ '^[a-z][a-z0-9_]*$'",
            name="ck_graph_snapshots_field",
        ),
        sa.ForeignKeyConstraint(
            ["field"],
            ["occupation_fields.code"],
            name="fk_graph_snapshots_field",
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("snapshot_id"),
    )
    op.create_index(
        "ix_graph_snapshots_field_created_at",
        "graph_snapshots",
        ["field", "created_at"],
        unique=False,
    )


def downgrade() -> None:
    op.drop_index(
        "ix_graph_snapshots_field_created_at",
        table_name="graph_snapshots",
    )
    op.drop_table("graph_snapshots")
