from __future__ import annotations

import asyncio
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from typing import Any
from unittest.mock import MagicMock

import pytest

import artifex.agent.worker as worker_module
from artifex.agent.worker import (
    AgentRunCancellationRequestedError,
    AgentRunLeaseLostError,
    AgentWorker,
    AttemptOutcome,
    AttemptOutcomeStatus,
)
from artifex.models.agent import AgentRunStatus
from artifex.models.agent import AgentSupervisionStatus
from artifex.storage.postgres.agent import RunLeaseClaim
from artifex.storage.postgres.agent import (
    AgentAttemptOutcome,
    AgentAttemptSettlementResult,
)


NOW = datetime(2026, 8, 13, 12, tzinfo=UTC)


class FakeSession:
    def __init__(self, factory: FakeSessionFactory, sequence: int) -> None:
        self._factory = factory
        self.sequence = sequence
        self.info: dict[str, object] = {}
        self.active = False
        self.commits = 0
        self.rollbacks = 0

    async def __aenter__(self) -> FakeSession:
        assert not self.active
        self.active = True
        self._factory.trace.append(f"session:{self.sequence}:open")
        return self

    async def __aexit__(self, *_args: object) -> None:
        self.active = False
        self._factory.trace.append(f"session:{self.sequence}:close")

    async def commit(self) -> None:
        assert self.active
        self.commits += 1
        self._factory.trace.append(f"session:{self.sequence}:commit")

    async def rollback(self) -> None:
        assert self.active
        self.rollbacks += 1
        self._factory.trace.append(f"session:{self.sequence}:rollback")


class FakeSessionFactory:
    def __init__(self) -> None:
        self.sessions: list[FakeSession] = []
        self.trace: list[str] = []

    def __call__(self) -> FakeSession:
        session = FakeSession(self, len(self.sessions) + 1)
        self.sessions.append(session)
        return session

    @property
    def all_closed(self) -> bool:
        return all(not session.active for session in self.sessions)


class FakeOutboxState:
    """Placeholder kept only so existing recovery tests retain their call shape."""

    def __init__(self, **_kwargs: Any) -> None:
        return None


@dataclass
class FakeRuntimeState:
    runnable_claims: list[RunLeaseClaim | None] = field(default_factory=list)
    recoverable_claims: list[RunLeaseClaim | None] = field(default_factory=list)
    renew_results: list[bool | BaseException] = field(default_factory=list)
    renew_blocker: asyncio.Event | None = None
    runnable_arguments: list[dict[str, Any]] = field(default_factory=list)
    recoverable_arguments: list[dict[str, Any]] = field(default_factory=list)
    renew_arguments: list[dict[str, Any]] = field(default_factory=list)
    release_arguments: list[dict[str, Any]] = field(default_factory=list)
    settlement_arguments: list[dict[str, Any]] = field(default_factory=list)
    exhausted_arguments: list[dict[str, Any]] = field(default_factory=list)
    exhausted_sweep_arguments: list[dict[str, Any]] = field(default_factory=list)
    summary_arguments: list[dict[str, Any]] = field(default_factory=list)
    pending_summary_result: AgentAttemptSettlementResult | None = None
    exhausted_sweep_result: AgentAttemptSettlementResult | None = None
    settlement_result: bool = True
    validated_claim: RunLeaseClaim | None = None
    claim_session: FakeSession | None = None

    def repository(self, session: FakeSession) -> FakeRuntimeRepository:
        return FakeRuntimeRepository(self, session)


