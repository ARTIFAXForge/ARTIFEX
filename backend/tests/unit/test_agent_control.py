from __future__ import annotations

import asyncio
from datetime import UTC, datetime
from unittest.mock import AsyncMock, MagicMock

import pytest
from sqlalchemy.dialects import postgresql

from artifex.agent.contracts import AgentBudget, BudgetState, SupervisionMode
from artifex.agent.control import (
    F1A_RUNTIME_NOT_READY,
    AgentRunConflictError,
    AgentRunIdempotencyConflictError,
    AgentRuntimeReadiness,
    AgentRunsUnavailableError,
    CreateAgentRunCommand,
    CreateAgentSessionCommand,
    RunControlCommand,
    RunControlService,
)
from artifex.agent.events import agent_run_event_hash
from artifex.models.agent import (
    AgentRun,
    AgentRunEvent,
    AgentRunStatus,
    AgentSession,
    AgentSupervisionSession,
    AgentSupervisionStatus,
)
from artifex.storage.postgres.agent import AgentControlRepository
from artifex.storage.postgres.outbox import OutboxRepository


NOW = datetime(2026, 8, 13, 8, 0, tzinfo=UTC)
READY = AgentRuntimeReadiness(
    worker_ready=True,
    checkpointer_ready=True,
    run_lease_ready=True,
)


def _repository() -> MagicMock:
    repository = MagicMock(spec=AgentControlRepository)
    repository.flush = AsyncMock()
    repository.get_session_for_owner = AsyncMock()
    repository.get_run_for_owner = AsyncMock()
    repository.get_idempotent_run = AsyncMock(return_value=None)
    repository.get_supervision_for_run = AsyncMock()
    repository.list_events = AsyncMock(return_value=())
    return repository


def _outbox() -> MagicMock:
    return MagicMock(spec=OutboxRepository)


def _service(
    repository: MagicMock,
    outbox: MagicMock,
    *,
    readiness: AgentRuntimeReadiness = READY,
) -> RunControlService:
    return RunControlService(repository, outbox, readiness)


def _run_command(**overrides: object) -> CreateAgentRunCommand:
    values: dict[str, object] = {
        "workspace_id": "ws_001",
        "actor_type": "user",
        "actor_id": "user_001",
        "session_id": "agsess_001",
        "idempotency_key": "create-001",
        "workflow_name": "person_job_matching",
        "workflow_version": "1",
        "purpose": "分析人岗匹配",
        "mode": SupervisionMode.ASK_ME,
        "user_message": "请分析候选人与岗位",
        "request_id": "request_001",
        "budget": AgentBudget(),
    }
    values.update(overrides)
    return CreateAgentRunCommand(**values)  # type: ignore[arg-type]


def _session() -> AgentSession:
    return AgentSession(
        session_id="agsess_001",
        workspace_id="ws_001",
        owner_actor_type="user",
        owner_actor_id="user_001",
        title="人岗匹配",
        message_sequence=0,
        created_at=NOW,
        updated_at=NOW,
    )


def _run(
    *,
    status: AgentRunStatus = AgentRunStatus.QUEUED,
) -> AgentRun:
    terminal = status in {
        AgentRunStatus.COMPLETED,
        AgentRunStatus.FAILED,
        AgentRunStatus.MANUAL_REPAIR,
        AgentRunStatus.CANCELLED,
    }
    return AgentRun(
        run_id="agrun_001",
        workspace_id="ws_001",
        session_id="agsess_001",
        created_by_actor_type="user",
        created_by_actor_id="user_001",
        contract_version="artifex-agent/1.0",
        workflow_name="person_job_matching",
        workflow_version="1",
        purpose="分析人岗匹配",
        requested_mode="ask_me",
        effective_mode="ask_me",
        status=status.value,
        state_version=1,
        request_idempotency_key="create-001",
        request_digest="a" * 64,
        budget_schema_version="artifex-agent-budget/1.0",
        budget_limits=AgentBudget().model_dump(mode="json"),
        budget_state=BudgetState().model_dump(mode="json"),
        event_sequence=1,
        last_event_hash="b" * 64,
        terminal_reason=status.value if terminal else None,
        finished_at=NOW if terminal else None,
        created_at=NOW,
        updated_at=NOW,
    )


