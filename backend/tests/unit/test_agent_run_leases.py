from __future__ import annotations

import asyncio
from datetime import UTC, datetime, timedelta
from unittest.mock import AsyncMock, MagicMock

import pytest
from sqlalchemy.dialects import postgresql

from artifex.models.agent import (
    AgentMessage,
    AgentMessageType,
    AgentRun,
    AgentRunEvent,
    AgentRunLease,
    AgentRunStatus,
    AgentSession,
    AgentSupervisionSession,
    AgentSupervisionStatus,
)
from artifex.models.agent_action import AgentActionRequest, AgentActionStatus
from artifex.storage.postgres.agent import (
    AgentControlRepository,
    AgentAttemptOutcome,
    AgentRunLeaseIntegrityError,
    AgentRunLeaseRepository,
    AgentRunSettlementConflictError,
    CheckpointHead,
    RunLeaseClaim,
    RunWakeupDisposition,
)


NOW = datetime(2026, 8, 13, 12, tzinfo=UTC)


def _run(*, status: str = AgentRunStatus.QUEUED.value) -> AgentRun:
    return AgentRun(
        run_id="agrun_001",
        workspace_id="ws_001",
        session_id="agsess_001",
        created_by_actor_type="user",
        created_by_actor_id="user_001",
        workflow_name="person_job_matching",
        workflow_version="1",
        purpose="test",
        requested_mode="ask_me",
        effective_mode="ask_me",
        status=status,
        state_version=0,
        request_idempotency_key="idem_001",
        request_digest="a" * 64,
        budget_limits={},
        budget_state={},
        event_sequence=1,
        last_event_hash="b" * 64,
        next_attempt_at=NOW,
        recovery_count=0,
        created_at=NOW,
        updated_at=NOW,
    )


def _supervision() -> AgentSupervisionSession:
    return AgentSupervisionSession(
        supervision_session_id="agsup_001",
        workspace_id="ws_001",
        run_id="agrun_001",
        requested_mode="ask_me",
        effective_mode="ask_me",
        status="active",
        command_sequence=0,
        created_at=NOW,
        updated_at=NOW,
    )


def _session() -> AgentSession:
    return AgentSession(
        session_id="agsess_001",
        workspace_id="ws_001",
        owner_actor_type="user",
        owner_actor_id="user_001",
        title="test",
        message_sequence=1,
        created_at=NOW,
        updated_at=NOW,
    )


def _lease(
    *,
    worker_id: str | None = None,
    attempt_count: int = 0,
    locked_until: datetime | None = None,
) -> AgentRunLease:
    active = worker_id is not None
    return AgentRunLease(
        run_id="agrun_001",
        workspace_id="ws_001",
        locked_by=worker_id,
        locked_until=locked_until,
        attempt_count=attempt_count,
        claimed_at=NOW - timedelta(minutes=1) if active else None,
        heartbeat_at=NOW - timedelta(seconds=30) if active else None,
    )


def _repository(
    *scalar_results: object,
) -> tuple[AgentRunLeaseRepository, MagicMock]:
    session = MagicMock()
    # Boundary settlement performs one final optional preference lookup before
    # it appends the durable notification. Existing cases omit a preference,
    # so the shared fake supplies that explicit None after control rows.
    session.scalar = AsyncMock(side_effect=(*scalar_results, None))
    action_result = MagicMock()
    action_result.all.return_value = ()
    session.scalars = AsyncMock(return_value=action_result)
    session.execute = AsyncMock()
    return AgentRunLeaseRepository(session), session


def _classification_repository(
    row: object | None,
) -> tuple[AgentRunLeaseRepository, MagicMock]:
    session = MagicMock()
    session.execute = AsyncMock()
    result = MagicMock()
    result.one_or_none.return_value = row
    session.execute.return_value = result
    return AgentRunLeaseRepository(session), session


def _compile(statement: object) -> str:
    return str(
        statement.compile(  # type: ignore[attr-defined]
            dialect=postgresql.dialect(),
            compile_kwargs={"literal_binds": True},
        )
    )


def test_run_bundle_initializes_due_time_and_inactive_lease_row() -> None:
    session = MagicMock()
    session.flush = AsyncMock()
    run = _run()
    run.next_attempt_at = None

    asyncio.run(
        AgentControlRepository(session).add_run_bundle(
            run=run,
            supervision=_supervision(),
            message=MagicMock(),
            first_event=MagicMock(),
        )
    )

    assert run.next_attempt_at == NOW
    lease = next(
        call.args[0]
        for call in session.add.call_args_list
        if isinstance(call.args[0], AgentRunLease)
    )
    assert lease.workspace_id == run.workspace_id
    assert lease.run_id == run.run_id
    assert lease.attempt_count == 0
    assert lease.locked_by is None
    assert session.flush.await_count == 2


def test_run_lease_readiness_probe_is_read_only_and_fail_closed() -> None:
    ready_session = MagicMock()
    ready_session.execute = AsyncMock()
    ready = asyncio.run(AgentRunLeaseRepository(ready_session).probe_schema_readiness())
    assert ready is True
    statement = ready_session.execute.await_args.args[0]
    assert "agent_run_leases" in str(statement)
    assert "next_attempt_at" in str(statement)

    failed_session = MagicMock()
    failed_session.execute = AsyncMock(side_effect=RuntimeError("missing table"))
    failed = asyncio.run(
        AgentRunLeaseRepository(failed_session).probe_schema_readiness()
    )
    assert failed is False