class FakeRuntimeRepository:
    def __init__(self, state: FakeRuntimeState, session: FakeSession) -> None:
        self._state = state
        self._session = session

    async def claim_runnable_run(self, **kwargs: Any) -> RunLeaseClaim | None:
        assert self._session.active
        self._state.claim_session = self._session
        self._state.runnable_arguments.append(kwargs)
        self._session._factory.trace.append("run:claim_wakeup")
        return self._state.runnable_claims.pop(0)

    async def claim_recoverable_run(self, **kwargs: Any) -> RunLeaseClaim | None:
        assert self._session.active
        self._state.claim_session = self._session
        self._state.recoverable_arguments.append(kwargs)
        self._session._factory.trace.append("run:claim_recovery")
        if not self._state.recoverable_claims:
            return None
        return self._state.recoverable_claims.pop(0)

    async def claim_next_manual_repair_without_summary(
        self,
    ) -> AgentAttemptSettlementResult | None:
        assert self._session.active
        self._session._factory.trace.append("run:claim_manual_repair_summary")
        result = self._state.pending_summary_result
        self._state.pending_summary_result = None
        return result

    async def settle_next_exhausted_recovery(
        self, **kwargs: Any
    ) -> AgentAttemptSettlementResult | None:
        assert self._session.active
        self._state.exhausted_sweep_arguments.append(kwargs)
        self._session._factory.trace.append("run:settle_exhausted_sweep")
        return self._state.exhausted_sweep_result

    async def renew_run_lease(self, **kwargs: Any) -> bool:
        assert self._session.active
        self._state.renew_arguments.append(kwargs)
        self._session._factory.trace.append("run:renew")
        if self._state.renew_blocker is not None:
            await self._state.renew_blocker.wait()
        result = self._state.renew_results.pop(0) if self._state.renew_results else True
        if isinstance(result, BaseException):
            raise result
        return result

    async def validate_run_lease(self, **kwargs: Any) -> RunLeaseClaim | None:
        assert self._session.active
        return self._state.validated_claim or run_claim(worker_id=kwargs["worker_id"])

    async def settle_run_attempt(
        self, **kwargs: Any
    ) -> AgentAttemptSettlementResult | None:
        assert self._session.active
        self._state.settlement_arguments.append(kwargs)
        if not self._state.settlement_result:
            return None
        outcome = kwargs["outcome"]
        status = (
            AgentRunStatus.COMPLETED
            if outcome is AgentAttemptOutcome.COMPLETED
            else AgentRunStatus.QUEUED
        )
        return AgentAttemptSettlementResult(
            workspace_id=kwargs["workspace_id"],
            run_id=kwargs["run_id"],
            attempt_count=kwargs["attempt_count"],
            requested_outcome=outcome,
            outcome=outcome,
            status=status,
            supervision_status=run_claim().supervision_status,
            settled_at=NOW,
            next_attempt_at=kwargs["retry_at"],
            recovery_count=0,
        )

    async def settle_exhausted_recovery(
        self, **kwargs: Any
    ) -> AgentAttemptSettlementResult | None:
        assert self._session.active
        self._state.exhausted_arguments.append(kwargs)
        if not self._state.settlement_result:
            return None
        return AgentAttemptSettlementResult(
            workspace_id=kwargs["workspace_id"],
            run_id=kwargs["run_id"],
            attempt_count=4,
            requested_outcome=AgentAttemptOutcome.MANUAL_REPAIR,
            outcome=AgentAttemptOutcome.MANUAL_REPAIR,
            status=AgentRunStatus.MANUAL_REPAIR,
            supervision_status=run_claim().supervision_status,
            settled_at=NOW,
            next_attempt_at=None,
            recovery_count=kwargs["max_recoveries"],
        )

    async def append_manual_repair_summary(self, **kwargs: Any) -> bool:
        assert self._session.active
        self._state.summary_arguments.append(kwargs)
        self._session._factory.trace.append("run:manual_repair_summary")
        return True

    async def release_run_lease(self, **kwargs: Any) -> bool:
        assert self._session.active
        self._state.release_arguments.append(kwargs)
        self._session._factory.trace.append("run:release")
        return True


class RecordingRunner:
    def __init__(self, sessions: FakeSessionFactory) -> None:
        self._sessions = sessions
        self.claims: list[RunLeaseClaim] = []

    async def run_attempt(self, claim: RunLeaseClaim) -> AttemptOutcome:
        assert self._sessions.all_closed
        self._sessions.trace.append("graph:start")
        self.claims.append(claim)
        return AttemptOutcome(
            status=AttemptOutcomeStatus.COMPLETED,
            checkpoint_head_version=1,
            final_response="done",
        )