def _supervision(
    *,
    status: AgentSupervisionStatus = AgentSupervisionStatus.ACTIVE,
) -> AgentSupervisionSession:
    terminal = status in {
        AgentSupervisionStatus.COMPLETED,
        AgentSupervisionStatus.FAILED,
        AgentSupervisionStatus.MANUAL_REPAIR,
        AgentSupervisionStatus.CANCELLED,
    }
    return AgentSupervisionSession(
        supervision_session_id="agsup_001",
        workspace_id="ws_001",
        run_id="agrun_001",
        requested_mode="ask_me",
        effective_mode="ask_me",
        status=status.value,
        command_sequence=0,
        closed_at=NOW if terminal else None,
        created_at=NOW,
        updated_at=NOW,
    )


def _control_command(*, reason: str | None = "用户请求") -> RunControlCommand:
    return RunControlCommand(
        workspace_id="ws_001",
        actor_type="user",
        actor_id="user_001",
        run_id="agrun_001",
        reason=reason,
        request_id="request_002",
    )


def _capture_bundle(repository: MagicMock) -> tuple[object, object, object, object]:
    kwargs = repository.add_run_bundle.call_args.kwargs
    return (
        kwargs["run"],
        kwargs["supervision"],
        kwargs["message"],
        kwargs["first_event"],
    )


def test_f1a_readiness_is_not_operator_config_and_fails_closed_before_io() -> None:
    repository = _repository()
    outbox = _outbox()
    service = _service(repository, outbox, readiness=F1A_RUNTIME_NOT_READY)

    with pytest.raises(
        AgentRunsUnavailableError,
        match="agent_worker,postgres_checkpointer,run_lease",
    ):
        asyncio.run(service.create_run(_run_command()))

    repository.get_session_for_owner.assert_not_awaited()
    repository.add_run_bundle.assert_not_called()
    outbox.enqueue_agent_run_wakeup.assert_not_called()


def test_readiness_requires_all_three_durable_runtime_components() -> None:
    for readiness in (
        AgentRuntimeReadiness(worker_ready=True, checkpointer_ready=True),
        AgentRuntimeReadiness(worker_ready=True, run_lease_ready=True),
        AgentRuntimeReadiness(checkpointer_ready=True, run_lease_ready=True),
    ):
        assert readiness.accepts_runs is False
    assert READY.accepts_runs is True


def test_runtime_readiness_can_only_publish_all_components_together() -> None:
    readiness = AgentRuntimeReadiness()

    readiness.mark_runtime_ready()
    assert readiness.accepts_runs is True

    readiness.mark_not_ready()
    assert readiness.accepts_runs is False
    assert readiness.missing_components == (
        "agent_worker",
        "postgres_checkpointer",
        "run_lease",
    )


def test_create_session_uses_server_owned_actor_and_never_commits() -> None:
    repository = _repository()
    result = asyncio.run(
        _service(repository, _outbox()).create_session(
            CreateAgentSessionCommand(
                workspace_id="ws_001",
                actor_type="user",
                actor_id="user_001",
                title="人岗匹配",
            )
        )
    )

    created = repository.add_session.call_args.args[0]
    assert created.workspace_id == "ws_001"
    assert created.owner_actor_type == "user"
    assert created.owner_actor_id == "user_001"
    assert result.session_id == created.session_id
    repository.flush.assert_awaited_once()


def test_create_run_persists_one_atomic_bundle_and_wakeup() -> None:
    repository = _repository()
    outbox = _outbox()
    agent_session = _session()
    repository.get_session_for_owner.return_value = agent_session

    result = asyncio.run(_service(repository, outbox).create_run(_run_command()))

    run, supervision, message, event = _capture_bundle(repository)
    assert isinstance(run, AgentRun)
    assert run.status == AgentRunStatus.QUEUED.value
    assert run.next_attempt_at is not None
    assert run.workspace_id == message.workspace_id == event.workspace_id == "ws_001"
    assert run.session_id == message.session_id == event.session_id
    assert supervision.run_id == run.run_id == event.run_id
    assert message.content == {"text": "请分析候选人与岗位"}
    assert message.content_hash != ""
    assert event.sequence == run.event_sequence == 1
    assert event.previous_event_hash is None
    assert event.event_hash == run.last_event_hash
    assert len(run.request_digest) == 64
    assert result.run_id == run.run_id
    assert agent_session.message_sequence == 1
    outbox.enqueue_agent_run_wakeup.assert_called_once_with(run.run_id)
    repository.flush.assert_awaited_once()
    repository.get_session_for_owner.assert_awaited_once_with(
        workspace_id="ws_001",
        session_id="agsess_001",
        actor_type="user",
        actor_id="user_001",
        for_update=True,
    )