def test_invalidate_waiting_actions_locks_rows_and_increments_version() -> None:
    action = AgentActionRequest(
        action_id="action_001",
        workspace_id="ws_001",
        run_id="agrun_001",
        invocation_id="invocation_001",
        action_version=1,
        action_digest="a" * 64,
        action_payload={},
        input_digest="b" * 64,
        safe_summary={},
        status=AgentActionStatus.WAITING_DECISION.value,
        row_version=2,
        created_at=NOW,
        updated_at=NOW,
    )
    repository, session = _repository()
    result = MagicMock()
    result.all.return_value = (action,)
    session.scalars.return_value = result

    invalidated = asyncio.run(
        repository.invalidate_waiting_actions_for_run(
            workspace_id="ws_001",
            run_id="agrun_001",
            now=NOW,
        )
    )

    assert invalidated == ("action_001",)
    assert action.status == AgentActionStatus.INVALIDATED.value
    assert action.row_version == 3
    assert action.updated_at == NOW
    statement = session.scalars.await_args.args[0]
    assert "agent_action_requests.status = 'waiting_decision'" in _compile(statement)
    assert statement._for_update_arg is not None


def test_claim_runnable_run_uses_stable_locks_and_database_clock() -> None:
    run = _run()
    supervision = _supervision()
    lease = _lease()
    repository, session = _repository(run, supervision, lease, NOW)

    claim = asyncio.run(
        repository.claim_runnable_run(
            workspace_id="ws_001",
            run_id="agrun_001",
            worker_id="agent-worker-1",
            lease_duration=timedelta(minutes=5),
        )
    )

    assert isinstance(claim, RunLeaseClaim)
    assert claim.worker_id == "agent-worker-1"
    assert claim.attempt_count == 1
    assert claim.locked_until == NOW + timedelta(minutes=5)
    assert claim.reclaimed is False
    assert claim.checkpoint_head is None
    assert claim.supervision_status is AgentSupervisionStatus.ACTIVE
    assert run.status == AgentRunStatus.RUNNING.value
    assert run.state_version == 1
    assert lease.locked_by == "agent-worker-1"
    assert lease.claimed_at == NOW
    started = next(
        call.args[0]
        for call in session.add.call_args_list
        if isinstance(call.args[0], AgentRunEvent)
    )
    assert started.event_type == "run.started"
    assert started.payload["status"] == AgentRunStatus.RUNNING.value
    assert started.payload["attempt_count"] == 1
    statement = session.scalar.await_args_list[0].args[0]
    compiled = _compile(statement)
    assert statement._for_update_arg is not None
    assert statement._for_update_arg.skip_locked is True
    assert "agent_runs.workspace_id = 'ws_001'" in compiled
    assert "agent_runs.run_id = 'agrun_001'" in compiled
    assert "agent_runs.status IN ('queued', 'running', 'cancelling')" in compiled
    assert "agent_runs.next_attempt_at <= CURRENT_TIMESTAMP(6)" in compiled
    assert "ORDER BY agent_runs.next_attempt_at" in compiled
    for call in session.scalar.await_args_list[1:3]:
        assert call.args[0]._for_update_arg is not None


def test_recovery_scan_only_claims_due_runnable_expired_leases() -> None:
    run = _run(status=AgentRunStatus.RUNNING.value)
    lease = _lease(
        worker_id="old-worker",
        attempt_count=3,
        locked_until=NOW - timedelta(seconds=1),
    )
    repository, session = _repository(run, _supervision(), lease, NOW)

    claim = asyncio.run(
        repository.claim_recoverable_run(
            worker_id="new-worker",
            lease_duration=timedelta(minutes=5),
        )
    )

    assert claim is not None
    assert claim.reclaimed is True
    assert claim.attempt_count == 4
    assert claim.recovery_count == 1
    assert run.recovery_count == 1
    assert run.state_version == 1
    started = next(
        call.args[0]
        for call in session.add.call_args_list
        if isinstance(call.args[0], AgentRunEvent)
    )
    assert started.event_type == "run.started"
    assert started.payload["recovered"] is True
    assert started.payload["reclaimed"] is True
    compiled = _compile(session.scalar.await_args_list[0].args[0])
    assert "JOIN agent_run_leases" in compiled
    assert "agent_run_leases.locked_until IS NULL" in compiled
    assert "agent_run_leases.locked_until <= CURRENT_TIMESTAMP(6)" in compiled
    assert "agent_runs.status IN ('queued', 'running', 'cancelling')" in compiled
    assert "agent_runs.recovery_count < 10" in compiled
    assert session.scalar.await_args_list[0].args[0]._for_update_arg.skip_locked is True


def test_recovery_claim_enforces_max_recoveries_before_replacing_owner() -> None:
    run = _run(status=AgentRunStatus.RUNNING.value)
    run.recovery_count = 3
    lease = _lease(
        worker_id="expired-worker",
        attempt_count=4,
        locked_until=NOW - timedelta(seconds=1),
    )
    repository, _ = _repository(run, _supervision(), lease, NOW)

    claim = asyncio.run(
        repository.claim_runnable_run(
            workspace_id="ws_001",
            run_id="agrun_001",
            worker_id="new-worker",
            lease_duration=timedelta(minutes=5),
            max_recoveries=3,
        )
    )

    assert claim is None
    assert run.recovery_count == 3
    assert lease.locked_by == "expired-worker"
    assert lease.attempt_count == 4


def test_claim_refuses_an_unexpired_owner_without_overwriting_it() -> None:
    run = _run(status=AgentRunStatus.RUNNING.value)
    lease = _lease(
        worker_id="active-worker",
        attempt_count=2,
        locked_until=NOW + timedelta(minutes=1),
    )
    repository, _ = _repository(run, _supervision(), lease, NOW)

    claim = asyncio.run(
        repository.claim_runnable_run(
            workspace_id="ws_001",
            run_id="agrun_001",
            worker_id="other-worker",
            lease_duration=timedelta(minutes=5),
        )
    )

    assert claim is None
    assert lease.locked_by == "active-worker"
    assert lease.attempt_count == 2


