"""为新兴岗位候选补充分态能力（动态需求增长）信号字段

Revision ID: 20260824_0057
Revises: 20260822_0056
Create Date: 2026-08-24
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "20260824_0057"
down_revision = "20260822_0056"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "emerging_role_candidates",
        sa.Column("growing_share", sa.Numeric(5, 4), nullable=False, server_default="0"),
    )
    op.add_column(
        "emerging_role_candidates",
        sa.Column(
            "dynamic_evaluated_skills",
            sa.Integer(),
            nullable=False,
            server_default="0",
        ),
    )
    op.add_column(
        "emerging_role_candidates",
        sa.Column(
            "dynamic_sample_available",
            sa.Boolean(),
            nullable=False,
            server_default=sa.false(),
        ),
    )


def downgrade() -> None:
    op.drop_column("emerging_role_candidates", "dynamic_sample_available")
    op.drop_column("emerging_role_candidates", "dynamic_evaluated_skills")
    op.drop_column("emerging_role_candidates", "growing_share")