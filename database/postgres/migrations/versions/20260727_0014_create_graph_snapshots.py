"""create graph_snapshots table

Revision ID: 20260727_0014
Revises: 20260724_0013
Create Date: 2026-07-27
"""

from collections.abc import Sequence

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql


revision: str = "20260727_0014"
down_revision: str | Sequence[str] | None = "20260724_0013"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "graph_snapshots",
        sa.Column("snapshot_id", sa.String(), nullable=False),
        sa.Column("label", sa.String(length=200), nullable=True),
        sa.Column("job_count", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("skill_count", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("field_count", sa.Integer(), nullable=False, server_default="0"),
        sa.Column(
            "evidence_count",
            sa.Integer(),
            nullable=False,
            server_default="0",
        ),
        sa.Column("source_count", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("edge_count", sa.Integer(), nullable=False, server_default="0"),
        sa.Column(
            "payload",
            postgresql.JSONB(astext_type=sa.Text()),
            nullable=False,
        ),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("now()"),
        ),
        sa.Column(
            "rebuild_started_at",
            sa.DateTime(timezone=True),
            nullable=True,
        ),
        sa.Column(
            "rebuild_completed_at",
            sa.DateTime(timezone=True),
            nullable=True,
        ),
        sa.Column(
            "status",
            sa.String(length=20),
            nullable=False,
            server_default=sa.text("'ready'"),
        ),
        sa.CheckConstraint(
            "status IN ('ready', 'building', 'failed')",
            name="ck_graph_snapshots_status",
        ),
        sa.CheckConstraint(
            "job_count >= 0",
            name="ck_graph_snapshots_job_count",
        ),
        sa.CheckConstraint(
            "skill_count >= 0",
            name="ck_graph_snapshots_skill_count",
        ),
        sa.CheckConstraint(
            "field_count >= 0",
            name="ck_graph_snapshots_field_count",
        ),
        sa.CheckConstraint(
            "evidence_count >= 0",
            name="ck_graph_snapshots_evidence_count",
        ),
        sa.CheckConstraint(
            "source_count >= 0",
            name="ck_graph_snapshots_source_count",
        ),
        sa.CheckConstraint(
            "edge_count >= 0",
            name="ck_graph_snapshots_edge_count",
        ),
        sa.PrimaryKeyConstraint("snapshot_id"),
    )
    op.create_index(
        "ix_graph_snapshots_created_at",
        "graph_snapshots",
        ["created_at"],
        postgresql_using="btree",
    )


def downgrade() -> None:
    op.drop_index("ix_graph_snapshots_created_at", table_name="graph_snapshots")
    op.drop_table("graph_snapshots")
