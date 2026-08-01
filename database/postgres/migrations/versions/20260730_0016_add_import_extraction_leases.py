"""add explicit import extraction leases

Revision ID: 20260730_0016
Revises: 20260730_0015
Create Date: 2026-07-30
"""

from collections.abc import Sequence

from alembic import op
import sqlalchemy as sa


revision: str = "20260730_0016"
down_revision: str | Sequence[str] | None = "20260730_0015"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "import_tasks",
        sa.Column("locked_by", sa.String(length=200), nullable=True),
    )
    op.add_column(
        "import_tasks",
        sa.Column("locked_until", sa.DateTime(timezone=True), nullable=True),
    )
    op.add_column(
        "import_tasks",
        sa.Column(
            "attempt_count",
            sa.Integer(),
            server_default=sa.text("0"),
            nullable=False,
        ),
    )
    op.create_check_constraint(
        "ck_import_tasks_attempt_count",
        "import_tasks",
        "attempt_count >= 0",
    )
    op.create_check_constraint(
        "ck_import_tasks_lease_pair",
        "import_tasks",
        "(locked_by IS NULL) = (locked_until IS NULL)",
    )
    op.create_index(
        "ix_import_tasks_status_locked_until_created_at",
        "import_tasks",
        ["status", "locked_until", "created_at"],
    )

    op.add_column(
        "import_task_items",
        sa.Column("locked_by", sa.String(length=200), nullable=True),
    )
    op.add_column(
        "import_task_items",
        sa.Column("locked_until", sa.DateTime(timezone=True), nullable=True),
    )
    op.add_column(
        "import_task_items",
        sa.Column(
            "attempt_count",
            sa.Integer(),
            server_default=sa.text("0"),
            nullable=False,
        ),
    )
    op.add_column(
        "import_task_items",
        sa.Column("started_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.add_column(
        "import_task_items",
        sa.Column("finished_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.create_check_constraint(
        "ck_import_task_items_attempt_count",
        "import_task_items",
        "attempt_count >= 0",
    )
    op.create_check_constraint(
        "ck_import_task_items_lease_pair",
        "import_task_items",
        "(locked_by IS NULL) = (locked_until IS NULL)",
    )
    op.drop_index(
        "ix_import_task_items_task_status_updated_at",
        table_name="import_task_items",
    )
    op.create_index(
        "ix_import_task_items_task_status_locked_until",
        "import_task_items",
        ["task_id", "status", "locked_until", "item_id"],
    )


def downgrade() -> None:
    op.drop_index(
        "ix_import_task_items_task_status_locked_until",
        table_name="import_task_items",
    )
    op.create_index(
        "ix_import_task_items_task_status_updated_at",
        "import_task_items",
        ["task_id", "status", "updated_at"],
    )
    op.drop_constraint(
        "ck_import_task_items_lease_pair",
        "import_task_items",
        type_="check",
    )
    op.drop_constraint(
        "ck_import_task_items_attempt_count",
        "import_task_items",
        type_="check",
    )
    op.drop_column("import_task_items", "finished_at")
    op.drop_column("import_task_items", "started_at")
    op.drop_column("import_task_items", "attempt_count")
    op.drop_column("import_task_items", "locked_until")
    op.drop_column("import_task_items", "locked_by")

    op.drop_index(
        "ix_import_tasks_status_locked_until_created_at",
        table_name="import_tasks",
    )
    op.drop_constraint(
        "ck_import_tasks_lease_pair",
        "import_tasks",
        type_="check",
    )
    op.drop_constraint(
        "ck_import_tasks_attempt_count",
        "import_tasks",
        type_="check",
    )
    op.drop_column("import_tasks", "attempt_count")
    op.drop_column("import_tasks", "locked_until")
    op.drop_column("import_tasks", "locked_by")
