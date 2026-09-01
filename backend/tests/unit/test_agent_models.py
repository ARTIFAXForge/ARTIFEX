from __future__ import annotations

from collections.abc import Iterable

from sqlalchemy import BigInteger, CheckConstraint, ForeignKeyConstraint, UniqueConstraint
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.sql.schema import Table

import artifex.models as models
from artifex.models.agent import (
    AgentMessage,
    AgentMessageRole,
    AgentMessageType,
    AgentRun,
    AgentRunControlReceipt,
    AgentRunEvent,
    AgentRunEventType,
    AgentRunLease,
    AgentRunStatus,
    AgentSession,
    AgentSupervisionSession,
    AgentSupervisionStatus,
    AgentWorkspaceEventStream,
)
from artifex.models.agent_action import (
    AgentActionDecision,
    AgentActionRequest,
    AgentToolInvocation,
    AgentToolReceipt,
)
from artifex.models.base import Base, WorkspaceScoped


def _named_constraints(
    table: Table,
    constraint_type: type[CheckConstraint]
    | type[ForeignKeyConstraint]
    | type[UniqueConstraint],
) -> dict[str, CheckConstraint | ForeignKeyConstraint | UniqueConstraint]:
    return {
        constraint.name: constraint
        for constraint in table.constraints
        if isinstance(constraint, constraint_type) and constraint.name is not None
    }


def _column_names(columns: Iterable[object]) -> tuple[str, ...]:
    return tuple(column.name for column in columns)  # type: ignore[attr-defined]


def _target_names(constraint: ForeignKeyConstraint) -> tuple[str, ...]:
    return tuple(element.target_fullname for element in constraint.elements)


def test_agent_models_are_workspace_scoped_and_exported() -> None:
    expected = {
        "agent_sessions": AgentSession,
        "agent_runs": AgentRun,
        "agent_run_leases": AgentRunLease,
        "agent_supervision_sessions": AgentSupervisionSession,
        "agent_messages": AgentMessage,
        "agent_run_events": AgentRunEvent,
        "agent_run_control_receipts": AgentRunControlReceipt,
        "agent_workspace_event_streams": AgentWorkspaceEventStream,
        "agent_tool_invocations": AgentToolInvocation,
        "agent_action_requests": AgentActionRequest,
        "agent_action_decisions": AgentActionDecision,
        "agent_tool_receipts": AgentToolReceipt,
    }

    assert expected.keys() <= Base.metadata.tables.keys()
    for table_name, model in expected.items():
        assert issubclass(model, WorkspaceScoped)
        assert model.__table__ is Base.metadata.tables[table_name]
        assert model.__table__.c.workspace_id.nullable is False
        assert getattr(models, model.__name__) is model


def test_agent_enums_are_fail_closed_to_f1a_protocol_values() -> None:
    assert {status.value for status in AgentRunStatus} == {
        "queued",
        "running",
        "waiting_input",
        "waiting_decision",
        "paused",
        "completed",
        "failed",
        "manual_repair",
        "cancelling",
        "cancelled",
    }
    assert {status.value for status in AgentSupervisionStatus} == {
        "active",
        "pause_requested",
        "waiting_input",
        "waiting_decision",
        "paused",
        "completed",
        "failed",
        "manual_repair",
        "cancelled",
    }
    assert {role.value for role in AgentMessageRole} == {
        "user",
        "assistant",
        "system",
    }
    assert {message_type.value for message_type in AgentMessageType} == {
        "user_message",
        "assistant_message",
        "system_message",
        "input_request",
        "input_response",
    }
    assert {event_type.value for event_type in AgentRunEventType} == {
        "run.created",
        "run.started",
        "run.progress",
        "run.message_delta",
        "run.tool_called",
        "run.tool_result",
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
        "run.manual_repair_summary",
    }