def test_create_run_idempotent_replay_returns_existing_without_new_writes() -> None:
    repository = _repository()
    outbox = _outbox()
    repository.get_session_for_owner.return_value = _session()
    service = _service(repository, outbox)

    first = asyncio.run(service.create_run(_run_command()))
    run, supervision, _, _ = _capture_bundle(repository)
    repository.get_idempotent_run.return_value = run
    repository.get_supervision_for_run.return_value = supervision

    replay = asyncio.run(service.create_run(_run_command()))

    assert replay.run_id == first.run_id
    assert repository.add_run_bundle.call_count == 1
    outbox.enqueue_agent_run_wakeup.assert_called_once()


def test_create_run_rejects_idempotency_key_rebound_to_different_payload() -> None:
    repository = _repository()
    outbox = _outbox()
    repository.get_session_for_owner.return_value = _session()
    service = _service(repository, outbox)
    asyncio.run(service.create_run(_run_command()))
    run, _, _, _ = _capture_bundle(repository)
    repository.get_idempotent_run.return_value = run

    with pytest.raises(AgentRunIdempotencyConflictError):
        asyncio.run(service.create_run(_run_command(user_message="不同请求")))

    assert repository.add_run_bundle.call_count == 1
    outbox.enqueue_agent_run_wakeup.assert_called_once()


def test_pause_queued_appends_hashed_event_without_plaintext_reason() -> None:
    repository = _repository()
    outbox = _outbox()
    run = _run()
    supervision = _supervision()
    repository.get_run_for_owner.return_value = run
    repository.get_supervision_for_run.return_value = supervision

    result = asyncio.run(_service(repository, outbox).pause(_control_command()))

    event = repository.add_event.call_args.args[0]
    assert run.status == AgentRunStatus.PAUSED.value
    assert run.next_attempt_at is None
    assert supervision.status == AgentSupervisionStatus.PAUSED.value
    assert result.revision == 2
    assert event.sequence == 2
    assert event.previous_event_hash == "b" * 64
    assert event.event_hash == run.last_event_hash
    assert "reason" not in event.payload
    assert event.payload["reason_digest"] != "用户请求"
    outbox.enqueue_agent_run_wakeup.assert_not_called()


def test_pause_waiting_input_fails_closed_without_mutating_pending_state() -> None:
    repository = _repository()
    run = _run(status=AgentRunStatus.WAITING_INPUT)
    supervision = _supervision(status=AgentSupervisionStatus.WAITING_INPUT)
    supervision.pending_input_id = "input_001"
    supervision.pending_input_version = 1
    repository.get_run_for_owner.return_value = run
    repository.get_supervision_for_run.return_value = supervision

    with pytest.raises(AgentRunConflictError, match="不会改写 waiting_input"):
        asyncio.run(_service(repository, _outbox()).pause(_control_command()))

    assert run.status == AgentRunStatus.WAITING_INPUT.value
    assert supervision.pending_input_id == "input_001"
    repository.add_event.assert_not_called()


def test_resume_paused_requeues_and_enqueues_wakeup() -> None:
    repository = _repository()
    outbox = _outbox()
    run = _run(status=AgentRunStatus.PAUSED)
    supervision = _supervision(status=AgentSupervisionStatus.PAUSED)
    repository.get_run_for_owner.return_value = run
    repository.get_supervision_for_run.return_value = supervision

    result = asyncio.run(_service(repository, outbox).resume(_control_command()))

    assert result.status is AgentRunStatus.QUEUED
    assert run.next_attempt_at is not None
    assert supervision.status == AgentSupervisionStatus.ACTIVE.value
    outbox.enqueue_agent_run_wakeup.assert_called_once_with(run.run_id)
    repository.flush.assert_awaited()


