"""Add durable Agent workbench preferences and notification inbox.

Revision ID: 20260901_0090
Revises: 20260901_0089
Create Date: 2026-09-01
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql


revision: str = "20260901_0090"
down_revision: str | Sequence[str] | None = "20260901_0089"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "agent_workbench_preferences",
        sa.Column("preference_id", sa.String(length=64), nullable=False),
        sa.Column("actor_type", sa.String(length=30), nullable=False),
        sa.Column("actor_id", sa.String(length=200), nullable=False),
        sa.Column("revision", sa.Integer(), server_default=sa.text("1"), nullable=False),
        sa.Column(
            "default_budget",
            postgresql.JSONB(astext_type=sa.Text()),
            server_default=sa.text("'{}'::jsonb"),
            nullable=False,
        ),
        sa.Column(
            "notifications",
            postgresql.JSONB(astext_type=sa.Text()),
            server_default=sa.text("'{}'::jsonb"),
            nullable=False,
        ),
        sa.Column(
            "history_enabled",
            sa.Boolean(),
            server_default=sa.text("true"),
            nullable=False,
        ),
        sa.Column(
            "history_retention_days",
            sa.Integer(),
            server_default=sa.text("90"),
            nullable=False,
        ),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.now(),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.now(),
            nullable=False,
        ),
        sa.Column("workspace_id", sa.String(), nullable=False),
        sa.CheckConstraint(
            "revision >= 1",
            name="ck_agent_workbench_preferences_revision",
        ),
        sa.CheckConstraint(
            "history_retention_days >= 1 AND history_retention_days <= 365",
            name="ck_agent_workbench_preferences_history_retention",
        ),
        sa.ForeignKeyConstraint(
            ["workspace_id"],
            ["workspaces.workspace_id"],
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("preference_id"),
        sa.UniqueConstraint(
            "workspace_id",
            "actor_type",
            "actor_id",
            name="uq_agent_workbench_preferences_actor",
        ),
    )
    op.create_index(
        "ix_agent_workbench_preferences_workspace_id",
        "agent_workbench_preferences",
        ["workspace_id"],
    )

    op.create_table(
        "agent_notifications",
        sa.Column("notification_id", sa.String(length=64), nullable=False),
        sa.Column("run_id", sa.String(length=64), nullable=False),
        sa.Column("session_id", sa.String(length=64), nullable=False),
        sa.Column("actor_type", sa.String(length=30), nullable=False),
        sa.Column("actor_id", sa.String(length=200), nullable=False),
        sa.Column("kind", sa.String(length=30), nullable=False),
        sa.Column("source_event_sequence", sa.Integer(), nullable=False),
        sa.Column("title", sa.String(length=200), nullable=False),
        sa.Column("body", sa.Text(), nullable=False),
        sa.Column("read_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column(
            "delivery_attempt_count",
            sa.Integer(),
            server_default=sa.text("0"),
            nullable=False,
        ),
        sa.Column("delivery_locked_by", sa.String(length=200), nullable=True),
        sa.Column("delivery_locked_until", sa.DateTime(timezone=True), nullable=True),
        sa.Column(
            "delivery_next_attempt_at", sa.DateTime(timezone=True), nullable=True
        ),
        sa.Column("web_push_delivered_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("email_delivered_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("delivery_completed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("delivery_last_error", sa.Text(), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.now(),
            nullable=False,
        ),
        sa.Column("workspace_id", sa.String(), nullable=False),
        sa.CheckConstraint(
            "kind IN ('waiting_input', 'waiting_approval', 'completed', 'failed')",
            name="ck_agent_notifications_kind",
        ),
        sa.CheckConstraint(
            "source_event_sequence > 0",
            name="ck_agent_notifications_source_event_sequence",
        ),
        sa.ForeignKeyConstraint(
            ["workspace_id", "run_id", "session_id"],
            ["agent_runs.workspace_id", "agent_runs.run_id", "agent_runs.session_id"],
            name="fk_agent_notifications_workspace_run_session",
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["workspace_id"],
            ["workspaces.workspace_id"],
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("notification_id"),
        sa.UniqueConstraint(
            "workspace_id",
            "run_id",
            "source_event_sequence",
            "kind",
            name="uq_agent_notifications_run_event_kind",
        ),
    )
    op.create_index(
        "ix_agent_notifications_workspace_id",
        "agent_notifications",
        ["workspace_id"],
    )
    op.create_index(
        "ix_agent_notifications_actor_created",
        "agent_notifications",
        ["workspace_id", "actor_type", "actor_id", "created_at", "notification_id"],
    )
    op.create_index(
        "ix_agent_notifications_actor_unread",
        "agent_notifications",
        ["workspace_id", "actor_type", "actor_id", "read_at"],
        postgresql_where=sa.text("read_at IS NULL"),
    )
    op.create_index(
        "ix_agent_notifications_delivery_due",
        "agent_notifications",
        ["delivery_completed_at", "delivery_next_attempt_at", "created_at"],
        postgresql_where=sa.text("delivery_completed_at IS NULL"),
    )

    op.create_table(
        "agent_push_subscriptions",
        sa.Column("subscription_id", sa.String(length=64), nullable=False),
        sa.Column("actor_type", sa.String(length=30), nullable=False),
        sa.Column("actor_id", sa.String(length=200), nullable=False),
        sa.Column("endpoint", sa.Text(), nullable=False),
        sa.Column("endpoint_hash", sa.String(length=64), nullable=False),
        sa.Column("p256dh", sa.Text(), nullable=False),
        sa.Column("auth", sa.Text(), nullable=False),
        sa.Column("user_agent", sa.String(length=500), nullable=True),
        sa.Column("last_success_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("last_failure_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("disabled_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.now(),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.now(),
            nullable=False,
        ),
        sa.Column("workspace_id", sa.String(), nullable=False),
        sa.ForeignKeyConstraint(
            ["workspace_id"],
            ["workspaces.workspace_id"],
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("subscription_id"),
        sa.UniqueConstraint(
            "workspace_id",
            "actor_type",
            "actor_id",
            "endpoint_hash",
            name="uq_agent_push_subscriptions_actor_endpoint",
        ),
    )
    op.create_index(
        "ix_agent_push_subscriptions_workspace_id",
        "agent_push_subscriptions",
        ["workspace_id"],
    )
    op.create_index(
        "ix_agent_push_subscriptions_actor_active",
        "agent_push_subscriptions",
        ["workspace_id", "actor_type", "actor_id", "disabled_at"],
    )


def downgrade() -> None:
    op.drop_index(
        "ix_agent_push_subscriptions_actor_active",
        table_name="agent_push_subscriptions",
    )
    op.drop_index(
        "ix_agent_push_subscriptions_workspace_id",
        table_name="agent_push_subscriptions",
    )
    op.drop_table("agent_push_subscriptions")
    op.drop_index(
        "ix_agent_notifications_delivery_due",
        table_name="agent_notifications",
        postgresql_where=sa.text("delivery_completed_at IS NULL"),
    )
    op.drop_index(
        "ix_agent_notifications_actor_unread",
        table_name="agent_notifications",
        postgresql_where=sa.text("read_at IS NULL"),
    )
    op.drop_index(
        "ix_agent_notifications_actor_created",
        table_name="agent_notifications",
    )
    op.drop_index("ix_agent_notifications_workspace_id", table_name="agent_notifications")
    op.drop_table("agent_notifications")
    op.drop_index(
        "ix_agent_workbench_preferences_workspace_id",
        table_name="agent_workbench_preferences",
    )
    op.drop_table("agent_workbench_preferences")