def test_classify_wakeup_run_returns_claimable_from_one_read_only_snapshot() -> None:
    run = _run(status=AgentRunStatus.RUNNING.value)
    supervision = _supervision()
    lease = _lease(attempt_count=0)
    repository, session = _classification_repository(
        (run, supervision, lease, NOW),
    )

    classification = asyncio.run(
        repository.classify_wakeup_run(
            workspace_id="ws_001",
            run_id="agrun_001",
            max_recoveries=3,
        )
    )

    assert classification.disposition is RunWakeupDisposition.CLAIMABLE
    assert classification.status is AgentRunStatus.RUNNING
    assert classification.supervision_status is AgentSupervisionStatus.ACTIVE
    assert classification.active_worker_id is None
    assert classification.recovery_limit_reached is False
    statement = session.execute.await_args.args[0]
    compiled = _compile(statement)
    assert "LEFT OUTER JOIN agent_supervision_sessions" in compiled
    assert "LEFT OUTER JOIN agent_run_leases" in compiled
    assert "CURRENT_TIMESTAMP(6)" in compiled
    assert statement._for_update_arg is None


@pytest.mark.parametrize("active", (True, False))
def test_classify_wakeup_run_groups_active_and_not_due_without_mutation(
    active: bool,
) -> None:
    run = _run(status=AgentRunStatus.RUNNING.value)
    lease = _lease(
        worker_id="active-worker" if active else None,
        attempt_count=1 if active else 0,
        locked_until=NOW + timedelta(minutes=1) if active else None,
    )
    if not active:
        run.next_attempt_at = NOW + timedelta(minutes=1)
    repository, _ = _classification_repository((run, _supervision(), lease, NOW))

    classification = asyncio.run(
        repository.classify_wakeup_run(
            workspace_id="ws_001",
            run_id="agrun_001",
        )
    )

    assert classification.disposition is RunWakeupDisposition.ACTIVE_OR_NOT_DUE
    assert classification.active_worker_id == ("active-worker" if active else None)
    assert lease.locked_by == ("active-worker" if active else None)


def test_classify_wakeup_run_distinguishes_terminal_or_waiting_and_missing() -> None:
    paused_run = _run(status=AgentRunStatus.PAUSED.value)
    paused_run.next_attempt_at = None
    paused_supervision = _supervision()
    paused_supervision.status = AgentSupervisionStatus.PAUSED.value
    paused_repository, _ = _classification_repository(
        (paused_run, paused_supervision, _lease(), NOW),
    )

    paused = asyncio.run(
        paused_repository.classify_wakeup_run(
            workspace_id="ws_001",
            run_id="agrun_001",
        )
    )

    assert paused.disposition is RunWakeupDisposition.TERMINAL_OR_WAITING
    assert paused.status is AgentRunStatus.PAUSED

    missing_repository, _ = _classification_repository(None)
    missing = asyncio.run(
        missing_repository.classify_wakeup_run(
            workspace_id="ws_001",
            run_id="agrun_missing",
        )
    )
    assert missing.disposition is RunWakeupDisposition.MISSING
    assert missing.status is None
    assert missing.attempt_count is None

    incomplete_repository, _ = _classification_repository(
        (_run(), None, _lease(), NOW),
    )
    with pytest.raises(AgentRunLeaseIntegrityError, match="supervision session"):
        asyncio.run(
            incomplete_repository.classify_wakeup_run(
                workspace_id="ws_001",
                run_id="agrun_001",
            )
        )


def test_classify_wakeup_run_exposes_recovery_limit_without_reclaiming() -> None:
    run = _run(status=AgentRunStatus.RUNNING.value)
    run.recovery_count = 3
    lease = _lease(attempt_count=3)
    repository, _ = _classification_repository((run, _supervision(), lease, NOW))

    classification = asyncio.run(
        repository.classify_wakeup_run(
            workspace_id="ws_001",
            run_id="agrun_001",
            max_recoveries=3,
        )
    )

    assert classification.disposition is RunWakeupDisposition.RECOVERY_EXHAUSTED
    assert classification.recovery_limit_reached is True
    assert classification.recovery_count == 3


def test_renew_uses_exact_unexpired_fencing_identity() -> None:
    repository, session = _repository(NOW)
    result = MagicMock(rowcount=1)
    session.execute.return_value = result

    renewed = asyncio.run(
        repository.renew_run_lease(
            workspace_id="ws_001",
            run_id="agrun_001",
            worker_id="agent-worker-1",
            attempt_count=2,
            lease_duration=timedelta(minutes=5),
        )
    )

    assert renewed is True
    compiled = _compile(session.execute.await_args.args[0])
    assert "agent_run_leases.workspace_id = 'ws_001'" in compiled
    assert "agent_run_leases.run_id = 'agrun_001'" in compiled
    assert "agent_run_leases.locked_by = 'agent-worker-1'" in compiled
    assert "agent_run_leases.attempt_count = 2" in compiled
    assert "agent_run_leases.locked_until >" in compiled