def test_cancel_waiting_input_clears_pending_tuple_and_is_idempotent() -> None:
    repository = _repository()
    outbox = _outbox()
    run = _run(status=AgentRunStatus.WAITING_INPUT)
    supervision = _supervision(status=AgentSupervisionStatus.WAITING_INPUT)
    supervision.pending_input_id = "input_001"
    supervision.pending_input_version = 1
    repository.get_run_for_owner.return_value = run
    repository.get_supervision_for_run.return_value = supervision
    service = _service(repository, outbox)

    first = asyncio.run(service.cancel(_control_command()))
    second = asyncio.run(service.cancel(_control_command()))

    assert first.status is AgentRunStatus.CANCELLED
    assert second.status is AgentRunStatus.CANCELLED
    assert supervision.pending_input_id is None
    assert supervision.pending_input_version is None
    assert run.next_attempt_at is None
    assert repository.add_event.call_count == 1
    outbox.enqueue_agent_run_wakeup.assert_not_called()


def test_event_hash_binds_previous_hash_payload_and_time() -> None:
    arguments = {
        "event_id": "agevt_001",
        "workspace_id": "ws_001",
        "run_id": "agrun_001",
        "session_id": "agsess_001",
        "supervision_session_id": "agsup_001",
        "sequence": 2,
        "schema_version": "artifex-agent-event/1.0",
        "event_type": "run.paused",
        "actor_type": "user",
        "actor_id": "user_001",
        "node": None,
        "request_id": "request_001",
        "payload": {"status": "paused"},
        "previous_event_hash": "a" * 64,
        "occurred_at": NOW,
    }

    baseline = agent_run_event_hash(**arguments)  # type: ignore[arg-type]
    tampered = dict(arguments)
    tampered["payload"] = {"status": "running"}

    assert len(baseline) == 64
    assert baseline != agent_run_event_hash(**tampered)  # type: ignore[arg-type]


def test_repository_owner_queries_bind_workspace_actor_type_and_row_lock() -> None:
    session = MagicMock()
    session.scalar = AsyncMock(return_value=None)
    repository = AgentControlRepository(session)

    asyncio.run(
        repository.get_run_for_owner(
            workspace_id="ws_001",
            run_id="agrun_001",
            actor_type="user",
            actor_id="user_001",
            for_update=True,
        )
    )

    statement = session.scalar.await_args.args[0]
    compiled = str(
        statement.compile(
            dialect=postgresql.dialect(),
            compile_kwargs={"literal_binds": True},
        )
    )
    assert "agent_runs.workspace_id = 'ws_001'" in compiled
    assert "agent_runs.created_by_actor_type = 'user'" in compiled
    assert "agent_runs.created_by_actor_id = 'user_001'" in compiled
    assert statement._for_update_arg is not None


def test_event_page_uses_owner_scope_and_stable_cursor() -> None:
    repository = _repository()
    run = _run()
    supervision = _supervision()
    repository.get_run_for_owner.return_value = run
    repository.get_supervision_for_run.return_value = supervision
    repository.list_events.return_value = tuple(
        AgentRunEvent(
            event_id=f"agevt_{sequence}",
            workspace_id="ws_001",
            run_id="agrun_001",
            session_id="agsess_001",
            supervision_session_id="agsup_001",
            sequence=sequence,
            schema_version="artifex-agent-event/1.0",
            event_type="run.test",
            actor_type="user",
            actor_id="user_001",
            payload={"sequence": sequence},
            previous_event_hash="a" * 64,
            event_hash=f"{sequence:064x}",
            occurred_at=NOW,
        )
        for sequence in (2, 3, 4)
    )

    page = asyncio.run(
        _service(repository, _outbox()).list_events(
            workspace_id="ws_001",
            actor_type="user",
            actor_id="user_001",
            run_id="agrun_001",
            after_sequence=1,
            limit=2,
        )
    )

    assert tuple(item.sequence for item in page.items) == (2, 3)
    assert page.next_after_sequence == 3
    assert page.has_more is True
    repository.list_events.assert_awaited_once_with(
        workspace_id="ws_001",
        run_id="agrun_001",
        after_sequence=1,
        limit=3,
    )