class BlockingRunner(RecordingRunner):
    def __init__(self, sessions: FakeSessionFactory) -> None:
        super().__init__(sessions)
        self.started = asyncio.Event()
        self.cancelled = asyncio.Event()
        self._release = asyncio.Event()

    async def run_attempt(self, claim: RunLeaseClaim) -> AttemptOutcome:
        assert self._sessions.all_closed
        self.claims.append(claim)
        self.started.set()
        try:
            await self._release.wait()
        except asyncio.CancelledError:
            self.cancelled.set()
            raise
        return AttemptOutcome(
            status=AttemptOutcomeStatus.COMPLETED,
            checkpoint_head_version=1,
            final_response="done",
        )


class SignallingRunner:
    def __init__(self) -> None:
        self.claims: list[RunLeaseClaim] = []
        self.completed = asyncio.Event()

    async def run_attempt(self, claim: RunLeaseClaim) -> AttemptOutcome:
        self.claims.append(claim)
        self.completed.set()
        return AttemptOutcome(
            status=AttemptOutcomeStatus.COMPLETED,
            checkpoint_head_version=1,
            final_response="done",
        )


class WaitingRunner:
    async def run_attempt(self, _claim: RunLeaseClaim) -> AttemptOutcome:
        return AttemptOutcome(
            status=AttemptOutcomeStatus.WAITING,
            pending_input={
                "pending_input_id": "input-1",
                "pending_input_version": 1,
                "questions": [
                    {
                        "question_id": "experience",
                        "prompt": "Years of experience?",
                    }
                ],
            },
            checkpoint_head_version=9,
        )


class FailingRunner:
    async def run_attempt(self, _claim: RunLeaseClaim) -> AttemptOutcome:
        raise ConnectionError("provider unavailable")


def run_claim(
    *,
    worker_id: str = "agent-worker-1",
    status: AgentRunStatus = AgentRunStatus.RUNNING,
    supervision_status: AgentSupervisionStatus = AgentSupervisionStatus.ACTIVE,
    recovery_count: int = 0,
) -> RunLeaseClaim:
    return RunLeaseClaim(
        run_id="agrun_001",
        workspace_id="ws_001",
        session_id="agsess_001",
        supervision_session_id="agsup_001",
        worker_id=worker_id,
        attempt_count=4,
        claimed_at=NOW,
        locked_until=NOW + timedelta(minutes=2),
        reclaimed=False,
        recovery_count=recovery_count,
        budget_state={"turns": 2, "llm_requests": 1},
        status=status,
        checkpoint_head=None,
        supervision_status=supervision_status,
    )


def worker(
    sessions: FakeSessionFactory,
    outbox: FakeOutboxState,
    runtime: FakeRuntimeState,
    runner: RecordingRunner,
    **kwargs: Any,
) -> AgentWorker:
    del outbox
    options: dict[str, Any] = {
        "poll_interval": 0.01,
        "run_lease_duration": timedelta(seconds=30),
        "heartbeat_interval": 10,
    }
    options.update(kwargs)
    return AgentWorker(
        sessions,  # type: ignore[arg-type]
        runner,
        runtime_repository_factory=runtime.repository,  # type: ignore[arg-type]
        worker_id="agent-worker-1",
        **options,
    )


def test_lost_heartbeat_cancels_graph_and_releases_exact_run_claim() -> None:
    async def exercise() -> None:
        sessions = FakeSessionFactory()
        outbox = FakeOutboxState()
        expected_claim = run_claim()
        runtime = FakeRuntimeState(
            recoverable_claims=[expected_claim],
            renew_results=[False],
        )
        runner = BlockingRunner(sessions)

        async def heartbeat_tick(_delay: float) -> None:
            # The worker must close the handoff transaction before waiting and
            # use a new bounded session only for the actual renewal.
            assert sessions.all_closed
            await asyncio.sleep(0)

        agent_worker = worker(
            sessions,
            outbox,
            runtime,
            runner,
            heartbeat_interval=1,
            sleep=heartbeat_tick,
        )
        with pytest.raises(AgentRunLeaseLostError, match="lost lease attempt 4"):
            await agent_worker.run_once()

        assert runner.started.is_set()
        assert runner.cancelled.is_set()
        assert runtime.renew_arguments[0]["attempt_count"] == 4
        assert runtime.release_arguments[0]["attempt_count"] == 4
        assert sessions.all_closed

    asyncio.run(exercise())


