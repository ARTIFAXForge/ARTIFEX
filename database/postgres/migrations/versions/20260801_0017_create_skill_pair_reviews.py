"""create skill pair review cache

Revision ID: 20260801_0017
Revises: 20260730_0016
Create Date: 2026-08-01
"""

from collections.abc import Sequence

from alembic import op
import sqlalchemy as sa


revision: str = "20260801_0017"
down_revision: str | Sequence[str] | None = "20260730_0016"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "skill_pair_reviews",
        sa.Column(
            "review_id",
            sa.BigInteger(),
            autoincrement=True,
            nullable=False,
        ),
        sa.Column("input_fingerprint", sa.String(length=64), nullable=False),
        sa.Column("policy_fingerprint", sa.String(length=64), nullable=False),
        sa.Column("left_skill_id", sa.String(), nullable=False),
        sa.Column("right_skill_id", sa.String(), nullable=False),
        sa.Column("reported_relation", sa.String(length=20), nullable=False),
        sa.Column("applied_relation", sa.String(length=20), nullable=False),
        sa.Column(
            "confidence",
            sa.Numeric(precision=5, scale=4),
            nullable=False,
        ),
        sa.Column("reason_code", sa.String(length=100), nullable=False),
        sa.Column("rationale", sa.Text(), nullable=False),
        sa.Column("model_name", sa.String(length=200), nullable=False),
        sa.Column("prompt_version", sa.String(length=100), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("now()"),
        ),
        sa.CheckConstraint(
            "reported_relation IN ('EXACT', 'RELATED', 'DIFFERENT', 'ABSTAIN')",
            name="ck_skill_pair_reviews_reported_relation",
        ),
        sa.CheckConstraint(
            "applied_relation IN ('EXACT', 'RELATED', 'DIFFERENT', 'ABSTAIN')",
            name="ck_skill_pair_reviews_applied_relation",
        ),
        sa.CheckConstraint(
            "confidence >= 0 AND confidence <= 1",
            name="ck_skill_pair_reviews_confidence",
        ),
        sa.PrimaryKeyConstraint("review_id"),
        sa.UniqueConstraint(
            "input_fingerprint",
            "policy_fingerprint",
            name="uq_skill_pair_reviews_input_policy_fingerprint",
        ),
    )


def downgrade() -> None:
    op.drop_table("skill_pair_reviews")
