"""add resume skill review mode

Revision ID: 20260805_0022
Revises: 20260805_0021
Create Date: 2026-08-05
"""

from collections.abc import Sequence

from alembic import op
import sqlalchemy as sa


revision: str = "20260805_0022"
down_revision: str | Sequence[str] | None = "20260805_0021"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "resume_parse_runs",
        sa.Column(
            "skill_review_mode",
            sa.String(length=20),
            server_default="manual",
            nullable=False,
        ),
    )
    op.create_check_constraint(
        "ck_resume_parse_runs_skill_review_mode",
        "resume_parse_runs",
        "skill_review_mode IN ('manual', 'skip')",
    )


def downgrade() -> None:
    op.drop_constraint(
        "ck_resume_parse_runs_skill_review_mode",
        "resume_parse_runs",
        type_="check",
    )
    op.drop_column("resume_parse_runs", "skill_review_mode")