def test_recovery_sweep_commits_claim_before_running_graph() -> None:
    sessions = FakeSessionFactory()
    outbox = FakeOutboxState()
    expected_claim = run_claim()
    runtime = FakeRuntimeState(recoverable_claims=[expected_claim])
    runner = RecordingRunner(sessions)

    recovered = asyncio.run(worker(sessions, outbox, runtime, runner).recover_once())

    assert recovered is True
    assert runner.claims == [expected_claim]
    assert runtime.recoverable_arguments == [
        {
            "worker_id": "agent-worker-1",
            "lease_duration": timedelta(seconds=30),
            "max_recoveries": 10,
        }
    ]
    assert sessions.trace.index("run:claim_recovery") < sessions.trace.index(
        "graph:start"
    )
    claim_session = runtime.claim_session
    assert claim_session is not None
    assert claim_session.commits == 1
    assert sessions.all_closed


def test_recovery_sweep_reconciles_exhausted_run_without_a_wakeup() -> None:
    sessions = FakeSessionFactory()
    runtime = FakeRuntimeState(
        exhausted_sweep_result=AgentAttemptSettlementResult(
            workspace_id="ws_001",
            run_id="agrun_001",
            attempt_count=4,
            requested_outcome=AgentAttemptOutcome.MANUAL_REPAIR,
            outcome=AgentAttemptOutcome.MANUAL_REPAIR,
            status=AgentRunStatus.MANUAL_REPAIR,
            supervision_status=AgentSupervisionStatus.MANUAL_REPAIR,
            settled_at=NOW,
            next_attempt_at=None,
            recovery_count=10,
        )
    )
    runner = RecordingRunner(sessions)

    recovered = asyncio.run(
        worker(sessions, FakeOutboxState(), runtime, runner).recover_once()
    )

    assert recovered is True
    assert runtime.exhausted_sweep_arguments == [{"max_recoveries": 10}]
    assert runtime.recoverable_arguments == []
    assert runner.claims == []
    assert runtime.claim_session is None
    assert sessions.sessions[0].commits == 1
    assert sessions.all_closed


def test_recovery_sweep_retries_missing_manual_repair_summary_after_restart() -> None:
    sessions = FakeSessionFactory()
    runtime = FakeRuntimeState(
        pending_summary_result=AgentAttemptSettlementResult(
            workspace_id="ws_001",
            run_id="agrun_001",
            attempt_count=4,
            requested_outcome=AgentAttemptOutcome.MANUAL_REPAIR,
            outcome=AgentAttemptOutcome.MANUAL_REPAIR,
            status=AgentRunStatus.MANUAL_REPAIR,
            supervision_status=AgentSupervisionStatus.MANUAL_REPAIR,
            settled_at=NOW,
            next_attempt_at=None,
            recovery_count=10,
        )
    )

    recovered = asyncio.run(
        worker(sessions, FakeOutboxState(), runtime, RecordingRunner(sessions)).recover_once()
    )

    assert recovered is True
    assert runtime.exhausted_sweep_arguments == [{"max_recoveries": 10}]
    assert runtime.summary_arguments[0]["run_id"] == "agrun_001"
    assert runtime.recoverable_arguments == []


