"""create Agent Action, Decision, and Tool Receipt plane

Revision ID: 20260816_0033
Revises: 20260815_0032
Create Date: 2026-08-16
"""

from collections.abc import Sequence

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql


revision: str = "20260816_0033"
down_revision: str | Sequence[str] | None = "20260815_0032"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


_RUN_EVENT_TYPES = (
    "run.created",
    "run.started",
    "run.retry_scheduled",
    "run.input_requested",
    "run.input_received",
    "run.action_requested",
    "run.action_decided",
    "run.tool_succeeded",
    "run.tool_failed",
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
_OLD_RUN_EVENT_TYPES = tuple(
    item
    for item in _RUN_EVENT_TYPES
    if item
    not in {
        "run.action_requested",
        "run.action_decided",
        "run.tool_succeeded",
        "run.tool_failed",
    }
)


def _enum_check(values: tuple[str, ...]) -> str:
    return ", ".join(repr(value) for value in values)


def upgrade() -> None:
    op.add_column(
        "agent_supervision_sessions",
        sa.Column("pending_action_id", sa.String(length=64), nullable=True),
    )
    op.add_column(
        "agent_supervision_sessions",
        sa.Column("pending_action_version", sa.Integer(), nullable=True),
    )
    op.create_check_constraint(
        "ck_agent_supervision_pending_action_pair",
        "agent_supervision_sessions",
        "(pending_action_id IS NULL AND pending_action_version IS NULL) OR "
        "(pending_action_id IS NOT NULL AND pending_action_version IS NOT NULL)",
    )
    op.create_check_constraint(
        "ck_agent_supervision_pending_action_version",
        "agent_supervision_sessions",
        "pending_action_version IS NULL OR pending_action_version > 0",
    )
    op.create_check_constraint(
        "ck_agent_supervision_pending_action_state",
        "agent_supervision_sessions",
        "(status = 'waiting_decision' AND pending_action_id IS NOT NULL) OR "
        "(status <> 'waiting_decision' AND pending_action_id IS NULL)",
    )
    op.create_check_constraint(
        "ck_agent_supervision_single_pending_boundary",
        "agent_supervision_sessions",
        "pending_input_id IS NULL OR pending_action_id IS NULL",
    )

    op.drop_constraint(
        "ck_agent_run_events_type",
        "agent_run_events",
        type_="check",
    )
    op.create_check_constraint(
        "ck_agent_run_events_type",
        "agent_run_events",
        f"event_type IN ({_enum_check(_RUN_EVENT_TYPES)})",
    )

    op.create_table(
        "agent_tool_invocations",
        sa.Column("invocation_id", sa.String(length=64), nullable=False),
        sa.Column("run_id", sa.String(length=64), nullable=False),
        sa.Column("call_id", sa.String(length=200), nullable=False),
        sa.Column("tool_name", sa.String(length=200), nullable=False),
        sa.Column("tool_version", sa.String(length=32), nullable=False),
        sa.Column("tool_spec_digest", sa.String(length=64), nullable=False),
        sa.Column(
            "canonical_input",
            postgresql.JSONB(astext_type=sa.Text()),
            nullable=False,
        ),
        sa.Column("input_digest", sa.String(length=64), nullable=False),
        sa.Column("purpose", sa.Text(), nullable=False),
        sa.Column("actor_id", sa.String(length=200), nullable=False),
        sa.Column(
            "authorization_snapshot_id", sa.String(length=200), nullable=False
        ),
        sa.Column("authorization_snapshot_revision", sa.Integer(), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.now(),
            nullable=False,
        ),
        sa.Column("workspace_id", sa.String(), nullable=False),
        sa.CheckConstraint(
            "tool_spec_digest ~ '^[0-9a-f]{64}$'",
            name="ck_agent_tool_invocations_spec_digest",
        ),
        sa.CheckConstraint(
            "input_digest ~ '^[0-9a-f]{64}$'",
            name="ck_agent_tool_invocations_input_digest",
        ),
        sa.CheckConstraint(
            "authorization_snapshot_revision > 0",
            name="ck_agent_tool_invocations_authz_revision",
        ),
        sa.ForeignKeyConstraint(
            ["workspace_id", "run_id"],
            ["agent_runs.workspace_id", "agent_runs.run_id"],
            name="fk_agent_tool_invocations_workspace_run",
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["workspace_id"], ["workspaces.workspace_id"], ondelete="RESTRICT"
        ),
        sa.PrimaryKeyConstraint("invocation_id"),
        sa.UniqueConstraint(
            "workspace_id",
            "invocation_id",
            name="uq_agent_tool_invocations_workspace_invocation",
        ),
        sa.UniqueConstraint(
            "workspace_id",
            "run_id",
            "invocation_id",
            name="uq_agent_tool_invocations_workspace_run_invocation",
        ),
        sa.UniqueConstraint(
            "workspace_id",
            "run_id",
            "call_id",
            name="uq_agent_tool_invocations_run_call",
        ),
    )
    op.create_index(
        "ix_agent_tool_invocations_workspace_id",
        "agent_tool_invocations",
        ["workspace_id"],
    )
    op.create_index(
        "ix_agent_tool_invocations_run_created",
        "agent_tool_invocations",
        ["workspace_id", "run_id", "created_at", "invocation_id"],
    )

    op.create_table(
        "agent_action_requests",
        sa.Column("action_id", sa.String(length=64), nullable=False),
        sa.Column("run_id", sa.String(length=64), nullable=False),
        sa.Column("invocation_id", sa.String(length=64), nullable=False),
        sa.Column(
            "action_version", sa.Integer(), server_default=sa.text("1"), nullable=False
        ),
        sa.Column("action_digest", sa.String(length=64), nullable=False),
        sa.Column(
            "action_payload",
            postgresql.JSONB(astext_type=sa.Text()),
            nullable=False,
        ),
        sa.Column("input_digest", sa.String(length=64), nullable=False),
        sa.Column(
            "safe_summary",
            postgresql.JSONB(astext_type=sa.Text()),
            nullable=False,
        ),
        sa.Column(
            "status",
            sa.String(length=30),
            server_default=sa.text("'waiting_decision'"),
            nullable=False,
        ),
        sa.Column("current_decision_id", sa.String(length=64), nullable=True),
        sa.Column(
            "row_version", sa.Integer(), server_default=sa.text("1"), nullable=False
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
            "action_version > 0", name="ck_agent_action_requests_version"
        ),
        sa.CheckConstraint(
            "action_digest ~ '^[0-9a-f]{64}$'",
            name="ck_agent_action_requests_digest",
        ),
        sa.CheckConstraint(
            "input_digest ~ '^[0-9a-f]{64}$'",
            name="ck_agent_action_requests_input_digest",
        ),
        sa.CheckConstraint(
            "status IN ('waiting_decision', 'approved', 'denied', 'executing', "
            "'succeeded', 'failed', 'invalidated', 'manual_repair')",
            name="ck_agent_action_requests_status",
        ),
        sa.CheckConstraint(
            "row_version > 0", name="ck_agent_action_requests_row_version"
        ),
        sa.ForeignKeyConstraint(
            ["workspace_id", "run_id"],
            ["agent_runs.workspace_id", "agent_runs.run_id"],
            name="fk_agent_action_requests_workspace_run",
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["workspace_id", "run_id", "invocation_id"],
            [
                "agent_tool_invocations.workspace_id",
                "agent_tool_invocations.run_id",
                "agent_tool_invocations.invocation_id",
            ],
            name="fk_agent_action_requests_workspace_run_invocation",
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["workspace_id"], ["workspaces.workspace_id"], ondelete="RESTRICT"
        ),
        sa.PrimaryKeyConstraint("action_id"),
        sa.UniqueConstraint(
            "workspace_id",
            "action_id",
            name="uq_agent_action_requests_workspace_action",
        ),
        sa.UniqueConstraint(
            "workspace_id",
            "run_id",
            "action_id",
            name="uq_agent_action_requests_workspace_run_action",
        ),
        sa.UniqueConstraint(
            "workspace_id",
            "invocation_id",
            name="uq_agent_action_requests_invocation",
        ),
    )
    op.create_index(
        "ix_agent_action_requests_workspace_id",
        "agent_action_requests",
        ["workspace_id"],
    )
    op.create_index(
        "ix_agent_action_requests_run_status",
        "agent_action_requests",
        ["workspace_id", "run_id", "status", "created_at", "action_id"],
    )

    op.create_table(
        "agent_action_decisions",
        sa.Column("decision_id", sa.String(length=64), nullable=False),
        sa.Column("run_id", sa.String(length=64), nullable=False),
        sa.Column("action_id", sa.String(length=64), nullable=False),
        sa.Column("source", sa.String(length=20), nullable=False),
        sa.Column("outcome", sa.String(length=20), nullable=False),
        sa.Column("decision_path", sa.String(length=30), nullable=False),
        sa.Column("actor_type", sa.String(length=30), nullable=False),
        sa.Column("actor_id", sa.String(length=200), nullable=False),
        sa.Column("reason_text", sa.Text(), nullable=True),
        sa.Column(
            "decision_contract",
            postgresql.JSONB(astext_type=sa.Text()),
            nullable=False,
        ),
        sa.Column(
            "permission_snapshot",
            postgresql.JSONB(astext_type=sa.Text()),
            nullable=False,
        ),
        sa.Column("decision_binding_digest", sa.String(length=64), nullable=False),
        sa.Column("decision_digest", sa.String(length=64), nullable=False),
        sa.Column("idempotency_key", sa.String(length=200), nullable=False),
        sa.Column("request_digest", sa.String(length=64), nullable=False),
        sa.Column(
            "status",
            sa.String(length=20),
            server_default=sa.text("'current'"),
            nullable=False,
        ),
        sa.Column("valid_until", sa.DateTime(timezone=True), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.now(),
            nullable=False,
        ),
        sa.Column("workspace_id", sa.String(), nullable=False),
        sa.CheckConstraint(
            "source IN ('human', 'ai', 'policy')",
            name="ck_agent_action_decisions_source",
        ),
        sa.CheckConstraint(
            "outcome IN ('approve', 'deny', 'escalate', 'abstain')",
            name="ck_agent_action_decisions_outcome",
        ),
        sa.CheckConstraint(
            "status IN ('current', 'superseded', 'invalidated', 'expired')",
            name="ck_agent_action_decisions_status",
        ),
        sa.CheckConstraint(
            "decision_binding_digest ~ '^[0-9a-f]{64}$'",
            name="ck_agent_action_decisions_binding_digest",
        ),
        sa.CheckConstraint(
            "decision_digest ~ '^[0-9a-f]{64}$'",
            name="ck_agent_action_decisions_digest",
        ),
        sa.CheckConstraint(
            "request_digest ~ '^[0-9a-f]{64}$'",
            name="ck_agent_action_decisions_request_digest",
        ),
        sa.ForeignKeyConstraint(
            ["workspace_id", "run_id"],
            ["agent_runs.workspace_id", "agent_runs.run_id"],
            name="fk_agent_action_decisions_workspace_run",
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["workspace_id", "run_id", "action_id"],
            [
                "agent_action_requests.workspace_id",
                "agent_action_requests.run_id",
                "agent_action_requests.action_id",
            ],
            name="fk_agent_action_decisions_workspace_run_action",
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["workspace_id"], ["workspaces.workspace_id"], ondelete="RESTRICT"
        ),
        sa.PrimaryKeyConstraint("decision_id"),
        sa.UniqueConstraint(
            "workspace_id",
            "decision_id",
            name="uq_agent_action_decisions_workspace_decision",
        ),
        sa.UniqueConstraint(
            "workspace_id",
            "run_id",
            "action_id",
            "decision_id",
            name="uq_agent_action_decisions_workspace_run_action_decision",
        ),
        sa.UniqueConstraint(
            "workspace_id",
            "action_id",
            "idempotency_key",
            name="uq_agent_action_decisions_idempotency",
        ),
    )
    op.create_index(
        "ix_agent_action_decisions_workspace_id",
        "agent_action_decisions",
        ["workspace_id"],
    )
    op.create_index(
        "uq_agent_action_decisions_current",
        "agent_action_decisions",
        ["workspace_id", "action_id"],
        unique=True,
        postgresql_where=sa.text("status = 'current'"),
    )
    op.create_index(
        "ix_agent_action_decisions_action_created",
        "agent_action_decisions",
        ["workspace_id", "action_id", "created_at", "decision_id"],
    )
    op.create_foreign_key(
        "fk_agent_action_requests_current_decision",
        "agent_action_requests",
        "agent_action_decisions",
        ["workspace_id", "run_id", "action_id", "current_decision_id"],
        ["workspace_id", "run_id", "action_id", "decision_id"],
        deferrable=True,
        initially="DEFERRED",
    )
    op.create_foreign_key(
        "fk_agent_supervision_pending_action",
        "agent_supervision_sessions",
        "agent_action_requests",
        ["workspace_id", "run_id", "pending_action_id"],
        ["workspace_id", "run_id", "action_id"],
        deferrable=True,
        initially="DEFERRED",
    )

    op.create_table(
        "agent_tool_receipts",
        sa.Column("receipt_id", sa.String(length=64), nullable=False),
        sa.Column("run_id", sa.String(length=64), nullable=False),
        sa.Column("invocation_id", sa.String(length=64), nullable=False),
        sa.Column("action_id", sa.String(length=64), nullable=False),
        sa.Column("decision_id", sa.String(length=64), nullable=False),
        sa.Column("status", sa.String(length=20), nullable=False),
        sa.Column(
            "output", postgresql.JSONB(astext_type=sa.Text()), nullable=True
        ),
        sa.Column("output_digest", sa.String(length=64), nullable=True),
        sa.Column("error_code", sa.String(length=100), nullable=True),
        sa.Column(
            "authorization_snapshot",
            postgresql.JSONB(astext_type=sa.Text()),
            nullable=False,
        ),
        sa.Column("attempt_count", sa.Integer(), nullable=False),
        sa.Column("worker_id", sa.String(length=200), nullable=False),
        sa.Column("idempotency_key", sa.String(length=200), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.now(),
            nullable=False,
        ),
        sa.Column(
            "completed_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.now(),
            nullable=False,
        ),
        sa.Column("workspace_id", sa.String(), nullable=False),
        sa.CheckConstraint(
            "status IN ('succeeded', 'failed')",
            name="ck_agent_tool_receipts_status",
        ),
        sa.CheckConstraint(
            "attempt_count > 0", name="ck_agent_tool_receipts_attempt_count"
        ),
        sa.CheckConstraint(
            "(status = 'succeeded' AND output IS NOT NULL AND "
            "output_digest IS NOT NULL AND error_code IS NULL) OR "
            "(status = 'failed' AND output IS NULL AND "
            "output_digest IS NULL AND error_code IS NOT NULL)",
            name="ck_agent_tool_receipts_result_shape",
        ),
        sa.CheckConstraint(
            "output_digest IS NULL OR output_digest ~ '^[0-9a-f]{64}$'",
            name="ck_agent_tool_receipts_output_digest",
        ),
        sa.ForeignKeyConstraint(
            ["workspace_id", "run_id"],
            ["agent_runs.workspace_id", "agent_runs.run_id"],
            name="fk_agent_tool_receipts_workspace_run",
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["workspace_id", "run_id", "invocation_id"],
            [
                "agent_tool_invocations.workspace_id",
                "agent_tool_invocations.run_id",
                "agent_tool_invocations.invocation_id",
            ],
            name="fk_agent_tool_receipts_workspace_run_invocation",
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["workspace_id", "run_id", "action_id"],
            [
                "agent_action_requests.workspace_id",
                "agent_action_requests.run_id",
                "agent_action_requests.action_id",
            ],
            name="fk_agent_tool_receipts_workspace_run_action",
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["workspace_id", "run_id", "action_id", "decision_id"],
            [
                "agent_action_decisions.workspace_id",
                "agent_action_decisions.run_id",
                "agent_action_decisions.action_id",
                "agent_action_decisions.decision_id",
            ],
            name="fk_agent_tool_receipts_workspace_run_action_decision",
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["workspace_id"], ["workspaces.workspace_id"], ondelete="RESTRICT"
        ),
        sa.PrimaryKeyConstraint("receipt_id"),
        sa.UniqueConstraint(
            "workspace_id",
            "receipt_id",
            name="uq_agent_tool_receipts_workspace_receipt",
        ),
        sa.UniqueConstraint(
            "workspace_id",
            "action_id",
            "idempotency_key",
            name="uq_agent_tool_receipts_idempotency",
        ),
    )
    op.create_index(
        "ix_agent_tool_receipts_workspace_id",
        "agent_tool_receipts",
        ["workspace_id"],
    )
    op.create_index(
        "uq_agent_tool_receipts_success",
        "agent_tool_receipts",
        ["workspace_id", "action_id"],
        unique=True,
        postgresql_where=sa.text("status = 'succeeded'"),
    )
    op.create_index(
        "ix_agent_tool_receipts_action_created",
        "agent_tool_receipts",
        ["workspace_id", "action_id", "created_at", "receipt_id"],
    )


def downgrade() -> None:
    op.drop_constraint(
        "fk_agent_supervision_pending_action",
        "agent_supervision_sessions",
        type_="foreignkey",
    )
    op.drop_constraint(
        "fk_agent_action_requests_current_decision",
        "agent_action_requests",
        type_="foreignkey",
    )
    op.drop_table("agent_tool_receipts")
    op.drop_table("agent_action_decisions")
    op.drop_table("agent_action_requests")
    op.drop_table("agent_tool_invocations")

    op.drop_constraint(
        "ck_agent_run_events_type", "agent_run_events", type_="check"
    )
    op.create_check_constraint(
        "ck_agent_run_events_type",
        "agent_run_events",
        f"event_type IN ({_enum_check(_OLD_RUN_EVENT_TYPES)})",
    )

    op.drop_constraint(
        "ck_agent_supervision_single_pending_boundary",
        "agent_supervision_sessions",
        type_="check",
    )
    op.drop_constraint(
        "ck_agent_supervision_pending_action_state",
        "agent_supervision_sessions",
        type_="check",
    )
    op.drop_constraint(
        "ck_agent_supervision_pending_action_version",
        "agent_supervision_sessions",
        type_="check",
    )
    op.drop_constraint(
        "ck_agent_supervision_pending_action_pair",
        "agent_supervision_sessions",
        type_="check",
    )
    op.drop_column("agent_supervision_sessions", "pending_action_version")
    op.drop_column("agent_supervision_sessions", "pending_action_id")
