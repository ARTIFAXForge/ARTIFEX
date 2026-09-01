"""Add durable idempotency receipts for Workspace creation.

Revision ID: 20260901_0087
Revises: 20260901_0086
Create Date: 2026-09-01
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "20260901_0087"
down_revision: str | Sequence[str] | None = "20260901_0086"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "workspace_creation_idempotency",
        sa.Column("idempotency_id", sa.String(), nullable=False),
        sa.Column("organization_id", sa.String(), nullable=False),
        sa.Column("created_by_user_id", sa.String(), nullable=False),
        sa.Column("idempotency_key", sa.String(length=200), nullable=False),
        sa.Column("request_digest", sa.String(length=64), nullable=False),
        sa.Column("workspace_id", sa.String(), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.ForeignKeyConstraint(
            ["organization_id"],
            ["organizations.organization_id"],
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["created_by_user_id"],
            ["users.user_id"],
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["workspace_id"],
            ["workspaces.workspace_id"],
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("idempotency_id"),
        sa.UniqueConstraint(
            "organization_id",
            "created_by_user_id",
            "idempotency_key",
            name="uq_workspace_creation_idempotency_request",
        ),
        sa.UniqueConstraint(
            "workspace_id",
            name="uq_workspace_creation_idempotency_workspace_id",
        ),
    )


def downgrade() -> None:
    op.drop_table("workspace_creation_idempotency")