@pytest.mark.parametrize(
    ("claim", "expected_outcome"),
    (
        (
            run_claim(status=AgentRunStatus.CANCELLING),
            AgentAttemptOutcome.CANCELLED,
        ),
        (
            run_claim(
                supervision_status=AgentSupervisionStatus.PAUSE_REQUESTED,
            ),
            AgentAttemptOutcome.PAUSED,
        ),
    ),
)
def test_settlement_rechecks_control_barrier_before_accepting_graph_result(
    claim: RunLeaseClaim,
    expected_outcome: AgentAttemptOutcome,
) -> None:
    sessions = FakeSessionFactory()
    runtime = FakeRuntimeState(recoverable_claims=[claim])

    async def validate_with_current(**kwargs: Any) -> RunLeaseClaim:
        del kwargs
        return claim

    original_repository = runtime.repository

    def repository(session: FakeSession) -> FakeRuntimeRepository:
        value = original_repository(session)
        value.validate_run_lease = validate_with_current  # type: ignore[method-assign]
        return value

    agent_worker = AgentWorker(
        sessions,  # type: ignore[arg-type]
        RecordingRunner(sessions),
        runtime_repository_factory=repository,  # type: ignore[arg-type]
        worker_id="agent-worker-1",
        run_lease_duration=timedelta(seconds=30),
        heartbeat_interval=10,
    )
    asyncio.run(agent_worker._execute_claim(claim))

    assert runtime.settlement_arguments[0]["outcome"] is expected_outcome
    assert runtime.settlement_arguments[0]["final_response"] is None
    assert runtime.settlement_arguments[0]["checkpoint_head_version"] is None


def test_pause_requested_claim_settles_without_starting_graph() -> None:
    sessions = FakeSessionFactory()
    claim = run_claim(
        supervision_status=AgentSupervisionStatus.PAUSE_REQUESTED,
    )
    runtime = FakeRuntimeState(validated_claim=claim)
    runner = RecordingRunner(sessions)
    agent_worker = worker(sessions, FakeOutboxState(), runtime, runner)

    outcome = asyncio.run(agent_worker._execute_claim(claim))

    assert outcome.status is AttemptOutcomeStatus.PAUSED
    assert outcome.budget == claim.budget_state
    assert runner.claims == []
    assert runtime.settlement_arguments[0]["outcome"] is AgentAttemptOutcome.PAUSED
    assert runtime.settlement_arguments[0]["budget_state"] == claim.budget_state


def test_waiting_input_settlement_forwards_exact_durable_projection() -> None:
    sessions = FakeSessionFactory()
    claim = run_claim()
    runtime = FakeRuntimeState(validated_claim=claim)
    agent_worker = AgentWorker(
        sessions,  # type: ignore[arg-type]
        WaitingRunner(),
        runtime_repository_factory=runtime.repository,  # type: ignore[arg-type]
        worker_id="agent-worker-1",
        run_lease_duration=timedelta(seconds=30),
        heartbeat_interval=10,
    )

    outcome = asyncio.run(agent_worker._execute_claim(claim))

    assert outcome.status is AttemptOutcomeStatus.WAITING
    settlement = runtime.settlement_arguments[0]
    assert settlement["outcome"] is AgentAttemptOutcome.WAITING_INPUT
    assert settlement["pending_input"] == outcome.pending_input
    assert settlement["checkpoint_head_version"] == 9
    assert settlement["final_response"] is None
    assert settlement["error_code"] is None
    assert settlement["terminal_reason"] is None


def test_waiting_without_checkpoint_bound_input_fails_closed() -> None:
    sessions = FakeSessionFactory()
    claim = run_claim()
    runtime = FakeRuntimeState(validated_claim=claim)

    class InvalidWaitingRunner:
        async def run_attempt(self, _claim: RunLeaseClaim) -> AttemptOutcome:
            return AttemptOutcome(status=AttemptOutcomeStatus.WAITING)

    agent_worker = AgentWorker(
        sessions,  # type: ignore[arg-type]
        InvalidWaitingRunner(),
        runtime_repository_factory=runtime.repository,  # type: ignore[arg-type]
        worker_id="agent-worker-1",
        run_lease_duration=timedelta(seconds=30),
        heartbeat_interval=10,
    )

    asyncio.run(agent_worker._execute_claim(claim))

    settlement = runtime.settlement_arguments[0]
    assert settlement["outcome"] is AgentAttemptOutcome.FAILED
    assert settlement["error_code"] == "AGENT_WAIT_BOUNDARY_INVALID"
    assert settlement["pending_input"] is None
    assert settlement["checkpoint_head_version"] is None


