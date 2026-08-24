"""soft delete run histories and repair pending discovery review state

Revision ID: 20260824_0064
Revises: 20260824_0063
Create Date: 2026-08-24
"""

from collections.abc import Sequence

from alembic import op
import sqlalchemy as sa


revision: str = "20260824_0064"
down_revision: str | None = "20260824_0063"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "import_tasks",
        sa.Column("deleted_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.create_index(
        "ix_import_tasks_visible_created_at",
        "import_tasks",
        ["created_at", "task_id"],
        postgresql_where=sa.text("deleted_at IS NULL"),
    )
    op.execute(
        sa.text(
            """
            UPDATE import_tasks
            SET status = 'pending',
                progress = 0,
                finished_at = NULL,
                locked_by = NULL,
                locked_until = NULL,
                message = '岗位发现批次等待人工选择；默认不会导入',
                updated_at = NOW()
            WHERE origin = 'discovery'
              AND review_status = 'pending'
              AND status = 'succeeded'
              AND accepted_count = 0
              AND rejected_count = 0
              AND processed_count = 0
              AND failed_count = 0
              AND reviewed_at IS NULL
              AND reviewed_by_actor_id IS NULL
            """
        )
    )


def downgrade() -> None:
    op.drop_index(
        "ix_import_tasks_visible_created_at",
        table_name="import_tasks",
    )
    op.drop_column("import_tasks", "deleted_at")