def test_agent_run_enforces_tenant_idempotency_digest_and_authoritative_heads() -> None:
    table = AgentRun.__table__
    uniques = _named_constraints(table, UniqueConstraint)
    foreign_keys = _named_constraints(table, ForeignKeyConstraint)
    checks = _named_constraints(table, CheckConstraint)

    assert _column_names(
        uniques["uq_agent_runs_session_idempotency"].columns
    ) == ("workspace_id", "session_id", "request_idempotency_key")
    assert _column_names(
        uniques["uq_agent_runs_workspace_run_session"].columns
    ) == ("workspace_id", "run_id", "session_id")
    session_fk = foreign_keys["fk_agent_runs_workspace_session"]
    assert _column_names(session_fk.columns) == ("workspace_id", "session_id")
    assert _target_names(session_fk) == (
        "agent_sessions.workspace_id",
        "agent_sessions.session_id",
    )
    assert session_fk.ondelete == "CASCADE"

    assert table.c.request_idempotency_key.nullable is False
    assert table.c.request_digest.nullable is False
    assert table.c.request_digest.type.length == 64
    assert table.c.requested_reasoning_effort.nullable is True
    assert table.c.requested_reasoning_effort.type.length == 20
    assert table.c.effective_reasoning_effort.nullable is True
    assert table.c.effective_reasoning_effort.type.length == 20
    assert isinstance(table.c.budget_limits.type, JSONB)
    assert isinstance(table.c.budget_state.type, JSONB)
    assert {
        "ck_agent_runs_ask_me_mode",
        "ck_agent_runs_reasoning_effort",
        "ck_agent_runs_status",
        "ck_agent_runs_request_digest",
        "ck_agent_runs_event_head",
        "ck_agent_runs_checkpoint_head_tuple",
        "ck_agent_runs_recovery_count",
        "ck_agent_runs_terminal_state",
    } <= checks.keys()
    assert "^[0-9a-f]{64}$" in str(
        checks["ck_agent_runs_request_digest"].sqltext
    )
    reasoning_check = str(checks["ck_agent_runs_reasoning_effort"].sqltext)
    assert "requested_reasoning_effort" in reasoning_check
    assert "effective_reasoning_effort" in reasoning_check
    assert "requested_reasoning_effort = effective_reasoning_effort" in reasoning_check
    assert "'max'" in reasoning_check
    assert {index.name for index in table.indexes} == {
        "ix_agent_runs_workspace_id",
        "ix_agent_runs_recovery_due",
        "ix_agent_runs_session_created",
        "ix_agent_runs_status_updated",
    }


def test_agent_run_lease_enforces_full_fencing_identity_and_tenant_fk() -> None:
    table = AgentRunLease.__table__
    uniques = _named_constraints(table, UniqueConstraint)
    foreign_keys = _named_constraints(table, ForeignKeyConstraint)
    checks = _named_constraints(table, CheckConstraint)

    assert _column_names(
        uniques["uq_agent_run_leases_workspace_run"].columns
    ) == ("workspace_id", "run_id")
    run_fk = foreign_keys["fk_agent_run_leases_workspace_run"]
    assert _column_names(run_fk.columns) == ("workspace_id", "run_id")
    assert _target_names(run_fk) == (
        "agent_runs.workspace_id",
        "agent_runs.run_id",
    )
    assert run_fk.ondelete == "CASCADE"
    assert {
        "ck_agent_run_leases_attempt_count",
        "ck_agent_run_leases_active_shape",
        "ck_agent_run_leases_active_attempt",
        "ck_agent_run_leases_heartbeat_order",
        "ck_agent_run_leases_expiry_order",
    } <= checks.keys()
    assert set(table.c.keys()) == {
        "run_id",
        "locked_by",
        "locked_until",
        "attempt_count",
        "claimed_at",
        "heartbeat_at",
        "workspace_id",
    }
    assert {index.name for index in table.indexes} == {
        "ix_agent_run_leases_expiry",
        "ix_agent_run_leases_workspace_id",
    }
    expiry = next(
        index for index in table.indexes if index.name == "ix_agent_run_leases_expiry"
    )
    assert _column_names(expiry.columns) == ("locked_until", "run_id")
    assert "locked_by IS NOT NULL" in str(
        expiry.dialect_options["postgresql"]["where"]
    )