def test_completed_settlement_forwards_assistant_projection_only() -> None:
    sessions = FakeSessionFactory()
    claim = run_claim()
    runtime = FakeRuntimeState(validated_claim=claim)
    agent_worker = AgentWorker(
        sessions,  # type: ignore[arg-type]
        RecordingRunner(sessions),
        runtime_repository_factory=runtime.repository,  # type: ignore[arg-type]
        worker_id="agent-worker-1",
        run_lease_duration=timedelta(seconds=30),
        heartbeat_interval=10,
    )

    asyncio.run(agent_worker._execute_claim(claim))

    settlement = runtime.settlement_arguments[0]
    assert settlement["outcome"] is AgentAttemptOutcome.COMPLETED
    assert settlement["final_response"] == "done"
    assert settlement["pending_input"] is None
    assert settlement["checkpoint_head_version"] == 1


def test_completed_without_checkpoint_bound_response_fails_closed() -> None:
    sessions = FakeSessionFactory()
    claim = run_claim()
    runtime = FakeRuntimeState(validated_claim=claim)

    class InvalidCompletedRunner:
        async def run_attempt(self, _claim: RunLeaseClaim) -> AttemptOutcome:
            return AttemptOutcome(status=AttemptOutcomeStatus.COMPLETED)

    agent_worker = AgentWorker(
        sessions,  # type: ignore[arg-type]
        InvalidCompletedRunner(),
        runtime_repository_factory=runtime.repository,  # type: ignore[arg-type]
        worker_id="agent-worker-1",
        run_lease_duration=timedelta(seconds=30),
        heartbeat_interval=10,
    )

    asyncio.run(agent_worker._execute_claim(claim))

    settlement = runtime.settlement_arguments[0]
    assert settlement["outcome"] is AgentAttemptOutcome.FAILED
    assert settlement["error_code"] == "AGENT_COMPLETION_BOUNDARY_INVALID"
    assert settlement["final_response"] is None
    assert settlement["checkpoint_head_version"] is None


def test_graph_exception_is_scheduled_for_bounded_recovery() -> None:
    sessions = FakeSessionFactory()
    claim = run_claim(recovery_count=2)
    runtime = FakeRuntimeState(validated_claim=claim)
    agent_worker = AgentWorker(
        sessions,  # type: ignore[arg-type]
        FailingRunner(),
        runtime_repository_factory=runtime.repository,  # type: ignore[arg-type]
        worker_id="agent-worker-1",
        run_lease_duration=timedelta(seconds=30),
        heartbeat_interval=10,
        retry_base_seconds=2,
        retry_max_seconds=10,
    )

    outcome = asyncio.run(agent_worker._execute_claim(claim))

    assert outcome.status is AttemptOutcomeStatus.RETRY
    settlement = runtime.settlement_arguments[0]
    assert settlement["outcome"] is AgentAttemptOutcome.RETRY
    assert settlement["error_code"] == "AGENT_ATTEMPT_EXCEPTION"
    delay = settlement["retry_at"] - datetime.now(UTC)
    assert timedelta(seconds=7) < delay <= timedelta(seconds=8)