def test_validate_and_release_require_the_exact_active_attempt() -> None:
    run = _run(status=AgentRunStatus.RUNNING.value)
    lease = _lease(
        worker_id="agent-worker-1",
        attempt_count=2,
        locked_until=NOW + timedelta(minutes=1),
    )
    repository, session = _repository(run, _supervision(), lease, NOW)

    active = asyncio.run(
        repository.validate_run_lease(
            workspace_id="ws_001",
            run_id="agrun_001",
            worker_id="agent-worker-1",
            attempt_count=2,
        )
    )

    assert active is not None
    assert active.attempt_count == 2
    lease_statement = session.scalar.await_args_list[2].args[0]
    compiled = _compile(lease_statement)
    assert "agent_run_leases.locked_by = 'agent-worker-1'" in compiled
    assert "agent_run_leases.attempt_count = 2" in compiled

    release_repository, _ = _repository(run, _supervision(), lease, NOW)
    released = asyncio.run(
        release_repository.release_run_lease(
            workspace_id="ws_001",
            run_id="agrun_001",
            worker_id="agent-worker-1",
            attempt_count=2,
        )
    )
    assert released is True
    assert lease.locked_by is None
    assert lease.locked_until is None
    assert lease.claimed_at is None
    assert lease.heartbeat_at is None
    assert lease.attempt_count == 2


def test_validate_returns_none_when_exact_lease_row_no_longer_exists() -> None:
    repository, session = _repository(_run(), _supervision(), None)

    active = asyncio.run(
        repository.validate_run_lease(
            workspace_id="ws_001",
            run_id="agrun_001",
            worker_id="old-worker",
            attempt_count=1,
        )
    )

    assert active is None
    assert session.scalar.await_count == 3


@pytest.mark.parametrize(
    (
        "outcome",
        "initial_run_status",
        "initial_supervision_status",
        "error_code",
        "expected_run_status",
        "expected_supervision_status",
        "terminal",
    ),
    (
        (
            AgentAttemptOutcome.FAILED,
            AgentRunStatus.RUNNING,
            AgentSupervisionStatus.ACTIVE,
            "AGENT_ATTEMPT_FAILED",
            AgentRunStatus.FAILED,
            AgentSupervisionStatus.FAILED,
            True,
        ),
        (
            AgentAttemptOutcome.PAUSED,
            AgentRunStatus.RUNNING,
            AgentSupervisionStatus.PAUSE_REQUESTED,
            None,
            AgentRunStatus.PAUSED,
            AgentSupervisionStatus.PAUSED,
            False,
        ),
        (
            AgentAttemptOutcome.CANCELLED,
            AgentRunStatus.CANCELLING,
            AgentSupervisionStatus.ACTIVE,
            None,
            AgentRunStatus.CANCELLED,
            AgentSupervisionStatus.CANCELLED,
            True,
        ),
        (
            AgentAttemptOutcome.MANUAL_REPAIR,
            AgentRunStatus.RUNNING,
            AgentSupervisionStatus.ACTIVE,
            "AGENT_REQUIRES_REPAIR",
            AgentRunStatus.MANUAL_REPAIR,
            AgentSupervisionStatus.MANUAL_REPAIR,
            True,
        ),
    ),
)
def test_settle_run_attempt_atomically_updates_control_state_and_clears_lease(
    outcome: AgentAttemptOutcome,
    initial_run_status: AgentRunStatus,
    initial_supervision_status: AgentSupervisionStatus,
    error_code: str | None,
    expected_run_status: AgentRunStatus,
    expected_supervision_status: AgentSupervisionStatus,
    terminal: bool,
) -> None:
    run = _run(status=initial_run_status.value)
    supervision = _supervision()
    supervision.status = initial_supervision_status.value
    lease = _lease(
        worker_id="agent-worker-1",
        attempt_count=2,
        locked_until=NOW + timedelta(minutes=1),
    )
    repository, session = _repository(run, supervision, lease, NOW)

    settled = asyncio.run(
        repository.settle_run_attempt(
            workspace_id="ws_001",
            run_id="agrun_001",
            worker_id="agent-worker-1",
            attempt_count=2,
            outcome=outcome,
            budget_state={"steps": 4, "tool_calls": 1},
            error_code=error_code,
        )
    )

    assert settled is not None
    assert settled.outcome is outcome
    assert settled.status is expected_run_status
    assert settled.supervision_status is expected_supervision_status
    assert settled.settled_at == NOW
    assert run.status == expected_run_status.value
    assert supervision.status == expected_supervision_status.value
    assert run.budget_state == {"steps": 4, "tool_calls": 1}
    assert run.next_attempt_at is None
    assert run.state_version == 1
    assert run.finished_at == (NOW if terminal else None)
    assert supervision.closed_at == (NOW if terminal else None)
    assert run.terminal_reason == (outcome.value if terminal else None)
    assert run.error_code == error_code
    assert lease.locked_by is None
    assert lease.locked_until is None
    assert lease.attempt_count == 2
    entities = [
        call.args[0].column_descriptions[0]["entity"]
        for call in session.scalar.await_args_list[:3]
    ]
    assert entities == [AgentRun, AgentSupervisionSession, AgentRunLease]
    event = next(
        call.args[0]
        for call in session.add.call_args_list
        if isinstance(call.args[0], AgentRunEvent)
    )
    assert event.event_type == {
        AgentAttemptOutcome.FAILED: "run.failed",
        AgentAttemptOutcome.PAUSED: "run.paused",
        AgentAttemptOutcome.CANCELLED: "run.cancelled",
        AgentAttemptOutcome.MANUAL_REPAIR: "run.manual_repair",
    }[outcome]
    assert event.payload["status"] == expected_run_status.value


