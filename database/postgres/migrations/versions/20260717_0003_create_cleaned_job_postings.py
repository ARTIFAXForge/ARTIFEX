"""create cleaned job posting table

Revision ID: 20260717_0003
Revises: 20260713_0002
Create Date: 2026-07-17
"""

from collections.abc import Sequence

from alembic import op
import sqlalchemy as sa


revision: str = "20260717_0003"
down_revision: str | None = "20260713_0002"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "cleaned_job_postings",
        sa.Column("cleaned_posting_id", sa.String(), nullable=False),
        sa.Column("raw_posting_id", sa.String(), nullable=False),
        sa.Column("content_hash", sa.String(length=64), nullable=False),
        sa.Column("cleaning_result", sa.JSON(), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.ForeignKeyConstraint(
            ["raw_posting_id"],
            ["raw_job_postings.raw_posting_id"],
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("cleaned_posting_id"),
        sa.UniqueConstraint(
            "raw_posting_id", name="uq_cleaned_job_postings_raw_posting"
        ),
    )
    op.create_index(
        op.f("ix_cleaned_job_postings_content_hash"),
        "cleaned_job_postings",
        ["content_hash"],
        unique=False,
    )


def downgrade() -> None:
    op.drop_index(
        op.f("ix_cleaned_job_postings_content_hash"),
        table_name="cleaned_job_postings",
    )
    op.drop_table("cleaned_job_postings")
