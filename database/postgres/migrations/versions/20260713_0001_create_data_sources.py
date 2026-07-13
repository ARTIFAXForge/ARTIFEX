"""create data_sources table

Revision ID: 20260713_0001
Revises:
Create Date: 2026-07-13
"""
from collections.abc import Sequence

from alembic import op
import sqlalchemy as sa


revision: str = "20260713_0001"
down_revision: str | None = None
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "data_sources",
        sa.Column("source_id", sa.String(), nullable=False),
        sa.Column("name", sa.String(length=200), nullable=False),
        sa.Column("source_type", sa.String(length=50), nullable=False),
        sa.Column("base_url", sa.Text(), nullable=True),
        sa.Column("license", sa.String(length=100), nullable=True),
        sa.Column("trust_level", sa.String(length=20), nullable=False),
        sa.Column("description", sa.Text(), nullable=True),
        sa.Column("status", sa.String(length=20), nullable=False),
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
        sa.CheckConstraint(
            "source_type IN ('job_board', 'company_site', 'public_dataset', "
            "'industry_report', 'technical_community', 'manual', 'resume_sample')",
            name="ck_data_sources_source_type",
        ),
        sa.CheckConstraint(
            "status IN ('active', 'inactive')",
            name="ck_data_sources_status",
        ),
        sa.CheckConstraint(
            "trust_level IN ('low', 'medium', 'high')",
            name="ck_data_sources_trust_level",
        ),
        sa.PrimaryKeyConstraint("source_id"),
        sa.UniqueConstraint("name", "source_type", name="uq_data_sources_name_type"),
    )
    op.create_index(
        op.f("ix_data_sources_source_type"),
        "data_sources",
        ["source_type"],
        unique=False,
    )


def downgrade() -> None:
    op.drop_index(op.f("ix_data_sources_source_type"), table_name="data_sources")
    op.drop_table("data_sources")