def test_cancelled_attempt_invalidates_waiting_action_in_settlement_transaction() -> None:
    run = _run(status=AgentRunStatus.CANCELLING.value)
    supervision = _supervision()
    supervision.pending_action_id = "action_001"
    supervision.pending_action_version = 1
    lease = _lease(
        worker_id="agent-worker-1",
        attempt_count=2,
        locked_until=NOW + timedelta(minutes=1),
    )
    action = AgentActionRequest(
        action_id="action_001",
        workspace_id="ws_001",
        run_id="agrun_001",
        invocation_id="invocation_001",
        action_version=1,
        action_digest="a" * 64,
        action_payload={},
        input_digest="b" * 64,
        safe_summary={},
        status=AgentActionStatus.WAITING_DECISION.value,
        row_version=1,
        created_at=NOW,
        updated_at=NOW,
    )
    repository, session = _repository(run, supervision, lease, NOW)
    action_result = MagicMock()
    action_result.all.return_value = (action,)
    session.scalars.return_value = action_result

    settled = asyncio.run(
        repository.settle_run_attempt(
            workspace_id="ws_001",
            run_id="agrun_001",
            worker_id="agent-worker-1",
            attempt_count=2,
            outcome=AgentAttemptOutcome.CANCELLED,
            budget_state={"steps": 1},
        )
    )

    assert settled is not None
    assert action.status == AgentActionStatus.INVALIDATED.value
    assert action.row_version == 2
    event = next(
        call.args[0]
        for call in session.add.call_args_list
        if isinstance(call.args[0], AgentRunEvent)
    )
    assert event.payload["invalidated_action_ids"] == ["action_001"]


def test_settle_retry_schedules_next_attempt_and_preserves_nonterminal_shape() -> None:
    run = _run(status=AgentRunStatus.RUNNING.value)
    supervision = _supervision()
    lease = _lease(
        worker_id="agent-worker-1",
        attempt_count=2,
        locked_until=NOW + timedelta(minutes=1),
    )
    retry_at = NOW + timedelta(minutes=5)
    repository, session = _repository(run, supervision, lease, NOW)

    settled = asyncio.run(
        repository.settle_run_attempt(
            workspace_id="ws_001",
            run_id="agrun_001",
            worker_id="agent-worker-1",
            attempt_count=2,
            outcome=AgentAttemptOutcome.RETRY,
            budget_state={"steps": 2},
            retry_at=retry_at,
            error_code="TRANSIENT_PROVIDER_ERROR",
            max_recoveries=3,
        )
    )

    assert settled is not None
    assert settled.outcome is AgentAttemptOutcome.RETRY
    assert run.status == AgentRunStatus.QUEUED.value
    assert supervision.status == AgentSupervisionStatus.ACTIVE.value
    assert run.next_attempt_at == retry_at
    assert run.finished_at is None
    assert run.terminal_reason is None
    assert run.error_code == "TRANSIENT_PROVIDER_ERROR"
    assert lease.locked_by is None
    event = next(
        call.args[0]
        for call in session.add.call_args_list
        if isinstance(call.args[0], AgentRunEvent)
    )
    assert event.event_type == "run.retry_scheduled"
    assert event.payload["retry_at"] == retry_at.isoformat()


def test_waiting_input_settlement_projects_message_event_and_releases_lease() -> None:
    run = _run(status=AgentRunStatus.RUNNING.value)
    run.checkpoint_head_namespace = "run:agrun_001:attempt:2"
    run.checkpoint_head_id = "checkpoint_004"
    run.checkpoint_head_attempt = 2
    run.checkpoint_head_version = 4
    supervision = _supervision()
    lease = _lease(
        worker_id="agent-worker-1",
        attempt_count=2,
        locked_until=NOW + timedelta(minutes=1),
    )
    session_record = _session()
    repository, db_session = _repository(
        run,
        supervision,
        lease,
        NOW,
        session_record,
    )

    settled = asyncio.run(
        repository.settle_run_attempt(
            workspace_id="ws_001",
            run_id="agrun_001",
            worker_id="agent-worker-1",
            attempt_count=2,
            outcome=AgentAttemptOutcome.WAITING_INPUT,
            budget_state={"steps": 1},
            pending_input={
                "pending_input_id": "input_001",
                "pending_input_version": 1,
                "questions": [
                    {
                        "question_id": "target_job",
                        "prompt": "目标岗位是什么？",
                        "options": [],
                    }
                ],
            },
            checkpoint_head_version=4,
        )
    )

    assert settled is not None
    assert settled.outcome is AgentAttemptOutcome.WAITING_INPUT
    assert run.status == AgentRunStatus.WAITING_INPUT.value
    assert run.next_attempt_at is None
    assert supervision.status == AgentSupervisionStatus.WAITING_INPUT.value
    assert supervision.pending_input_id == "input_001"
    assert supervision.pending_input_version == 1
    assert lease.locked_by is None
    assert session_record.message_sequence == 2
    message = next(
        call.args[0]
        for call in db_session.add.call_args_list
        if isinstance(call.args[0], AgentMessage)
    )
    event = next(
        call.args[0]
        for call in db_session.add.call_args_list
        if isinstance(call.args[0], AgentRunEvent)
    )
    assert message.message_type == AgentMessageType.INPUT_REQUEST.value
    assert message.pending_input_id == "input_001"
    assert message.content["checkpoint_version"] == 4
    assert event.event_type == "run.input_requested"
    assert "questions" not in event.payload
    assert event.payload["content_hash"] == message.content_hash
    assert run.last_event_hash == event.event_hash


