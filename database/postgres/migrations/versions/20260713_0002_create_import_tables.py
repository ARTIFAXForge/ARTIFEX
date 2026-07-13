"""create import task and raw job posting tables

Revision ID: 20260713_0002
Revises: 20260713_0001
Create Date: 2026-07-13
"""
from collections.abc import Sequence

from alembic import op
import sqlalchemy as sa


revision: str = "20260713_0002"
down_revision: str | None = "20260713_0001"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "import_tasks",
        sa.Column("task_id", sa.String(), nullable=False),
        sa.Column("source_id", sa.String(), nullable=False),
        sa.Column("status", sa.String(length=20), nullable=False),
        sa.Column("accepted_count", sa.Integer(), nullable=False),
        sa.Column("rejected_count", sa.Integer(), nullable=False),
        sa.Column("processed_count", sa.Integer(), nullable=False),
        sa.Column("failed_count", sa.Integer(), nullable=False),
        sa.Column("progress", sa.Numeric(precision=5, scale=4), nullable=False),
        sa.Column("message", sa.Text(), nullable=True),
        sa.Column("started_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("finished_at", sa.DateTime(timezone=True), nullable=True),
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
            "accepted_count >= 0 AND rejected_count >= 0 "
            "AND processed_count >= 0 AND failed_count >= 0",
            name="ck_import_tasks_counts",
        ),
        sa.CheckConstraint(
            "progress >= 0 AND progress <= 1", name="ck_import_tasks_progress"
        ),
        sa.CheckConstraint(
            "status IN ('pending', 'running', 'succeeded', 'failed', 'cancelled')",
            name="ck_import_tasks_status",
        ),
        sa.ForeignKeyConstraint(
            ["source_id"], ["data_sources.source_id"], ondelete="RESTRICT"
        ),
        sa.PrimaryKeyConstraint("task_id"),
    )
    op.create_index(
        op.f("ix_import_tasks_source_id"), "import_tasks", ["source_id"], unique=False
    )

    op.create_table(
        "raw_job_postings",
        sa.Column("raw_posting_id", sa.String(), nullable=False),
        sa.Column("source_id", sa.String(), nullable=False),
        sa.Column("external_id", sa.Text(), nullable=False),
        sa.Column("title", sa.String(length=300), nullable=False),
        sa.Column("company", sa.String(length=300), nullable=True),
        sa.Column("location", sa.String(length=200), nullable=True),
        sa.Column("raw_text", sa.Text(), nullable=False),
        sa.Column("source_url", sa.Text(), nullable=True),
        sa.Column("content_hash", sa.String(length=64), nullable=False),
        sa.Column("published_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column(
            "collected_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column("processing_status", sa.String(length=30), nullable=False),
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
            ["source_id"], ["data_sources.source_id"], ondelete="RESTRICT"
        ),
        sa.PrimaryKeyConstraint("raw_posting_id"),
        sa.UniqueConstraint(
            "source_id", "external_id", name="uq_raw_job_postings_source_external"
        ),
    )
    op.create_index(
        op.f("ix_raw_job_postings_content_hash"),
        "raw_job_postings",
        ["content_hash"],
        unique=False,
    )
    op.create_index(
        op.f("ix_raw_job_postings_source_id"),
        "raw_job_postings",
        ["source_id"],
        unique=False,
    )

    op.create_table(
        "import_task_items",
        sa.Column("item_id", sa.BigInteger(), autoincrement=True, nullable=False),
        sa.Column("task_id", sa.String(), nullable=False),
        sa.Column("raw_posting_id", sa.String(), nullable=True),
        sa.Column("external_id", sa.Text(), nullable=False),
        sa.Column("status", sa.String(length=20), nullable=False),
        sa.Column("error_code", sa.String(length=100), nullable=True),
        sa.Column("error_message", sa.Text(), nullable=True),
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
            ondelete="SET NULL",
        ),
        sa.ForeignKeyConstraint(
            ["task_id"], ["import_tasks.task_id"], ondelete="CASCADE"
        ),
        sa.PrimaryKeyConstraint("item_id"),
        sa.UniqueConstraint(
            "task_id", "external_id", name="uq_import_task_items_task_external"
        ),
    )
    op.create_index(
        op.f("ix_import_task_items_raw_posting_id"),
        "import_task_items",
        ["raw_posting_id"],
        unique=False,
    )
    op.create_index(
        op.f("ix_import_task_items_task_id"),
        "import_task_items",
        ["task_id"],
        unique=False,
    )


def downgrade() -> None:
    op.drop_index(op.f("ix_import_task_items_task_id"), table_name="import_task_items")
    op.drop_index(
        op.f("ix_import_task_items_raw_posting_id"), table_name="import_task_items"
    )
    op.drop_table("import_task_items")
    op.drop_index(op.f("ix_raw_job_postings_source_id"), table_name="raw_job_postings")
    op.drop_index(
        op.f("ix_raw_job_postings_content_hash"), table_name="raw_job_postings"
    )
    op.drop_table("raw_job_postings")
    op.drop_index(op.f("ix_import_tasks_source_id"), table_name="import_tasks")
    op.drop_table("import_tasks")
