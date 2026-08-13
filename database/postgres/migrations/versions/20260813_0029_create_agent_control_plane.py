"""create Agent F1a control-plane tables

Revision ID: 20260813_0029
Revises: 20260809_0028
Create Date: 2026-08-13
"""

from collections.abc import Sequence

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql


revision: str = "20260813_0029"
down_revision: str | Sequence[str] | None = "20260809_0028"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "agent_sessions",
        sa.Column("session_id", sa.String(length=64), nullable=False),
        sa.Column("owner_actor_type", sa.String(length=30), nullable=False),
        sa.Column("owner_actor_id", sa.String(length=200), nullable=False),
        sa.Column("title", sa.String(length=300), nullable=True),
        sa.Column(
            "message_sequence",
            sa.Integer(),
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
        sa.Column("workspace_id", sa.String(), nullable=False),
        sa.CheckConstraint(
            "message_sequence >= 0",
            name="ck_agent_sessions_message_sequence",
        ),
        sa.ForeignKeyConstraint(
            ["workspace_id"],
            ["workspaces.workspace_id"],
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("session_id"),
        sa.UniqueConstraint(
            "workspace_id",
            "session_id",
            name="uq_agent_sessions_workspace_session",
        ),
    )
    op.create_index(
        "ix_agent_sessions_workspace_id",
        "agent_sessions",
        ["workspace_id"],
    )
    op.create_index(
        "ix_agent_sessions_owner_updated",
        "agent_sessions",
        ["workspace_id", "owner_actor_id", "updated_at", "session_id"],
    )

    op.create_table(
        "agent_runs",
        sa.Column("run_id", sa.String(length=64), nullable=False),
        sa.Column("session_id", sa.String(length=64), nullable=False),
        sa.Column("created_by_actor_type", sa.String(length=30), nullable=False),
        sa.Column("created_by_actor_id", sa.String(length=200), nullable=False),
        sa.Column(
            "contract_version",
            sa.String(length=50),
            server_default=sa.text("'artifex-agent/1.0'"),
            nullable=False,
        ),
        sa.Column("workflow_name", sa.String(length=100), nullable=False),
        sa.Column("workflow_version", sa.String(length=50), nullable=False),
        sa.Column("purpose", sa.Text(), nullable=False),
        sa.Column(
            "requested_mode",
            sa.String(length=30),
            server_default=sa.text("'ask_me'"),
            nullable=False,
        ),
        sa.Column(
            "effective_mode",
            sa.String(length=30),
            server_default=sa.text("'ask_me'"),
            nullable=False,
        ),
        sa.Column(
            "status",
            sa.String(length=30),
            server_default=sa.text("'queued'"),
            nullable=False,
        ),
        sa.Column(
            "state_version",
            sa.Integer(),
            server_default=sa.text("0"),
            nullable=False,
        ),
        sa.Column(
            "request_idempotency_key",
            sa.String(length=200),
            nullable=False,
        ),
        sa.Column("request_digest", sa.String(length=64), nullable=False),
        sa.Column(
            "budget_schema_version",
            sa.String(length=50),
            server_default=sa.text("'artifex-agent-budget/1.0'"),
            nullable=False,
        ),
        sa.Column(
            "budget_limits",
            postgresql.JSONB(astext_type=sa.Text()),
            server_default=sa.text("'{}'::jsonb"),
            nullable=False,
        ),
        sa.Column(
            "budget_state",
            postgresql.JSONB(astext_type=sa.Text()),
            server_default=sa.text("'{}'::jsonb"),
            nullable=False,
        ),
        sa.Column(
            "event_sequence",
            sa.Integer(),
            server_default=sa.text("0"),
            nullable=False,
        ),
        sa.Column("last_event_hash", sa.String(length=64), nullable=True),
        sa.Column("terminal_reason", sa.String(length=100), nullable=True),
        sa.Column("error_code", sa.String(length=100), nullable=True),
        sa.Column(
            "checkpoint_head_namespace",
            sa.String(length=500),
            nullable=True,
        ),
        sa.Column("checkpoint_head_id", sa.String(length=200), nullable=True),
        sa.Column("checkpoint_head_attempt", sa.Integer(), nullable=True),
        sa.Column("checkpoint_head_version", sa.Integer(), nullable=True),
        sa.Column("started_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("finished_at", sa.DateTime(timezone=True), nullable=True),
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
            "requested_mode = 'ask_me' AND effective_mode = 'ask_me'",
            name="ck_agent_runs_ask_me_mode",
        ),
        sa.CheckConstraint(
            "status IN ('queued', 'running', 'waiting_input', "
            "'waiting_decision', 'paused', 'completed', 'failed', "
            "'manual_repair', 'cancelling', 'cancelled')",
            name="ck_agent_runs_status",
        ),
        sa.CheckConstraint(
            "state_version >= 0",
            name="ck_agent_runs_state_version",
        ),
        sa.CheckConstraint(
            "event_sequence >= 0",
            name="ck_agent_runs_event_sequence",
        ),
        sa.CheckConstraint(
            "request_digest ~ '^[0-9a-f]{64}$'",
            name="ck_agent_runs_request_digest",
        ),
        sa.CheckConstraint(
            "last_event_hash IS NULL OR last_event_hash ~ '^[0-9a-f]{64}$'",
            name="ck_agent_runs_last_event_hash",
        ),
        sa.CheckConstraint(
            "(event_sequence = 0 AND last_event_hash IS NULL) OR "
            "(event_sequence > 0 AND last_event_hash IS NOT NULL)",
            name="ck_agent_runs_event_head",
        ),
        sa.CheckConstraint(
            "(checkpoint_head_namespace IS NULL AND checkpoint_head_id IS NULL "
            "AND checkpoint_head_attempt IS NULL AND "
            "checkpoint_head_version IS NULL) OR "
            "(checkpoint_head_namespace IS NOT NULL AND "
            "checkpoint_head_id IS NOT NULL AND "
            "checkpoint_head_attempt IS NOT NULL AND "
            "checkpoint_head_version IS NOT NULL)",
            name="ck_agent_runs_checkpoint_head_tuple",
        ),
        sa.CheckConstraint(
            "checkpoint_head_attempt IS NULL OR checkpoint_head_attempt >= 0",
            name="ck_agent_runs_checkpoint_attempt",
        ),
        sa.CheckConstraint(
            "checkpoint_head_version IS NULL OR checkpoint_head_version >= 0",
            name="ck_agent_runs_checkpoint_version",
        ),
        sa.CheckConstraint(
            "(status IN ('completed', 'failed', 'manual_repair', 'cancelled') "
            "AND finished_at IS NOT NULL AND terminal_reason IS NOT NULL) OR "
            "(status NOT IN ('completed', 'failed', 'manual_repair', 'cancelled') "
            "AND finished_at IS NULL AND terminal_reason IS NULL)",
            name="ck_agent_runs_terminal_state",
        ),
        sa.ForeignKeyConstraint(
            ["workspace_id", "session_id"],
            ["agent_sessions.workspace_id", "agent_sessions.session_id"],
            name="fk_agent_runs_workspace_session",
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["workspace_id"],
            ["workspaces.workspace_id"],
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("run_id"),
        sa.UniqueConstraint(
            "workspace_id",
            "run_id",
            name="uq_agent_runs_workspace_run",
        ),
        sa.UniqueConstraint(
            "workspace_id",
            "run_id",
            "session_id",
            name="uq_agent_runs_workspace_run_session",
        ),
        sa.UniqueConstraint(
            "workspace_id",
            "session_id",
            "request_idempotency_key",
            name="uq_agent_runs_session_idempotency",
        ),
    )
    op.create_index(
        "ix_agent_runs_workspace_id",
        "agent_runs",
        ["workspace_id"],
    )
    op.create_index(
        "ix_agent_runs_session_created",
        "agent_runs",
        ["workspace_id", "session_id", "created_at", "run_id"],
    )
    op.create_index(
        "ix_agent_runs_status_updated",
        "agent_runs",
        ["workspace_id", "status", "updated_at", "run_id"],
    )

    op.create_table(
        "agent_supervision_sessions",
        sa.Column(
            "supervision_session_id",
            sa.String(length=64),
            nullable=False,
        ),
        sa.Column("run_id", sa.String(length=64), nullable=False),
        sa.Column(
            "requested_mode",
            sa.String(length=30),
            server_default=sa.text("'ask_me'"),
            nullable=False,
        ),
        sa.Column(
            "effective_mode",
            sa.String(length=30),
            server_default=sa.text("'ask_me'"),
            nullable=False,
        ),
        sa.Column(
            "status",
            sa.String(length=30),
            server_default=sa.text("'active'"),
            nullable=False,
        ),
        sa.Column(
            "command_sequence",
            sa.Integer(),
            server_default=sa.text("0"),
            nullable=False,
        ),
        sa.Column("pending_input_id", sa.String(length=64), nullable=True),
        sa.Column("pending_input_version", sa.Integer(), nullable=True),
        sa.Column("closed_at", sa.DateTime(timezone=True), nullable=True),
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
            "requested_mode = 'ask_me' AND effective_mode = 'ask_me'",
            name="ck_agent_supervision_ask_me_mode",
        ),
        sa.CheckConstraint(
            "status IN ('active', 'pause_requested', 'waiting_input', "
            "'waiting_decision', 'paused', 'completed', 'failed', "
            "'manual_repair', 'cancelled')",
            name="ck_agent_supervision_status",
        ),
        sa.CheckConstraint(
            "command_sequence >= 0",
            name="ck_agent_supervision_command_sequence",
        ),
        sa.CheckConstraint(
            "(pending_input_id IS NULL AND pending_input_version IS NULL) OR "
            "(pending_input_id IS NOT NULL AND pending_input_version IS NOT NULL)",
            name="ck_agent_supervision_pending_input_pair",
        ),
        sa.CheckConstraint(
            "pending_input_version IS NULL OR pending_input_version >= 0",
            name="ck_agent_supervision_pending_input_version",
        ),
        sa.CheckConstraint(
            "(status = 'waiting_input' AND pending_input_id IS NOT NULL) OR "
            "(status <> 'waiting_input' AND pending_input_id IS NULL)",
            name="ck_agent_supervision_pending_input_state",
        ),
        sa.CheckConstraint(
            "(status IN ('completed', 'failed', 'manual_repair', 'cancelled') "
            "AND closed_at IS NOT NULL) OR "
            "(status NOT IN ('completed', 'failed', 'manual_repair', 'cancelled') "
            "AND closed_at IS NULL)",
            name="ck_agent_supervision_closed_state",
        ),
        sa.ForeignKeyConstraint(
            ["workspace_id", "run_id"],
            ["agent_runs.workspace_id", "agent_runs.run_id"],
            name="fk_agent_supervision_workspace_run",
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["workspace_id"],
            ["workspaces.workspace_id"],
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("supervision_session_id"),
        sa.UniqueConstraint(
            "run_id",
            name="uq_agent_supervision_sessions_run",
        ),
        sa.UniqueConstraint(
            "workspace_id",
            "supervision_session_id",
            "run_id",
            name="uq_agent_supervision_workspace_session_run",
        ),
    )
    op.create_index(
        "ix_agent_supervision_sessions_workspace_id",
        "agent_supervision_sessions",
        ["workspace_id"],
    )
    op.create_index(
        "ix_agent_supervision_status_updated",
        "agent_supervision_sessions",
        ["workspace_id", "status", "updated_at", "supervision_session_id"],
    )

    op.create_table(
        "agent_messages",
        sa.Column("message_id", sa.String(length=64), nullable=False),
        sa.Column("session_id", sa.String(length=64), nullable=False),
        sa.Column("run_id", sa.String(length=64), nullable=True),
        sa.Column("sequence", sa.Integer(), nullable=False),
        sa.Column("role", sa.String(length=20), nullable=False),
        sa.Column("message_type", sa.String(length=30), nullable=False),
        sa.Column(
            "content_schema_version",
            sa.String(length=50),
            server_default=sa.text("'artifex-agent-message/1.0'"),
            nullable=False,
        ),
        sa.Column(
            "content",
            postgresql.JSONB(astext_type=sa.Text()),
            nullable=False,
        ),
        sa.Column("content_hash", sa.String(length=64), nullable=False),
        sa.Column("actor_type", sa.String(length=30), nullable=True),
        sa.Column("actor_id", sa.String(length=200), nullable=True),
        sa.Column("pending_input_id", sa.String(length=64), nullable=True),
        sa.Column("idempotency_key", sa.String(length=200), nullable=False),
        sa.Column("request_id", sa.String(length=100), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.now(),
            nullable=False,
        ),
        sa.Column("workspace_id", sa.String(), nullable=False),
        sa.CheckConstraint(
            "sequence > 0",
            name="ck_agent_messages_sequence",
        ),
        sa.CheckConstraint(
            "role IN ('user', 'assistant', 'system')",
            name="ck_agent_messages_role",
        ),
        sa.CheckConstraint(
            "message_type IN ('user_message', 'assistant_message', "
            "'system_message', 'input_request', 'input_response')",
            name="ck_agent_messages_type",
        ),
        sa.CheckConstraint(
            "content_hash ~ '^[0-9a-f]{64}$'",
            name="ck_agent_messages_content_hash",
        ),
        sa.CheckConstraint(
            "(actor_type IS NULL) = (actor_id IS NULL)",
            name="ck_agent_messages_actor_pair",
        ),
        sa.CheckConstraint(
            "role <> 'user' OR actor_id IS NOT NULL",
            name="ck_agent_messages_user_actor",
        ),
        sa.CheckConstraint(
            "(message_type IN ('input_request', 'input_response') "
            "AND run_id IS NOT NULL AND pending_input_id IS NOT NULL) OR "
            "(message_type NOT IN ('input_request', 'input_response') "
            "AND pending_input_id IS NULL)",
            name="ck_agent_messages_pending_input_shape",
        ),
        sa.CheckConstraint(
            "message_type <> 'input_response' OR role = 'user'",
            name="ck_agent_messages_input_response_role",
        ),
        sa.CheckConstraint(
            "message_type <> 'input_request' OR role IN ('assistant', 'system')",
            name="ck_agent_messages_input_request_role",
        ),
        sa.ForeignKeyConstraint(
            ["workspace_id", "session_id"],
            ["agent_sessions.workspace_id", "agent_sessions.session_id"],
            name="fk_agent_messages_workspace_session",
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["workspace_id", "run_id", "session_id"],
            [
                "agent_runs.workspace_id",
                "agent_runs.run_id",
                "agent_runs.session_id",
            ],
            name="fk_agent_messages_workspace_run_session",
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["workspace_id"],
            ["workspaces.workspace_id"],
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("message_id"),
        sa.UniqueConstraint(
            "workspace_id",
            "session_id",
            "sequence",
            name="uq_agent_messages_session_sequence",
        ),
        sa.UniqueConstraint(
            "workspace_id",
            "session_id",
            "idempotency_key",
            name="uq_agent_messages_session_idempotency",
        ),
    )
    op.create_index(
        "ix_agent_messages_workspace_id",
        "agent_messages",
        ["workspace_id"],
    )
    op.create_index(
        "ix_agent_messages_session_replay",
        "agent_messages",
        ["workspace_id", "session_id", "sequence"],
    )
    op.create_index(
        "ix_agent_messages_run_replay",
        "agent_messages",
        ["workspace_id", "run_id", "sequence"],
        postgresql_where=sa.text("run_id IS NOT NULL"),
    )
    op.create_index(
        "uq_agent_messages_pending_input_response",
        "agent_messages",
        ["workspace_id", "run_id", "pending_input_id"],
        unique=True,
        postgresql_where=sa.text(
            "message_type = 'input_response' AND run_id IS NOT NULL "
            "AND pending_input_id IS NOT NULL"
        ),
    )

    op.create_table(
        "agent_run_events",
        sa.Column("event_id", sa.String(length=64), nullable=False),
        sa.Column("run_id", sa.String(length=64), nullable=False),
        sa.Column("session_id", sa.String(length=64), nullable=False),
        sa.Column(
            "supervision_session_id",
            sa.String(length=64),
            nullable=False,
        ),
        sa.Column("sequence", sa.Integer(), nullable=False),
        sa.Column(
            "schema_version",
            sa.String(length=50),
            server_default=sa.text("'artifex-agent-event/1.0'"),
            nullable=False,
        ),
        sa.Column("event_type", sa.String(length=100), nullable=False),
        sa.Column("actor_type", sa.String(length=30), nullable=True),
        sa.Column("actor_id", sa.String(length=200), nullable=True),
        sa.Column("node", sa.String(length=100), nullable=True),
        sa.Column("request_id", sa.String(length=100), nullable=True),
        sa.Column(
            "payload",
            postgresql.JSONB(astext_type=sa.Text()),
            server_default=sa.text("'{}'::jsonb"),
            nullable=False,
        ),
        sa.Column("previous_event_hash", sa.String(length=64), nullable=True),
        sa.Column("event_hash", sa.String(length=64), nullable=False),
        sa.Column(
            "occurred_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.now(),
            nullable=False,
        ),
        sa.Column("workspace_id", sa.String(), nullable=False),
        sa.CheckConstraint(
            "sequence > 0",
            name="ck_agent_run_events_sequence",
        ),
        sa.CheckConstraint(
            "event_hash ~ '^[0-9a-f]{64}$'",
            name="ck_agent_run_events_event_hash",
        ),
        sa.CheckConstraint(
            "previous_event_hash IS NULL OR "
            "previous_event_hash ~ '^[0-9a-f]{64}$'",
            name="ck_agent_run_events_previous_hash",
        ),
        sa.CheckConstraint(
            "(sequence = 1 AND previous_event_hash IS NULL) OR "
            "(sequence > 1 AND previous_event_hash IS NOT NULL)",
            name="ck_agent_run_events_hash_chain",
        ),
        sa.CheckConstraint(
            "(actor_type IS NULL) = (actor_id IS NULL)",
            name="ck_agent_run_events_actor_pair",
        ),
        sa.ForeignKeyConstraint(
            ["workspace_id", "run_id", "session_id"],
            [
                "agent_runs.workspace_id",
                "agent_runs.run_id",
                "agent_runs.session_id",
            ],
            name="fk_agent_run_events_workspace_run_session",
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["workspace_id", "supervision_session_id", "run_id"],
            [
                "agent_supervision_sessions.workspace_id",
                "agent_supervision_sessions.supervision_session_id",
                "agent_supervision_sessions.run_id",
            ],
            name="fk_agent_run_events_workspace_supervision_run",
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["workspace_id"],
            ["workspaces.workspace_id"],
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("event_id"),
        sa.UniqueConstraint(
            "run_id",
            "sequence",
            name="uq_agent_run_events_run_sequence",
        ),
        sa.UniqueConstraint(
            "run_id",
            "event_hash",
            name="uq_agent_run_events_run_hash",
        ),
    )
    op.create_index(
        "ix_agent_run_events_workspace_id",
        "agent_run_events",
        ["workspace_id"],
    )
    op.create_index(
        "ix_agent_run_events_replay",
        "agent_run_events",
        ["workspace_id", "run_id", "sequence"],
    )
    op.create_index(
        "ix_agent_run_events_occurred",
        "agent_run_events",
        ["workspace_id", "occurred_at", "event_id"],
    )


def downgrade() -> None:
    op.drop_table("agent_run_events")
    op.drop_table("agent_messages")
    op.drop_table("agent_supervision_sessions")
    op.drop_table("agent_runs")
    op.drop_table("agent_sessions")