def test_completed_settlement_projects_assistant_message_and_event() -> None:
    run = _run(status=AgentRunStatus.RUNNING.value)
    run.checkpoint_head_namespace = "run:agrun_001:attempt:2"
    run.checkpoint_head_id = "checkpoint_005"
    run.checkpoint_head_attempt = 2
    run.checkpoint_head_version = 5
    supervision = _supervision()
    lease = _lease(
        worker_id="agent-worker-1",
        attempt_count=2,
        locked_until=NOW + timedelta(minutes=1),
    )
    repository, db_session = _repository(
        run,
        supervision,
        lease,
        NOW,
        _session(),
    )

    settled = asyncio.run(
        repository.settle_run_attempt(
            workspace_id="ws_001",
            run_id="agrun_001",
            worker_id="agent-worker-1",
            attempt_count=2,
            outcome=AgentAttemptOutcome.COMPLETED,
            budget_state={"steps": 2},
            checkpoint_head_version=5,
            final_response="分析已完成。",
        )
    )

    assert settled is not None
    assert settled.status is AgentRunStatus.COMPLETED
    message = next(
        call.args[0]
        for call in db_session.add.call_args_list
        if isinstance(call.args[0], AgentMessage)
    )
    event = next(
        call.args[0]
        for call in db_session.add.call_args_list
        if isinstance(call.args[0], AgentRunEvent)
    )
    assert message.message_type == AgentMessageType.ASSISTANT_MESSAGE.value
    assert message.content == {"text": "分析已完成。"}
    assert event.event_type == "run.completed"
    assert event.payload["content_hash"] == message.content_hash
    assert run.event_sequence == 2
    assert run.last_event_hash == event.event_hash


def test_completed_settlement_requires_checkpoint_bound_assistant_response() -> None:
    repository, session = _repository()

    with pytest.raises(ValueError, match="requires final_response"):
        asyncio.run(
            repository.settle_run_attempt(
                workspace_id="ws_001",
                run_id="agrun_001",
                worker_id="agent-worker-1",
                attempt_count=1,
                outcome=AgentAttemptOutcome.COMPLETED,
                budget_state={},
            )
        )

    session.scalar.assert_not_awaited()


def test_retry_at_recovery_limit_is_atomically_settled_as_manual_repair() -> None:
    run = _run(status=AgentRunStatus.RUNNING.value)
    run.recovery_count = 3
    supervision = _supervision()
    lease = _lease(
        worker_id="agent-worker-1",
        attempt_count=4,
        locked_until=NOW + timedelta(minutes=1),
    )
    repository, session = _repository(run, supervision, lease, NOW)

    settled = asyncio.run(
        repository.settle_run_attempt(
            workspace_id="ws_001",
            run_id="agrun_001",
            worker_id="agent-worker-1",
            attempt_count=4,
            outcome=AgentAttemptOutcome.RETRY,
            budget_state={"steps": 9},
            retry_at=NOW + timedelta(minutes=1),
            max_recoveries=3,
        )
    )

    assert settled is not None
    assert settled.requested_outcome is AgentAttemptOutcome.RETRY
    assert settled.outcome is AgentAttemptOutcome.MANUAL_REPAIR
    assert run.status == AgentRunStatus.MANUAL_REPAIR.value
    assert supervision.status == AgentSupervisionStatus.MANUAL_REPAIR.value
    assert run.error_code == "AGENT_RUN_RECOVERY_EXHAUSTED"
    assert run.terminal_reason == "recovery_limit_exceeded"
    assert run.next_attempt_at is None
    assert run.finished_at == NOW
    assert lease.locked_by is None
    event = next(
        call.args[0]
        for call in session.add.call_args_list
        if isinstance(call.args[0], AgentRunEvent)
    )
    assert event.event_type == "run.manual_repair"


def test_exhausted_recovery_reconciles_expired_owner_without_worker_fence() -> None:
    run = _run(status=AgentRunStatus.RUNNING.value)
    run.recovery_count = 3
    run.budget_state = {"steps": 8}
    supervision = _supervision()
    lease = _lease(
        worker_id="crashed-worker",
        attempt_count=4,
        locked_until=NOW - timedelta(seconds=1),
    )
    repository, session = _repository(run, supervision, lease, NOW)

    settled = asyncio.run(
        repository.settle_exhausted_recovery(
            workspace_id="ws_001",
            run_id="agrun_001",
            max_recoveries=3,
        )
    )

    assert settled is not None
    assert settled.outcome is AgentAttemptOutcome.MANUAL_REPAIR
    assert settled.attempt_count == 4
    assert settled.recovery_count == 3
    assert run.status == AgentRunStatus.MANUAL_REPAIR.value
    assert supervision.status == AgentSupervisionStatus.MANUAL_REPAIR.value
    assert run.next_attempt_at is None
    assert run.finished_at == NOW
    assert supervision.closed_at == NOW
    assert run.error_code == "AGENT_RUN_RECOVERY_EXHAUSTED"
    assert run.terminal_reason == "recovery_limit_exceeded"
    assert run.budget_state == {"steps": 8}
    assert lease.locked_by is None
    assert lease.locked_until is None
    assert lease.attempt_count == 4
    event = next(
        call.args[0]
        for call in session.add.call_args_list
        if isinstance(call.args[0], AgentRunEvent)
    )
    assert event.event_type == "run.manual_repair"
    assert event.payload["recovery_count"] == 3
    entities = [
        call.args[0].column_descriptions[0]["entity"]
        for call in session.scalar.await_args_list[:3]
    ]
    assert entities == [AgentRun, AgentSupervisionSession, AgentRunLease]
    for call in session.scalar.await_args_list[:3]:
        assert call.args[0]._for_update_arg is not None


