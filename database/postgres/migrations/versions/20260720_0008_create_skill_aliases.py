"""create skill aliases

Revision ID: 20260720_0008
Revises: 20260719_0007
Create Date: 2026-07-20
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op


revision: str = "20260720_0008"
down_revision: str | Sequence[str] | None = "20260719_0007"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "skill_aliases",
        sa.Column("alias_id", sa.BigInteger(), autoincrement=True, nullable=False),
        sa.Column("skill_id", sa.String(), nullable=False),
        sa.Column("alias", sa.String(length=200), nullable=False),
        sa.Column("normalized_alias", sa.String(length=200), nullable=False),
        sa.Column("source", sa.String(length=50), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.ForeignKeyConstraint(
            ["skill_id"],
            ["skills.skill_id"],
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("alias_id"),
        sa.UniqueConstraint(
            "normalized_alias",
            name="uq_skill_aliases_normalized_alias",
        ),
    )
    op.create_index(
        "ix_skill_aliases_skill_id",
        "skill_aliases",
        ["skill_id"],
    )


def downgrade() -> None:
    op.drop_index("ix_skill_aliases_skill_id", table_name="skill_aliases")
    op.drop_table("skill_aliases")
