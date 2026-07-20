"""create job version source responsibility scenario tables

Revision ID: 20260720_0007
Revises: 20260719_0006
Create Date: 2026-07-20
"""

from collections.abc import Sequence

from alembic import op
import sqlalchemy as sa


revision: str = "20260720_0007"
down_revision: str | None = "20260719_0006"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "job_version_sources",
        sa.Column("job_version_id", sa.String(), nullable=False),
        sa.Column("raw_posting_id", sa.String(), nullable=False),
        sa.Column(
            "contribution_weight",
            sa.Numeric(precision=5, scale=4),
            nullable=True,
        ),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint(
            "contribution_weight IS NULL OR "
            "(contribution_weight >= 0 AND contribution_weight <= 1)",
            name="ck_job_version_sources_contribution_weight",
        ),
        sa.ForeignKeyConstraint(
            ["job_version_id"],
            ["job_versions.job_version_id"],
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["raw_posting_id"],
            ["raw_job_postings.raw_posting_id"],
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("job_version_id", "raw_posting_id"),
    )
    op.create_index(
        "ix_job_version_sources_raw_posting_id",
        "job_version_sources",
        ["raw_posting_id"],
    )

    op.create_table(
        "job_responsibilities",
        sa.Column("responsibility_id", sa.String(), nullable=False),
        sa.Column("job_version_id", sa.String(), nullable=False),
        sa.Column("content", sa.Text(), nullable=False),
        sa.Column("sort_order", sa.Integer(), nullable=False),
        sa.Column("confidence", sa.Numeric(precision=5, scale=4), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint(
            "confidence >= 0 AND confidence <= 1",
            name="ck_job_responsibilities_confidence",
        ),
        sa.CheckConstraint(
            "sort_order >= 0",
            name="ck_job_responsibilities_sort_order",
        ),
        sa.ForeignKeyConstraint(
            ["job_version_id"],
            ["job_versions.job_version_id"],
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("responsibility_id"),
    )
    op.create_index(
        "ix_job_responsibilities_job_version_sort_order",
        "job_responsibilities",
        ["job_version_id", "sort_order"],
    )

    op.create_table(
        "job_scenarios",
        sa.Column("scenario_id", sa.String(), nullable=False),
        sa.Column("job_version_id", sa.String(), nullable=False),
        sa.Column("content", sa.Text(), nullable=False),
        sa.Column("sort_order", sa.Integer(), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint(
            "sort_order >= 0",
            name="ck_job_scenarios_sort_order",
        ),
        sa.ForeignKeyConstraint(
            ["job_version_id"],
            ["job_versions.job_version_id"],
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("scenario_id"),
    )
    op.create_index(
        "ix_job_scenarios_job_version_sort_order",
        "job_scenarios",
        ["job_version_id", "sort_order"],
    )


def downgrade() -> None:
    op.drop_index(
        "ix_job_scenarios_job_version_sort_order",
        table_name="job_scenarios",
    )
    op.drop_table("job_scenarios")