def test_agent_supervision_has_one_tenant_bound_controller_per_run() -> None:
    table = AgentSupervisionSession.__table__
    uniques = _named_constraints(table, UniqueConstraint)
    foreign_keys = _named_constraints(table, ForeignKeyConstraint)
    checks = _named_constraints(table, CheckConstraint)

    assert _column_names(
        uniques["uq_agent_supervision_sessions_run"].columns
    ) == ("run_id",)
    assert _column_names(
        uniques["uq_agent_supervision_workspace_session_run"].columns
    ) == ("workspace_id", "supervision_session_id", "run_id")
    run_fk = foreign_keys["fk_agent_supervision_workspace_run"]
    assert _column_names(run_fk.columns) == ("workspace_id", "run_id")
    assert _target_names(run_fk) == (
        "agent_runs.workspace_id",
        "agent_runs.run_id",
    )
    assert run_fk.ondelete == "CASCADE"
    pending_action_fk = foreign_keys["fk_agent_supervision_pending_action"]
    assert _column_names(pending_action_fk.columns) == (
        "workspace_id",
        "run_id",
        "pending_action_id",
    )
    assert _target_names(pending_action_fk) == (
        "agent_action_requests.workspace_id",
        "agent_action_requests.run_id",
        "agent_action_requests.action_id",
    )
    assert pending_action_fk.deferrable is True
    assert "pause_requested" in str(checks["ck_agent_supervision_status"].sqltext)
    assert {
        "ck_agent_supervision_pending_input_pair",
        "ck_agent_supervision_pending_input_state",
        "ck_agent_supervision_closed_state",
    } <= checks.keys()


def test_agent_message_enforces_ordered_idempotent_input_transcript() -> None:
    table = AgentMessage.__table__
    uniques = _named_constraints(table, UniqueConstraint)
    foreign_keys = _named_constraints(table, ForeignKeyConstraint)
    checks = _named_constraints(table, CheckConstraint)
    indexes = {index.name: index for index in table.indexes}

    assert _column_names(
        uniques["uq_agent_messages_session_sequence"].columns
    ) == ("workspace_id", "session_id", "sequence")
    assert _column_names(
        uniques["uq_agent_messages_session_idempotency"].columns
    ) == ("workspace_id", "session_id", "idempotency_key")
    run_fk = foreign_keys["fk_agent_messages_workspace_run_session"]
    assert _column_names(run_fk.columns) == (
        "workspace_id",
        "run_id",
        "session_id",
    )
    assert _target_names(run_fk) == (
        "agent_runs.workspace_id",
        "agent_runs.run_id",
        "agent_runs.session_id",
    )
    assert {
        "ck_agent_messages_content_hash",
        "ck_agent_messages_pending_input_shape",
        "ck_agent_messages_input_response_role",
        "ck_agent_messages_input_request_role",
    } <= checks.keys()
    pending_response = indexes["uq_agent_messages_pending_input_response"]
    assert pending_response.unique is True
    assert _column_names(pending_response.columns) == (
        "workspace_id",
        "run_id",
        "pending_input_id",
    )
    assert "message_type = 'input_response'" in str(
        pending_response.dialect_options["postgresql"]["where"]
    )


def test_agent_run_event_enforces_tenant_lineage_and_hash_chain() -> None:
    table = AgentRunEvent.__table__
    uniques = _named_constraints(table, UniqueConstraint)
    foreign_keys = _named_constraints(table, ForeignKeyConstraint)
    checks = _named_constraints(table, CheckConstraint)

    assert _column_names(uniques["uq_agent_run_events_run_sequence"].columns) == (
        "run_id",
        "sequence",
    )
    assert _column_names(uniques["uq_agent_run_events_run_hash"].columns) == (
        "run_id",
        "event_hash",
    )
    assert _column_names(
        uniques["uq_agent_run_events_workspace_stream_sequence"].columns
    ) == ("workspace_id", "stream_sequence")
    run_fk = foreign_keys["fk_agent_run_events_workspace_run_session"]
    assert _target_names(run_fk) == (
        "agent_runs.workspace_id",
        "agent_runs.run_id",
        "agent_runs.session_id",
    )
    supervision_fk = foreign_keys[
        "fk_agent_run_events_workspace_supervision_run"
    ]
    assert _target_names(supervision_fk) == (
        "agent_supervision_sessions.workspace_id",
        "agent_supervision_sessions.supervision_session_id",
        "agent_supervision_sessions.run_id",
    )
    assert table.c.event_hash.type.length == 64
    assert table.c.previous_event_hash.type.length == 64
    assert table.c.stream_sequence.nullable is False
    assert {
        "ck_agent_run_events_sequence",
        "ck_agent_run_events_event_hash",
        "ck_agent_run_events_previous_hash",
        "ck_agent_run_events_hash_chain",
        "ck_agent_run_events_actor_pair",
        "ck_agent_run_events_stream_sequence",
        "ck_agent_run_events_type",
    } <= checks.keys()