def test_manual_repair_summary_is_idempotent_and_replayable() -> None:
    run = _run(status=AgentRunStatus.MANUAL_REPAIR.value)
    run.error_code = "AGENT_RUN_RECOVERY_EXHAUSTED"
    run.terminal_reason = "recovery_limit_exceeded"
    supervision = _supervision()
    supervision.status = AgentSupervisionStatus.MANUAL_REPAIR.value
    lease = _lease(attempt_count=4)
    session_projection = _session()
    repository, session = _repository(
        run,
        supervision,
        lease,
        NOW,
        session_projection,
        None,
    )

    published = asyncio.run(
        repository.append_manual_repair_summary(
            workspace_id="ws_001",
            run_id="agrun_001",
            summary="失败信息：AGENT_RUN_RECOVERY_EXHAUSTED\n失败原因：自动恢复耗尽。",
        )
    )

    assert published is True
    assert session_projection.message_sequence == 2
    message = next(
        call.args[0]
        for call in session.add.call_args_list
        if isinstance(call.args[0], AgentMessage)
    )
    event = next(
        call.args[0]
        for call in session.add.call_args_list
        if isinstance(call.args[0], AgentRunEvent)
    )
    assert message.message_type == AgentMessageType.ASSISTANT_MESSAGE.value
    assert message.content["text"].startswith("失败信息：")
    assert event.event_type == "run.manual_repair_summary"
    assert event.payload["message_id"] == message.message_id
    assert event.payload["error_code"] == run.error_code
    assert run.state_version == 1


def test_recovery_sweep_selects_and_reconciles_exhausted_expired_run() -> None:
    run = _run(status=AgentRunStatus.RUNNING.value)
    run.recovery_count = 3
    supervision = _supervision()
    lease = _lease(
        worker_id="crashed-worker",
        attempt_count=4,
        locked_until=NOW - timedelta(seconds=1),
    )
    repository, session = _repository(
        run,
        run,
        supervision,
        lease,
        NOW,
    )

    settled = asyncio.run(
        repository.settle_next_exhausted_recovery(max_recoveries=3)
    )

    assert settled is not None
    assert settled.outcome is AgentAttemptOutcome.MANUAL_REPAIR
    assert run.status == AgentRunStatus.MANUAL_REPAIR.value
    selection = session.scalar.await_args_list[0].args[0]
    compiled = _compile(selection)
    assert "JOIN agent_run_leases" in compiled
    assert "agent_runs.recovery_count >= 3" in compiled
    assert "agent_run_leases.locked_until <= CURRENT_TIMESTAMP(6)" in compiled
    assert selection._for_update_arg.skip_locked is True


@pytest.mark.parametrize(
    ("run_status", "recovery_count", "locked_until"),
    (
        (AgentRunStatus.RUNNING, 2, NOW - timedelta(seconds=1)),
        (AgentRunStatus.PAUSED, 3, NOW - timedelta(seconds=1)),
        (AgentRunStatus.RUNNING, 3, NOW + timedelta(seconds=1)),
    ),
)
def test_settle_exhausted_recovery_refuses_wrong_state_limit_or_active_owner(
    run_status: AgentRunStatus,
    recovery_count: int,
    locked_until: datetime,
) -> None:
    run = _run(status=run_status.value)
    run.recovery_count = recovery_count
    supervision = _supervision()
    if run_status is AgentRunStatus.PAUSED:
        supervision.status = AgentSupervisionStatus.PAUSED.value
    lease = _lease(
        worker_id="existing-worker",
        attempt_count=4,
        locked_until=locked_until,
    )
    repository, _ = _repository(run, supervision, lease, NOW)

    settled = asyncio.run(
        repository.settle_exhausted_recovery(
            workspace_id="ws_001",
            run_id="agrun_001",
            max_recoveries=3,
        )
    )

    assert settled is None
    assert run.status == run_status.value
    assert lease.locked_by == "existing-worker"


def test_settlement_barrier_prevents_worker_from_bypassing_pause_or_cancel() -> None:
    run = _run(status=AgentRunStatus.RUNNING.value)
    supervision = _supervision()
    supervision.status = AgentSupervisionStatus.PAUSE_REQUESTED.value
    lease = _lease(
        worker_id="agent-worker-1",
        attempt_count=2,
        locked_until=NOW + timedelta(minutes=1),
    )
    repository, _ = _repository(run, supervision, lease, NOW)

    with pytest.raises(AgentRunSettlementConflictError, match="state barrier"):
        asyncio.run(
            repository.settle_run_attempt(
                workspace_id="ws_001",
                run_id="agrun_001",
                worker_id="agent-worker-1",
                attempt_count=2,
                outcome=AgentAttemptOutcome.COMPLETED,
                budget_state={},
                checkpoint_head_version=1,
                final_response="late completion",
            )
        )

    assert run.status == AgentRunStatus.RUNNING.value
    assert supervision.status == AgentSupervisionStatus.PAUSE_REQUESTED.value
    assert lease.locked_by == "agent-worker-1"

    cancelling_run = _run(status=AgentRunStatus.CANCELLING.value)
    cancelling_lease = _lease(
        worker_id="agent-worker-1",
        attempt_count=3,
        locked_until=NOW + timedelta(minutes=1),
    )
    cancelling_repository, _ = _repository(
        cancelling_run,
        _supervision(),
        cancelling_lease,
        NOW,
    )
    with pytest.raises(AgentRunSettlementConflictError, match="state barrier"):
        asyncio.run(
            cancelling_repository.settle_run_attempt(
                workspace_id="ws_001",
                run_id="agrun_001",
                worker_id="agent-worker-1",
                attempt_count=3,
                outcome=AgentAttemptOutcome.FAILED,
                budget_state={},
                error_code="LATE_FAILURE",
            )
        )


def test_settlement_returns_none_after_exact_fence_is_lost() -> None:
    run = _run(status=AgentRunStatus.RUNNING.value)
    repository, _ = _repository(run, _supervision(), None)

    settled = asyncio.run(
        repository.settle_run_attempt(
            workspace_id="ws_001",
            run_id="agrun_001",
            worker_id="stale-worker",
            attempt_count=1,
            outcome=AgentAttemptOutcome.COMPLETED,
            budget_state={"steps": 1},
            checkpoint_head_version=1,
            final_response="stale completion",
        )
    )

    assert settled is None
    assert run.status == AgentRunStatus.RUNNING.value


