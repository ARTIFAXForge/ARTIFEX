"""新增 Kafka 幂等消费去重表 consumed_events 与死信队列告警重放表 outbox_dlq_events。

Revision ID: 20261216_0101
Revises: 20261216_0100
Create Date: 2026-12-16
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql


revision: str = "20261216_0101"
down_revision: str | Sequence[str] | None = "20261216_0100"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "consumed_events",
        sa.Column("consumer_group", sa.String(length=64), nullable=False),
        sa.Column("event_id", sa.String(length=128), nullable=False),
        sa.Column("event_type", sa.String(length=100), nullable=False),
        sa.Column(
            "consumed_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.PrimaryKeyConstraint("consumer_group", "event_id", name="pk_consumed_events"),
    )
    op.create_index(
        "ix_consumed_events_consumed_at",
        "consumed_events",
        ["consumed_at"],
    )

    op.create_table(
        "outbox_dlq_events",
        sa.Column("dlq_id", sa.String(length=64), nullable=False),
        sa.Column("event_id", sa.String(length=128), nullable=False),
        sa.Column("event_type", sa.String(length=100), nullable=False),
        sa.Column("workspace_id", sa.String(length=128), nullable=False),
        sa.Column("aggregate_type", sa.String(length=50), nullable=False),
        sa.Column("aggregate_id", sa.String(length=128), nullable=False),
        sa.Column("source_topic", sa.String(length=128), nullable=False),
        sa.Column("dlq_topic", sa.String(length=128), nullable=False),
        sa.Column("payload", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("error_message", sa.Text(), nullable=True),
        sa.Column(
            "status",
            sa.String(length=20),
            server_default=sa.text("'pending_replay'"),
            nullable=False,
        ),
        sa.Column(
            "replay_count",
            sa.Integer(),
            server_default=sa.text("0"),
            nullable=False,
        ),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column("replayed_at", sa.DateTime(timezone=True), nullable=True),
        sa.PrimaryKeyConstraint("dlq_id", name="pk_outbox_dlq_events"),
        sa.CheckConstraint(
            "status IN ('pending_replay', 'replayed', 'discarded')",
            name="ck_outbox_dlq_events_status",
        ),
        sa.CheckConstraint(
            "replay_count >= 0",
            name="ck_outbox_dlq_events_replay_count",
        ),
    )
    op.create_index(
        "ix_outbox_dlq_events_status_created",
        "outbox_dlq_events",
        ["status", sa.text("created_at DESC")],
    )
    op.create_index(
        "ix_outbox_dlq_events_event_id",
        "outbox_dlq_events",
        ["event_id"],
    )


def downgrade() -> None:
    op.drop_index("ix_outbox_dlq_events_event_id", table_name="outbox_dlq_events")
    op.drop_index("ix_outbox_dlq_events_status_created", table_name="outbox_dlq_events")
    op.drop_table("outbox_dlq_events")
    op.drop_index("ix_consumed_events_consumed_at", table_name="consumed_events")
    op.drop_table("consumed_events")