def test_concurrent_cancel_during_graph_refresh_settles_without_error_log(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    async def exercise() -> None:
        class CancellationRaceRunner:
            def __init__(self) -> None:
                self.started = asyncio.Event()
                self.cancel_requested = asyncio.Event()

            async def run_attempt(self, _claim: RunLeaseClaim) -> AttemptOutcome:
                self.started.set()
                await self.cancel_requested.wait()
                raise AgentRunCancellationRequestedError(
                    "Run entered cancelling during authorization refresh"
                )

        sessions = FakeSessionFactory()
        claimed = run_claim(status=AgentRunStatus.RUNNING)
        current = run_claim(status=AgentRunStatus.CANCELLING)
        runtime = FakeRuntimeState(validated_claim=current)
        runner = CancellationRaceRunner()
        log = MagicMock()
        monkeypatch.setattr(worker_module, "logger", log)
        agent_worker = AgentWorker(
            sessions,  # type: ignore[arg-type]
            runner,
            runtime_repository_factory=runtime.repository,  # type: ignore[arg-type]
            worker_id="agent-worker-1",
            run_lease_duration=timedelta(seconds=30),
            heartbeat_interval=10,
        )

        execution = asyncio.create_task(agent_worker._execute_claim(claimed))
        await runner.started.wait()
        runner.cancel_requested.set()
        outcome = await execution

        assert outcome.status is AttemptOutcomeStatus.CANCELLED
        settlement = runtime.settlement_arguments[0]
        assert settlement["outcome"] is AgentAttemptOutcome.CANCELLED
        assert settlement["error_code"] is None
        assert settlement["terminal_reason"] == "cancelled"
        log.info.assert_called_once()
        log.exception.assert_not_called()
        assert sessions.all_closed

    asyncio.run(exercise())


def test_heartbeat_database_error_also_fails_closed_and_cancels_graph() -> None:
    async def exercise() -> None:
        sessions = FakeSessionFactory()
        outbox = FakeOutboxState()
        runtime = FakeRuntimeState(
            recoverable_claims=[run_claim()],
            renew_results=[ConnectionError("database unavailable")],
        )
        runner = BlockingRunner(sessions)

        async def heartbeat_tick(_delay: float) -> None:
            assert sessions.all_closed
            await asyncio.sleep(0)

        agent_worker = worker(
            sessions,
            outbox,
            runtime,
            runner,
            heartbeat_interval=1,
            sleep=heartbeat_tick,
        )
        with pytest.raises(
            AgentRunLeaseLostError,
            match="could not prove ownership",
        ):
            await agent_worker.run_once()

        assert runner.cancelled.is_set()
        assert sessions.all_closed

    asyncio.run(exercise())


def test_hung_heartbeat_times_out_cancels_graph_and_releases_claim() -> None:
    async def exercise() -> None:
        sessions = FakeSessionFactory()
        outbox = FakeOutboxState()
        runtime = FakeRuntimeState(
            recoverable_claims=[run_claim()],
            renew_blocker=asyncio.Event(),
        )
        runner = BlockingRunner(sessions)

        async def heartbeat_tick(_delay: float) -> None:
            assert sessions.all_closed
            await asyncio.sleep(0)

        agent_worker = worker(
            sessions,
            outbox,
            runtime,
            runner,
            heartbeat_interval=1,
            heartbeat_renewal_timeout=0.01,
            sleep=heartbeat_tick,
        )
        with pytest.raises(AgentRunLeaseLostError, match="renewal timed out"):
            await asyncio.wait_for(agent_worker.run_once(), timeout=1)

        assert runner.cancelled.is_set()
        assert runtime.renew_arguments[0]["attempt_count"] == 4
        assert runtime.release_arguments[0]["attempt_count"] == 4
        assert sessions.all_closed

    asyncio.run(exercise())


def test_worker_rejects_heartbeat_deadline_that_can_cross_lease_expiry() -> None:
    sessions = FakeSessionFactory()
    outbox = FakeOutboxState()
    runtime = FakeRuntimeState()
    runner = RecordingRunner(sessions)

    with pytest.raises(
        ValueError,
        match="interval plus renewal timeout must be shorter",
    ):
        worker(
            sessions,
            outbox,
            runtime,
            runner,
            run_lease_duration=timedelta(seconds=30),
            heartbeat_interval=20,
            heartbeat_renewal_timeout=10,
        )


def test_run_starts_periodic_recovery_sweep() -> None:
    async def exercise() -> None:
        sessions = FakeSessionFactory()
        outbox = FakeOutboxState()
        expected_claim = run_claim()
        runtime = FakeRuntimeState(recoverable_claims=[expected_claim])
        runner = SignallingRunner()
        agent_worker = worker(  # type: ignore[arg-type]
            sessions,
            outbox,
            runtime,
            runner,
        )

        worker_task = asyncio.create_task(agent_worker.run())
        await asyncio.wait_for(runner.completed.wait(), timeout=1)
        agent_worker.stop()
        await asyncio.wait_for(worker_task, timeout=1)

        assert runner.claims == [expected_claim]
        assert len(runtime.recoverable_arguments) >= 1
        assert sessions.all_closed

    asyncio.run(exercise())
