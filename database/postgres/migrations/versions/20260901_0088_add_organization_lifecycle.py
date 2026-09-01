"""Add Organization lifecycle, creation idempotency, and audit storage.

Revision ID: 20260901_0088
Revises: 20260901_0087
Create Date: 2026-09-01
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "20260901_0088"
down_revision: str | Sequence[str] | None = "20260901_0087"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "organizations",
        sa.Column("deleted_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.create_index(
        "ix_organizations_deleted_at",
        "organizations",
        ["deleted_at"],
        unique=False,
    )

    op.create_table(
        "organization_creation_idempotency",
        sa.Column("idempotency_id", sa.String(), nullable=False),
        sa.Column("created_by_user_id", sa.String(), nullable=False),
        sa.Column("idempotency_key", sa.String(length=200), nullable=False),
        sa.Column("request_digest", sa.String(length=64), nullable=False),
        sa.Column("organization_id", sa.String(), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.ForeignKeyConstraint(
            ["created_by_user_id"],
            ["users.user_id"],
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["organization_id"],
            ["organizations.organization_id"],
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("idempotency_id"),
        sa.UniqueConstraint(
            "created_by_user_id",
            "idempotency_key",
            name="uq_organization_creation_idempotency_request",
        ),
        sa.UniqueConstraint(
            "organization_id",
            name="uq_organization_creation_idempotency_organization_id",
        ),
    )

    op.create_table(
        "organization_audit_logs",
        sa.Column("audit_id", sa.String(), nullable=False),
        sa.Column("organization_id", sa.String(), nullable=False),
        sa.Column("actor_id", sa.String(), nullable=True),
        sa.Column("action", sa.String(length=100), nullable=False),
        sa.Column("before_data", postgresql.JSONB(astext_type=sa.Text()), nullable=True),
        sa.Column("after_data", postgresql.JSONB(astext_type=sa.Text()), nullable=True),
        sa.Column("request_id", sa.String(length=100), nullable=True),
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
            ["actor_id"],
            ["users.user_id"],
            ondelete="SET NULL",
        ),
        sa.PrimaryKeyConstraint("audit_id"),
    )
    op.create_index(
        "ix_organization_audit_logs_actor_id",
        "organization_audit_logs",
        ["actor_id"],
        unique=False,
    )
    op.create_index(
        "ix_organization_audit_logs_organization_created",
        "organization_audit_logs",
        ["organization_id", "created_at"],
        unique=False,
    )


def downgrade() -> None:
    op.drop_index(
        "ix_organization_audit_logs_organization_created",
        table_name="organization_audit_logs",
    )
    op.drop_index(
        "ix_organization_audit_logs_actor_id",
        table_name="organization_audit_logs",
    )
    op.drop_table("organization_audit_logs")
    op.drop_table("organization_creation_idempotency")
    op.drop_index("ix_organizations_deleted_at", table_name="organizations")
    op.drop_column("organizations", "deleted_at")
