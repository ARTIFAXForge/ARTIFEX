"""add durable Workspace Agent event stream and control idempotency

Revision ID: 20260814_0031
Revises: 20260813_0030
Create Date: 2026-08-14
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "20260814_0031"
down_revision: str | Sequence[str] | None = "20260813_0030"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


_RUN_EVENT_TYPES = (
    "run.created",
    "run.started",
    "run.retry_scheduled",
    "run.input_requested",
    "run.input_received",
    "run.pause_requested",
    "run.pause_cancelled",
    "run.paused",
    "run.resumed",
    "run.cancel_requested",
    "run.cancelled",
    "run.completed",
    "run.failed",
    "run.manual_repair",
)


def upgrade() -> None:
    op.create_table(
        "agent_workspace_event_streams",
        sa.Column("workspace_id", sa.String(), nullable=False),
        sa.Column(
            "head_sequence",
            sa.BigInteger(),
            server_default=sa.text("0"),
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
        sa.CheckConstraint(
            "head_sequence >= 0",
            name="ck_agent_workspace_event_streams_head_sequence",
        ),
        sa.ForeignKeyConstraint(
            ["workspace_id"],
            ["workspaces.workspace_id"],
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("workspace_id"),
    )

    op.add_column(
        "agent_run_events",
        sa.Column("stream_sequence", sa.BigInteger(), nullable=True),
    )
    op.execute(
        sa.text(
            """
            WITH ranked AS (
                SELECT event_id,
                       row_number() OVER (
                           PARTITION BY workspace_id
                           ORDER BY occurred_at, event_id
                       ) AS stream_sequence
                FROM agent_run_events
            )
            UPDATE agent_run_events AS event
            SET stream_sequence = ranked.stream_sequence
            FROM ranked
            WHERE ranked.event_id = event.event_id
            """
        )
    )
    op.execute(
        sa.text(
            """
            INSERT INTO agent_workspace_event_streams (
                workspace_id,
                head_sequence,
                created_at,
                updated_at
            )
            SELECT workspace_id,
                   max(stream_sequence),
                   clock_timestamp(),
                   clock_timestamp()
            FROM agent_run_events
            GROUP BY workspace_id
            """
        )
    )
    op.alter_column("agent_run_events", "stream_sequence", nullable=False)
    op.create_check_constraint(
        "ck_agent_run_events_stream_sequence",
        "agent_run_events",
        "stream_sequence > 0",
    )
    event_type_values = ", ".join(repr(value) for value in _RUN_EVENT_TYPES)
    op.create_check_constraint(
        "ck_agent_run_events_type",
        "agent_run_events",
        f"event_type IN ({event_type_values})",
    )
    op.create_unique_constraint(
        "uq_agent_run_events_workspace_stream_sequence",
        "agent_run_events",
        ["workspace_id", "stream_sequence"],
    )
    op.execute(
        sa.text(
            """
            CREATE FUNCTION assign_agent_workspace_stream_sequence()
            RETURNS trigger
            LANGUAGE plpgsql
            AS $$
            BEGIN
                INSERT INTO agent_workspace_event_streams (
                    workspace_id,
                    head_sequence,
                    created_at,
                    updated_at
                ) VALUES (
                    NEW.workspace_id,
                    0,
                    clock_timestamp(),
                    clock_timestamp()
                )
                ON CONFLICT (workspace_id) DO NOTHING;

                UPDATE agent_workspace_event_streams
                SET head_sequence = head_sequence + 1,
                    updated_at = clock_timestamp()
                WHERE workspace_id = NEW.workspace_id
                RETURNING head_sequence INTO NEW.stream_sequence;

                RETURN NEW;
            END;
            $$
            """
        )
    )
    op.execute(
        sa.text(
            """
            CREATE TRIGGER trg_agent_run_events_workspace_stream_sequence
            BEFORE INSERT ON agent_run_events
            FOR EACH ROW
            EXECUTE FUNCTION assign_agent_workspace_stream_sequence()
            """
        )
    )

    op.create_table(
        "agent_run_control_receipts",
        sa.Column("command_id", sa.String(length=64), nullable=False),
        sa.Column("run_id", sa.String(length=64), nullable=False),
        sa.Column("command_type", sa.String(length=20), nullable=False),
        sa.Column("idempotency_key", sa.String(length=200), nullable=False),
        sa.Column("request_digest", sa.String(length=64), nullable=False),
        sa.Column("result_event_sequence", sa.Integer(), nullable=False),
        sa.Column("actor_type", sa.String(length=30), nullable=False),
        sa.Column("actor_id", sa.String(length=200), nullable=False),
        sa.Column("request_id", sa.String(length=100), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.now(),
            nullable=False,
        ),
        sa.Column("workspace_id", sa.String(), nullable=False),
        sa.CheckConstraint(
            "command_type IN ('pause', 'resume', 'cancel')",
            name="ck_agent_run_control_receipts_command_type",
        ),
        sa.CheckConstraint(
            "request_digest ~ '^[0-9a-f]{64}$'",
            name="ck_agent_run_control_receipts_request_digest",
        ),
        sa.CheckConstraint(
            "result_event_sequence > 0",
            name="ck_agent_run_control_receipts_event_sequence",
        ),
        sa.ForeignKeyConstraint(
            ["workspace_id", "run_id"],
            ["agent_runs.workspace_id", "agent_runs.run_id"],
            name="fk_agent_run_control_receipts_workspace_run",
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["workspace_id"],
            ["workspaces.workspace_id"],
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("command_id"),
        sa.UniqueConstraint(
            "workspace_id",
            "run_id",
            "idempotency_key",
            name="uq_agent_run_control_receipts_idempotency",
        ),
    )
    op.create_index(
        "ix_agent_run_control_receipts_workspace_id",
        "agent_run_control_receipts",
        ["workspace_id"],
    )
    op.create_index(
        "ix_agent_run_control_receipts_run_created",
        "agent_run_control_receipts",
        ["workspace_id", "run_id", "created_at", "command_id"],
    )


def downgrade() -> None:
    op.drop_index(
        "ix_agent_run_control_receipts_run_created",
        table_name="agent_run_control_receipts",
    )
    op.drop_index(
        "ix_agent_run_control_receipts_workspace_id",
        table_name="agent_run_control_receipts",
    )
    op.drop_table("agent_run_control_receipts")

    op.execute(
        sa.text(
            "DROP TRIGGER trg_agent_run_events_workspace_stream_sequence "
            "ON agent_run_events"
        )
    )
    op.execute(sa.text("DROP FUNCTION assign_agent_workspace_stream_sequence()"))
    op.drop_constraint(
        "uq_agent_run_events_workspace_stream_sequence",
        "agent_run_events",
        type_="unique",
    )
    op.drop_constraint(
        "ck_agent_run_events_type",
        "agent_run_events",
        type_="check",
    )
    op.drop_constraint(
        "ck_agent_run_events_stream_sequence",
        "agent_run_events",
        type_="check",
    )
    op.drop_column("agent_run_events", "stream_sequence")
    op.drop_table("agent_workspace_event_streams")
