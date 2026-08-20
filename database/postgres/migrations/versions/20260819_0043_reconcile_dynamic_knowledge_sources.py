"""reconcile the phase-one dynamic knowledge source table"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op


revision: str = "20260819_0043"
down_revision: str | Sequence[str] | None = "20260819_0042"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    if inspector.has_table("knowledge_sources"):
        return

    op.create_table(
        "knowledge_sources",
        sa.Column("workspace_id", sa.String(), sa.ForeignKey("workspaces.workspace_id", ondelete="RESTRICT"), nullable=False),
        sa.Column("source_id", sa.String(100), primary_key=True),
        sa.Column("name", sa.String(200), nullable=False),
        sa.Column("domains", sa.JSON(), nullable=False),
        sa.Column("source_type", sa.String(50), nullable=False),
        sa.Column("trust_score", sa.Numeric(5, 4), nullable=False),
        sa.Column("knowledge_domains", sa.JSON(), nullable=False),
        sa.Column("status", sa.String(20), nullable=False, server_default="active"),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.UniqueConstraint("workspace_id", "source_id", name="uq_knowledge_sources_workspace_source"),
        sa.CheckConstraint("trust_score >= 0 AND trust_score <= 1", name="ck_knowledge_sources_trust_score"),
        sa.CheckConstraint("status IN ('active', 'inactive')", name="ck_knowledge_sources_status"),
    )


def downgrade() -> None:
    bind = op.get_bind()
    if sa.inspect(bind).has_table("knowledge_sources"):
        op.drop_table("knowledge_sources")