def test_agent_control_receipts_bind_one_request_to_one_run_command() -> None:
    table = AgentRunControlReceipt.__table__
    uniques = _named_constraints(table, UniqueConstraint)
    foreign_keys = _named_constraints(table, ForeignKeyConstraint)
    checks = _named_constraints(table, CheckConstraint)

    assert _column_names(
        uniques["uq_agent_run_control_receipts_idempotency"].columns
    ) == ("workspace_id", "run_id", "idempotency_key")
    assert _target_names(
        foreign_keys["fk_agent_run_control_receipts_workspace_run"]
    ) == ("agent_runs.workspace_id", "agent_runs.run_id")
    assert {
        "ck_agent_run_control_receipts_command_type",
        "ck_agent_run_control_receipts_request_digest",
        "ck_agent_run_control_receipts_event_sequence",
    } <= checks.keys()
    assert table.c.idempotency_key.type.length == 200
    assert table.c.request_digest.type.length == 64


def test_agent_workspace_event_stream_has_one_monotonic_head_per_workspace() -> None:
    table = AgentWorkspaceEventStream.__table__
    checks = _named_constraints(table, CheckConstraint)

    assert table.primary_key.columns.keys() == ["workspace_id"]
    assert table.c.head_sequence.nullable is False
    assert "ck_agent_workspace_event_streams_head_sequence" in checks


def test_agent_action_plane_binds_every_record_to_one_exact_run_lineage() -> None:
    invocation = AgentToolInvocation.__table__
    action = AgentActionRequest.__table__
    decision = AgentActionDecision.__table__
    receipt = AgentToolReceipt.__table__

    invocation_uniques = _named_constraints(invocation, UniqueConstraint)
    assert _column_names(
        invocation_uniques[
            "uq_agent_tool_invocations_workspace_run_invocation"
        ].columns
    ) == ("workspace_id", "run_id", "invocation_id")

    action_fks = _named_constraints(action, ForeignKeyConstraint)
    assert _target_names(
        action_fks["fk_agent_action_requests_workspace_run_invocation"]
    ) == (
        "agent_tool_invocations.workspace_id",
        "agent_tool_invocations.run_id",
        "agent_tool_invocations.invocation_id",
    )
    current_fk = action_fks["fk_agent_action_requests_current_decision"]
    assert _target_names(current_fk) == (
        "agent_action_decisions.workspace_id",
        "agent_action_decisions.run_id",
        "agent_action_decisions.action_id",
        "agent_action_decisions.decision_id",
    )
    assert current_fk.deferrable is True

    decision_fks = _named_constraints(decision, ForeignKeyConstraint)
    assert _target_names(
        decision_fks["fk_agent_action_decisions_workspace_run_action"]
    ) == (
        "agent_action_requests.workspace_id",
        "agent_action_requests.run_id",
        "agent_action_requests.action_id",
    )

    receipt_fks = _named_constraints(receipt, ForeignKeyConstraint)
    assert _target_names(
        receipt_fks["fk_agent_tool_receipts_workspace_run_invocation"]
    ) == (
        "agent_tool_invocations.workspace_id",
        "agent_tool_invocations.run_id",
        "agent_tool_invocations.invocation_id",
    )
    assert _target_names(
        receipt_fks["fk_agent_tool_receipts_workspace_run_action_decision"]
    ) == (
        "agent_action_decisions.workspace_id",
        "agent_action_decisions.run_id",
        "agent_action_decisions.action_id",
        "agent_action_decisions.decision_id",
    )
    assert receipt.c.output.type.none_as_null is True


def test_agent_invocation_authz_revision_uses_bigint_for_timestamp_revisions() -> None:
    column = AgentToolInvocation.__table__.c.authorization_snapshot_revision

    assert isinstance(column.type, BigInteger)