def test_publish_checkpoint_head_checks_fence_namespace_and_head_version() -> None:
    run = _run(status=AgentRunStatus.RUNNING.value)
    lease = _lease(
        worker_id="agent-worker-1",
        attempt_count=2,
        locked_until=NOW + timedelta(minutes=1),
    )
    repository, _ = _repository(run, _supervision(), lease, NOW)

    version = asyncio.run(
        repository.publish_checkpoint_head(
            workspace_id="ws_001",
            run_id="agrun_001",
            worker_id="agent-worker-1",
            attempt_count=2,
            checkpoint_namespace="run:agrun_001:attempt:2",
            checkpoint_id="checkpoint_001",
            expected_head_version=None,
        )
    )

    assert version == 1
    assert run.checkpoint_head_namespace == "run:agrun_001:attempt:2"
    assert run.checkpoint_head_id == "checkpoint_001"
    assert run.checkpoint_head_attempt == 2
    assert run.checkpoint_head_version == 1

    stale_repository, _ = _repository(run, _supervision(), lease, NOW)
    stale = asyncio.run(
        stale_repository.publish_checkpoint_head(
            workspace_id="ws_001",
            run_id="agrun_001",
            worker_id="agent-worker-1",
            attempt_count=2,
            checkpoint_namespace="run:agrun_001:attempt:2",
            checkpoint_id="checkpoint_stale",
            expected_head_version=0,
        )
    )
    assert stale is None
    assert run.checkpoint_head_id == "checkpoint_001"

    with pytest.raises(ValueError, match="namespace"):
        asyncio.run(
            stale_repository.publish_checkpoint_head(
                workspace_id="ws_001",
                run_id="agrun_001",
                worker_id="agent-worker-1",
                attempt_count=2,
                checkpoint_namespace="run:agrun_001:attempt:1",
                checkpoint_id="checkpoint_wrong_attempt",
                expected_head_version=1,
            )
        )


def test_claim_projects_an_authoritative_checkpoint_head() -> None:
    run = _run(status=AgentRunStatus.RUNNING.value)
    run.checkpoint_head_namespace = "run:agrun_001:attempt:1"
    run.checkpoint_head_id = "checkpoint_001"
    run.checkpoint_head_attempt = 1
    run.checkpoint_head_version = 4
    lease = _lease(
        worker_id="agent-worker-1",
        attempt_count=2,
        locked_until=NOW + timedelta(minutes=1),
    )
    repository, _ = _repository(run, _supervision(), lease, NOW)

    active = asyncio.run(
        repository.validate_run_lease(
            workspace_id="ws_001",
            run_id="agrun_001",
            worker_id="agent-worker-1",
            attempt_count=2,
        )
    )

    assert active is not None
    assert active.checkpoint_head == CheckpointHead(
        namespace="run:agrun_001:attempt:1",
        checkpoint_id="checkpoint_001",
        attempt_count=1,
        version=4,
    )


def test_partial_lease_identity_is_an_integrity_error() -> None:
    lease = _lease()
    lease.locked_by = "worker-with-partial-claim"
    repository, _ = _repository(_run(), _supervision(), lease, NOW)

    with pytest.raises(AgentRunLeaseIntegrityError, match="partial lease"):
        asyncio.run(
            repository.claim_runnable_run(
                workspace_id="ws_001",
                run_id="agrun_001",
                worker_id="agent-worker-1",
                lease_duration=timedelta(minutes=5),
            )
        )


@pytest.mark.parametrize(
    ("worker_id", "attempt_count", "lease_duration"),
    (
        ("", 1, timedelta(minutes=1)),
        ("worker", 0, timedelta(minutes=1)),
        ("worker", 1, timedelta(0)),
    ),
)
def test_run_lease_methods_reject_invalid_fencing_arguments(
    worker_id: str,
    attempt_count: int,
    lease_duration: timedelta,
) -> None:
    repository, session = _repository()

    with pytest.raises(ValueError):
        asyncio.run(
            repository.renew_run_lease(
                workspace_id="ws_001",
                run_id="agrun_001",
                worker_id=worker_id,
                attempt_count=attempt_count,
                lease_duration=lease_duration,
            )
        )
    session.scalar.assert_not_awaited()
    session.execute.assert_not_awaited()


@pytest.mark.parametrize("max_recoveries", (0, -1, True))
def test_claim_classification_and_settlement_reject_invalid_recovery_limits(
    max_recoveries: int,
) -> None:
    repository, session = _repository()

    with pytest.raises(ValueError, match="max_recoveries"):
        asyncio.run(
            repository.claim_recoverable_run(
                worker_id="worker",
                lease_duration=timedelta(minutes=1),
                max_recoveries=max_recoveries,
            )
        )
    with pytest.raises(ValueError, match="max_recoveries"):
        asyncio.run(
            repository.settle_next_exhausted_recovery(
                max_recoveries=max_recoveries,
            )
        )
    with pytest.raises(ValueError, match="max_recoveries"):
        asyncio.run(
            repository.classify_wakeup_run(
                workspace_id="ws_001",
                run_id="agrun_001",
                max_recoveries=max_recoveries,
            )
        )
    with pytest.raises(ValueError, match="max_recoveries"):
        asyncio.run(
            repository.settle_run_attempt(
                workspace_id="ws_001",
                run_id="agrun_001",
                worker_id="worker",
                attempt_count=1,
                outcome=AgentAttemptOutcome.COMPLETED,
                budget_state={},
                max_recoveries=max_recoveries,
            )
        )
    session.scalar.assert_not_awaited()
    session.execute.assert_not_awaited()
