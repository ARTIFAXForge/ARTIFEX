from __future__ import annotations

import asyncio
from datetime import UTC, datetime
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

import pytest

from artifex.models.outbox import OutboxEvent, OutboxStatus
from artifex.ontology.skill_resolution_runner import (
    ClusterExecutionOutcome,
    SkillResolutionRunResult,
)
from artifex.ontology.skill_resolution_worker import SkillResolutionWorker
from artifex.ontology.skill_resolver import MergeCluster


def settings(**overrides: float | int) -> SimpleNamespace:
    values: dict[str, float | int] = {
        "skill_resolution_poll_interval_seconds": 60.0,
        "skill_resolution_event_batch_size": 1000,
        "skill_resolution_max_retries": 10,
        "skill_resolution_retry_base_seconds": 5.0,
        "skill_resolution_retry_max_seconds": 300.0,
    }
    values.update(overrides)
    return SimpleNamespace(**values)


def request_event(index: int, *, retry_count: int = 0) -> OutboxEvent:
    return OutboxEvent(
        event_id=f"evt_resolution_{index}",
        event_type="skill.resolution.requested",
        aggregate_type="import_task",
        aggregate_id=f"task_{index}",
        payload={"task_id": f"task_{index}"},
        status=OutboxStatus.PENDING.value,
        retry_count=retry_count,
        available_at=datetime.now(UTC),
    )


def successful_result() -> SkillResolutionRunResult:
    plan = MagicMock()
    plan.metrics.skill_count = 10
    plan.metrics.merged_cluster_count = 1
    plan.metrics.merged_skill_count = 1
    return SkillResolutionRunResult(plan=plan, outcomes=())


def failed_result() -> SkillResolutionRunResult:
    cluster = MergeCluster(
        target_skill_id="skill_excel",
        target_name="Excel",
        source_skill_ids=("skill_ms_excel",),
        source_names=("Microsoft Excel",),
        confidence=0.99,
        rules=("vendor_alias",),
        reasons=("explicit_product_alias",),
    )
    outcome = ClusterExecutionOutcome(
        status="failed",
        planned_cluster=cluster,
        error_type="RuntimeError",
        error_message="database unavailable",
        fatal=True,
    )
    return SkillResolutionRunResult(plan=MagicMock(), outcomes=(outcome,))


class FakeSession:
    def __init__(self) -> None:
        self.commit = AsyncMock()
        self.rollback = AsyncMock()

    async def __aenter__(self):
        return self

    async def __aexit__(self, *_args):
        return None


class FakeSessionFactory:
    def __init__(self) -> None:
        self.sessions: list[FakeSession] = []

    def __call__(self):
        session = FakeSession()
        self.sessions.append(session)
        return session


class FakeResolutionRepository:
    def __init__(self, *, acquired: bool = True) -> None:
        self.acquired = acquired
        self.try_lock_run = AsyncMock(side_effect=self._try_lock_run)

    async def _try_lock_run(self) -> bool:
        return self.acquired


class FakeImportTaskRepository:
    def __init__(self, terminal_ids: set[str]) -> None:
        self.terminal_ids = terminal_ids
        self.requested_ids: list[str] = []

    async def terminal_task_ids(self, task_ids: list[str]) -> set[str]:
        self.requested_ids = task_ids
        return set(task_ids) & self.terminal_ids


class FakeOutboxRepository:
    def __init__(self, batches: list[tuple[OutboxEvent, ...]]) -> None:
        self.batches = batches
        self.claim_calls: list[dict[str, object]] = []

    async def claim_events(self, **kwargs) -> tuple[OutboxEvent, ...]:
        self.claim_calls.append(kwargs)
        return self.batches.pop(0) if self.batches else ()

    @staticmethod
    def mark_processed(event: OutboxEvent, *, now=None) -> None:
        event.status = OutboxStatus.PROCESSED.value
        event.processed_at = now
        event.last_error = None

    @staticmethod
    def mark_retry_or_failed(
        event: OutboxEvent,
        *,
        error,
        max_retries: int,
        retry_delay,
        now=None,
    ) -> None:
        event.retry_count += 1
        event.last_error = f"{type(error).__name__}: {error}"
        if event.retry_count >= max_retries:
            event.status = OutboxStatus.FAILED.value
        else:
            event.status = OutboxStatus.PENDING.value
            event.available_at = now + retry_delay


