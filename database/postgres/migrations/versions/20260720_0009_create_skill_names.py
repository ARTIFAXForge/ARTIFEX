"""create skill names registry

Revision ID: 20260720_0009
Revises: 20260720_0008
Create Date: 2026-07-20
"""

from collections.abc import Sequence

from alembic import op
import sqlalchemy as sa


revision: str = "20260720_0009"
down_revision: str | None = "20260720_0008"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "skill_names",
        sa.Column("normalized_name", sa.String(length=200), nullable=False),
        sa.Column("skill_id", sa.String(), nullable=False),
        sa.Column("display_name", sa.String(length=200), nullable=False),
        sa.Column("name_type", sa.String(length=20), nullable=False),
        sa.Column("source", sa.String(length=50), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint(
            "name_type IN ('canonical', 'alias')",
            name="ck_skill_names_name_type",
        ),
        sa.ForeignKeyConstraint(
            ["skill_id"],
            ["skills.skill_id"],
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("normalized_name"),
    )
    op.create_index("ix_skill_names_skill_id", "skill_names", ["skill_id"])

    op.execute(
        """
        INSERT INTO skill_names (
            normalized_name,
            skill_id,
            display_name,
            name_type,
            source
        )
        SELECT normalized_name, skill_id, name, 'canonical', 'migration'
        FROM skills
        """
    )
    op.execute(
        """
        INSERT INTO skill_names (
            normalized_name,
            skill_id,
            display_name,
            name_type,
            source
        )
        SELECT normalized_alias, skill_id, alias, 'alias', 'migration'
        FROM skill_aliases
        WHERE NOT EXISTS (
            SELECT 1
            FROM skill_names
            WHERE skill_names.normalized_name = skill_aliases.normalized_alias
              AND skill_names.skill_id = skill_aliases.skill_id
        )
        """
    )


def downgrade() -> None:
    op.drop_index("ix_skill_names_skill_id", table_name="skill_names")
    op.drop_table("skill_names")
