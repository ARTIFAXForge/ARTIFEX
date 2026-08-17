"""widen persisted Agent authorization snapshot revisions

Revision ID: 20260816_0034
Revises: 20260816_0033
Create Date: 2026-08-16

Authorization snapshot revisions are derived from UTC timestamps in
microseconds.  Those values are larger than PostgreSQL's 32-bit INTEGER
range, so the action-plane lineage column must use BIGINT.
"""

from collections.abc import Sequence

from alembic import op
import sqlalchemy as sa


revision: str = "20260816_0034"
down_revision: str | Sequence[str] | None = "20260816_0033"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.alter_column(
        "agent_tool_invocations",
        "authorization_snapshot_revision",
        existing_type=sa.Integer(),
        type_=sa.BigInteger(),
        existing_nullable=False,
    )


def downgrade() -> None:
    op.alter_column(
        "agent_tool_invocations",
        "authorization_snapshot_revision",
        existing_type=sa.BigInteger(),
        type_=sa.Integer(),
        existing_nullable=False,
    )