def make_worker(
    *,
    batches: list[tuple[OutboxEvent, ...]],
    acquired: bool = True,
    worker_settings: SimpleNamespace | None = None,
    terminal_task_ids: set[str] | None = None,
) -> tuple[
    SkillResolutionWorker,
    FakeSessionFactory,
    FakeResolutionRepository,
    FakeOutboxRepository,
]:
    session_factory = FakeSessionFactory()
    resolution_repository = FakeResolutionRepository(acquired=acquired)
    outbox_repository = FakeOutboxRepository(batches)
    known_task_ids = {str(event.aggregate_id) for batch in batches for event in batch}
    import_task_repository = FakeImportTaskRepository(
        known_task_ids if terminal_task_ids is None else terminal_task_ids
    )
    worker = SkillResolutionWorker(
        session_factory,  # type: ignore[arg-type]
        worker_settings or settings(),  # type: ignore[arg-type]
        resolver=MagicMock(),
        resolution_repository_factory=lambda _session: resolution_repository,
        outbox_repository_factory=lambda _session: outbox_repository,
        import_task_repository_factory=lambda _session: import_task_repository,
    )
    return (
        worker,
        session_factory,
        resolution_repository,
        outbox_repository,
    )


def test_run_once_claims_after_global_lock_and_commits_success(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    events = (request_event(1), request_event(2))
    worker, sessions, resolution_repository, outbox_repository = make_worker(
        batches=[events]
    )
    execute = AsyncMock(return_value=successful_result())
    monkeypatch.setattr(
        "artifex.ontology.skill_resolution_worker.execute_resolution_run",
        execute,
    )

    assert asyncio.run(worker.run_once()) is True

    resolution_repository.try_lock_run.assert_awaited_once_with()
    assert outbox_repository.claim_calls[0]["limit"] == 1000
    assert [event.status for event in events] == ["processed", "processed"]
    sessions.sessions[0].commit.assert_awaited_once_with()
    sessions.sessions[0].rollback.assert_not_awaited()
    assert execute.await_args.kwargs == {"apply": True}


def test_run_once_does_not_claim_when_global_lock_is_busy(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    worker, sessions, _, outbox_repository = make_worker(
        batches=[(request_event(1),)],
        acquired=False,
    )
    execute = AsyncMock()
    monkeypatch.setattr(
        "artifex.ontology.skill_resolution_worker.execute_resolution_run",
        execute,
    )

    assert asyncio.run(worker.run_once()) is False

    assert outbox_repository.claim_calls == []
    execute.assert_not_awaited()
    sessions.sessions[0].rollback.assert_awaited_once_with()
    sessions.sessions[0].commit.assert_not_awaited()


def test_run_once_rolls_back_when_no_request_is_available(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    worker, sessions, _, _ = make_worker(batches=[()])
    execute = AsyncMock()
    monkeypatch.setattr(
        "artifex.ontology.skill_resolution_worker.execute_resolution_run",
        execute,
    )

    assert asyncio.run(worker.run_once()) is False

    execute.assert_not_awaited()
    sessions.sessions[0].rollback.assert_awaited_once_with()
    sessions.sessions[0].commit.assert_not_awaited()


def test_invalid_request_is_failed_without_running_global_resolution(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    event = request_event(1)
    event.payload = {"task_id": "task_other"}
    worker, sessions, _, _ = make_worker(batches=[(event,)])
    execute = AsyncMock()
    monkeypatch.setattr(
        "artifex.ontology.skill_resolution_worker.execute_resolution_run",
        execute,
    )

    assert asyncio.run(worker.run_once()) is True

    assert event.status == "failed"
    assert event.retry_count == 1
    assert "InvalidSkillResolutionRequestError" in event.last_error
    execute.assert_not_awaited()
    sessions.sessions[0].commit.assert_awaited_once_with()


def test_nonterminal_task_request_is_failed_without_running_resolution(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    event = request_event(1)
    worker, sessions, _, _ = make_worker(
        batches=[(event,)],
        terminal_task_ids=set(),
    )
    execute = AsyncMock()
    monkeypatch.setattr(
        "artifex.ontology.skill_resolution_worker.execute_resolution_run",
        execute,
    )

    assert asyncio.run(worker.run_once()) is True

    assert event.status == "failed"
    assert "not terminal" in event.last_error
    execute.assert_not_awaited()
    sessions.sessions[0].commit.assert_awaited_once_with()


def test_mixed_valid_and_invalid_requests_process_only_valid_event(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    valid = request_event(1)
    invalid = request_event(2)
    invalid.aggregate_type = "skill"
    worker, sessions, _, _ = make_worker(batches=[(invalid, valid)])
    execute = AsyncMock(return_value=successful_result())
    monkeypatch.setattr(
        "artifex.ontology.skill_resolution_worker.execute_resolution_run",
        execute,
    )

    assert asyncio.run(worker.run_once()) is True

    assert invalid.status == "failed"
    assert valid.status == "processed"
    execute.assert_awaited_once_with(
        worker._session_factory,
        worker._resolver,
        apply=True,
    )
    sessions.sessions[0].commit.assert_awaited_once_with()


def test_failed_cluster_run_reschedules_every_claimed_request(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    events = (request_event(1), request_event(2, retry_count=9))
    worker, sessions, _, _ = make_worker(batches=[events])
    monkeypatch.setattr(
        "artifex.ontology.skill_resolution_worker.execute_resolution_run",
        AsyncMock(return_value=failed_result()),
    )
    first_available_at = events[0].available_at

    assert asyncio.run(worker.run_once()) is True

    assert events[0].status == "pending"
    assert events[0].retry_count == 1
    assert events[0].available_at > first_available_at
    assert events[1].status == "failed"
    assert events[1].retry_count == 10
    assert "SkillResolutionRunFailedError" in events[0].last_error
    sessions.sessions[0].commit.assert_awaited_once_with()
    sessions.sessions[0].rollback.assert_not_awaited()


def test_executor_exception_is_recorded_without_escaping(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    event = request_event(1)
    worker, sessions, _, _ = make_worker(batches=[(event,)])
    monkeypatch.setattr(
        "artifex.ontology.skill_resolution_worker.execute_resolution_run",
        AsyncMock(side_effect=ConnectionError("postgres unavailable")),
    )

    assert asyncio.run(worker.run_once()) is True

    assert event.status == "pending"
    assert event.retry_count == 1
    assert event.last_error == "ConnectionError: postgres unavailable"
    sessions.sessions[0].commit.assert_awaited_once_with()
    sessions.sessions[0].rollback.assert_not_awaited()


def test_cancellation_rolls_back_and_leaves_request_pending(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    event = request_event(1)
    worker, sessions, _, _ = make_worker(batches=[(event,)])
    monkeypatch.setattr(
        "artifex.ontology.skill_resolution_worker.execute_resolution_run",
        AsyncMock(side_effect=asyncio.CancelledError()),
    )

    with pytest.raises(asyncio.CancelledError):
        asyncio.run(worker.run_once())

    assert event.status == "pending"
    assert event.retry_count == 0
    sessions.sessions[0].rollback.assert_awaited_once_with()
    sessions.sessions[0].commit.assert_not_awaited()


def test_notify_wakes_idle_worker_without_waiting_for_poll() -> None:
    worker, _, _, _ = make_worker(batches=[])
    calls = 0
    idle = asyncio.Event()

    async def run_once() -> bool:
        nonlocal calls
        calls += 1
        if calls == 1:
            idle.set()
            return False
        worker.stop()
        return False

    worker.run_once = run_once  # type: ignore[method-assign]

    async def exercise() -> None:
        task = asyncio.create_task(worker.run())
        await asyncio.wait_for(idle.wait(), timeout=1)
        await asyncio.sleep(0)
        worker.notify()
        await asyncio.wait_for(task, timeout=1)

    asyncio.run(exercise())

    assert calls == 2


def test_run_loop_survives_iteration_exception() -> None:
    worker, _, _, _ = make_worker(batches=[])
    calls = 0
    failed = asyncio.Event()

    async def run_once() -> bool:
        nonlocal calls
        calls += 1
        if calls == 1:
            failed.set()
            raise ConnectionError("temporary database failure")
        worker.stop()
        return False

    worker.run_once = run_once  # type: ignore[method-assign]

    async def exercise() -> None:
        task = asyncio.create_task(worker.run())
        await asyncio.wait_for(failed.wait(), timeout=1)
        worker.notify()
        await asyncio.wait_for(task, timeout=1)

    asyncio.run(exercise())

    assert calls == 2


def test_requests_arriving_during_run_are_coalesced_into_one_followup(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    first = (request_event(1),)
    followup = tuple(request_event(index) for index in range(2, 102))
    worker, _, _, _ = make_worker(batches=[first, followup])
    first_started = asyncio.Event()
    release_first = asyncio.Event()
    active = 0
    peak_active = 0
    calls = 0

    async def execute(*_args, **_kwargs) -> SkillResolutionRunResult:
        nonlocal active, calls, peak_active
        calls += 1
        active += 1
        peak_active = max(peak_active, active)
        try:
            if calls == 1:
                first_started.set()
                await release_first.wait()
            else:
                worker.stop()
            return successful_result()
        finally:
            active -= 1

    monkeypatch.setattr(
        "artifex.ontology.skill_resolution_worker.execute_resolution_run",
        execute,
    )

    async def exercise() -> None:
        task = asyncio.create_task(worker.run())
        await asyncio.wait_for(first_started.wait(), timeout=1)
        for _ in range(100):
            worker.notify()
        release_first.set()
        await asyncio.wait_for(task, timeout=1)

    asyncio.run(exercise())

    assert calls == 2
    assert peak_active == 1


def test_stop_wakes_idle_worker_and_exits_promptly() -> None:
    worker, _, _, _ = make_worker(batches=[])
    idle = asyncio.Event()

    async def run_once() -> bool:
        idle.set()
        return False

    worker.run_once = run_once  # type: ignore[method-assign]

    async def exercise() -> None:
        task = asyncio.create_task(worker.run())
        await asyncio.wait_for(idle.wait(), timeout=1)
        await asyncio.sleep(0)
        worker.stop()
        await asyncio.wait_for(task, timeout=1)

    asyncio.run(exercise())
