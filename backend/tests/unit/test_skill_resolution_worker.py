from __future__ import annotations

import asyncio
from contextlib import asynccontextmanager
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
from artifex.storage.postgres.skill_resolution import (
    SkillResolutionRunLockLostError,
)


def settings(**overrides: float | int) -> SimpleNamespace:
    values: dict[str, float | int] = {
        "skill_resolution_poll_interval_seconds": 60.0,
        "skill_resolution_event_batch_size": 1000,
        "skill_resolution_max_retries": 10,
        "skill_resolution_retry_base_seconds": 5.0,
        "skill_resolution_retry_max_seconds": 300.0,
        "skill_resolution_llm_max_continuation_pages": 16,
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
    plan.metrics.llm_failed_batch_count = 0
    plan.metrics.llm_budget_skipped_pair_count = 0
    return SkillResolutionRunResult(plan=plan, outcomes=())


def budget_deferred_result() -> SkillResolutionRunResult:
    plan = MagicMock()
    plan.metrics.llm_failed_batch_count = 0
    plan.metrics.llm_budget_skipped_pair_count = 3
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


def partially_reviewed_result() -> SkillResolutionRunResult:
    cluster = MergeCluster(
        target_skill_id="skill_excel",
        target_name="Excel",
        source_skill_ids=("skill_ms_excel",),
        source_names=("Microsoft Excel",),
        confidence=0.99,
        rules=("llm_reviewed_exact",),
        reasons=("same_entity_alias",),
    )
    plan = MagicMock()
    plan.metrics.llm_failed_batch_count = 1
    plan.metrics.llm_batch_count = 2
    plan.metrics.llm_reviewed_pair_count = 1
    return SkillResolutionRunResult(
        plan=plan,
        outcomes=(
            ClusterExecutionOutcome(
                status="applied",
                planned_cluster=cluster,
                actual_cluster=cluster,
            ),
        ),
    )


class FakeSession:
    def __init__(self, factory: FakeSessionFactory) -> None:
        self.factory = factory
        self.commit = AsyncMock()
        self.rollback = AsyncMock()

    async def __aenter__(self):
        self.factory.active += 1
        self.factory.peak = max(self.factory.peak, self.factory.active)
        return self

    async def __aexit__(self, *_args):
        self.factory.active -= 1
        return None


class FakeSessionFactory:
    def __init__(self) -> None:
        self.sessions: list[FakeSession] = []
        self.active = 0
        self.peak = 0

    def __call__(self):
        session = FakeSession(self)
        self.sessions.append(session)
        return session


class FakeLease:
    def __init__(self) -> None:
        self.assert_owned = AsyncMock()


class FakeRunLock:
    def __init__(self, *, acquired: bool = True) -> None:
        self.acquired = acquired
        self.lease = FakeLease()
        self.entered = 0
        self.exited = 0

    @asynccontextmanager
    async def try_acquire(self):
        self.entered += 1
        try:
            yield self.lease if self.acquired else None
        finally:
            self.exited += 1


class FakeImportTaskRepository:
    def __init__(self, terminal_ids: set[str]) -> None:
        self.terminal_ids = terminal_ids

    async def terminal_task_ids(self, task_ids: list[str]) -> set[str]:
        return set(task_ids) & self.terminal_ids


def _snapshot(event: OutboxEvent) -> OutboxEvent:
    return OutboxEvent(
        event_id=str(event.event_id),
        event_type=str(event.event_type),
        aggregate_type=event.aggregate_type,
        aggregate_id=event.aggregate_id,
        payload=dict(event.payload),
        status=event.status,
        retry_count=event.retry_count,
        available_at=event.available_at,
        processed_at=event.processed_at,
        last_error=event.last_error,
    )


class FakeOutboxRepository:
    def __init__(self, batches: list[tuple[OutboxEvent, ...]]) -> None:
        self.batches = [tuple(str(event.event_id) for event in batch) for batch in batches]
        self.store = {
            str(event.event_id): event for batch in batches for event in batch
        }
        self.claim_calls: list[dict[str, object]] = []
        self.claimed_objects: list[OutboxEvent] = []
        self.locked_objects: list[OutboxEvent] = []
        self.lock_calls: list[tuple[str, ...]] = []

    async def claim_events(self, **kwargs) -> tuple[OutboxEvent, ...]:
        self.claim_calls.append(kwargs)
        ids = self.batches.pop(0) if self.batches else ()
        events = tuple(_snapshot(self.store[event_id]) for event_id in ids)
        self.claimed_objects.extend(events)
        return events

    async def lock_pending_events(self, event_ids, **_kwargs):
        normalized_ids = tuple(sorted(set(event_ids)))
        self.lock_calls.append(normalized_ids)
        events = tuple(
            _snapshot(self.store[event_id])
            for event_id in normalized_ids
            if self.store[event_id].status == OutboxStatus.PENDING.value
        )
        self.locked_objects.extend(events)
        return events

    def mark_processed(self, event: OutboxEvent, *, now=None) -> None:
        stored = self.store[str(event.event_id)]
        for value in (event, stored):
            value.status = OutboxStatus.PROCESSED.value
            value.processed_at = now
            value.last_error = None

    def mark_retry_or_failed(
        self,
        event: OutboxEvent,
        *,
        error,
        max_retries: int,
        retry_delay,
        now=None,
    ) -> None:
        stored = self.store[str(event.event_id)]
        retry_count = event.retry_count + 1
        status = (
            OutboxStatus.FAILED.value
            if retry_count >= max_retries
            else OutboxStatus.PENDING.value
        )
        for value in (event, stored):
            value.retry_count = retry_count
            value.last_error = f"{type(error).__name__}: {error}"
            value.status = status
            if status == OutboxStatus.PENDING.value:
                value.available_at = now + retry_delay

    def defer_pending(self, event: OutboxEvent, *, delay, now=None) -> None:
        stored = self.store[str(event.event_id)]
        for value in (event, stored):
            value.payload = dict(event.payload)
            value.status = OutboxStatus.PENDING.value
            value.available_at = now + delay
            value.processed_at = None
            value.last_error = None

    def mark_failed(self, event: OutboxEvent, *, error) -> None:
        stored = self.store[str(event.event_id)]
        for value in (event, stored):
            value.payload = dict(event.payload)
            value.status = OutboxStatus.FAILED.value
            value.processed_at = None
            value.last_error = f"{type(error).__name__}: {error}"


def make_worker(
    *,
    batches: list[tuple[OutboxEvent, ...]],
    acquired: bool = True,
    worker_settings: SimpleNamespace | None = None,
    terminal_task_ids: set[str] | None = None,
):
    session_factory = FakeSessionFactory()
    run_lock = FakeRunLock(acquired=acquired)
    outbox_repository = FakeOutboxRepository(batches)
    known_task_ids = {str(event.aggregate_id) for batch in batches for event in batch}
    import_task_repository = FakeImportTaskRepository(
        known_task_ids if terminal_task_ids is None else terminal_task_ids
    )
    worker = SkillResolutionWorker(
        session_factory,  # type: ignore[arg-type]
        worker_settings or settings(),  # type: ignore[arg-type]
        run_lock,  # type: ignore[arg-type]
        resolver=MagicMock(),
        outbox_repository_factory=lambda _session: outbox_repository,
        import_task_repository_factory=lambda _session: import_task_repository,
    )
    return worker, session_factory, run_lock, outbox_repository


def test_run_once_closes_claim_session_before_resolution_and_refetches(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    events = (request_event(1), request_event(2))
    worker, sessions, run_lock, outbox = make_worker(batches=[events])

    async def execute(*_args, **kwargs):
        assert sessions.active == 0
        assert [event.status for event in events] == ["pending", "pending"]
        assert kwargs["reviewer"] is None
        assert kwargs["run_lease"] is run_lock.lease
        return successful_result()

    monkeypatch.setattr(
        "artifex.ontology.skill_resolution_worker.execute_resolution_run",
        execute,
    )

    assert asyncio.run(worker.run_once()) is True

    assert [event.status for event in events] == ["processed", "processed"]
    assert len(sessions.sessions) == 2
    sessions.sessions[0].commit.assert_awaited_once_with()
    sessions.sessions[1].commit.assert_awaited_once_with()
    assert outbox.lock_calls == [("evt_resolution_1", "evt_resolution_2")]
    assert not ({id(value) for value in outbox.claimed_objects} & {
        id(value) for value in outbox.locked_objects
    })
    assert run_lock.lease.assert_owned.await_count == 1


def test_run_once_does_not_open_session_when_global_lock_is_busy(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    worker, sessions, run_lock, outbox = make_worker(
        batches=[(request_event(1),)],
        acquired=False,
    )
    execute = AsyncMock()
    monkeypatch.setattr(
        "artifex.ontology.skill_resolution_worker.execute_resolution_run",
        execute,
    )

    assert asyncio.run(worker.run_once()) is False

    assert sessions.sessions == []
    assert outbox.claim_calls == []
    assert run_lock.exited == 1
    execute.assert_not_awaited()


def test_run_once_rolls_back_short_claim_when_no_request_is_available(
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


@pytest.mark.parametrize("nonterminal", [False, True])
def test_invalid_request_is_failed_without_running_resolution(
    monkeypatch: pytest.MonkeyPatch,
    nonterminal: bool,
) -> None:
    event = request_event(1)
    if not nonterminal:
        event.payload = {"task_id": "task_other"}
    worker, sessions, _, _ = make_worker(
        batches=[(event,)],
        terminal_task_ids=set() if nonterminal else None,
    )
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
    assert len(sessions.sessions) == 1
    sessions.sessions[0].commit.assert_awaited_once_with()


def test_failed_run_uses_current_refetched_retry_count(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    events = (request_event(1), request_event(2, retry_count=9))
    worker, sessions, run_lock, outbox = make_worker(batches=[events])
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
    assert len(sessions.sessions) == 2
    assert outbox.lock_calls == [("evt_resolution_1", "evt_resolution_2")]
    assert run_lock.lease.assert_owned.await_count == 1


def test_failed_llm_batch_retries_after_successful_batches_are_applied(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    event = request_event(1)
    worker, sessions, run_lock, outbox = make_worker(
        batches=[(event,), (event,)]
    )
    execute = AsyncMock(
        side_effect=(partially_reviewed_result(), successful_result())
    )
    monkeypatch.setattr(
        "artifex.ontology.skill_resolution_worker.execute_resolution_run",
        execute,
    )
    first_available_at = event.available_at

    async def exercise_retry() -> None:
        assert await worker.run_once() is True
        assert event.status == "pending"
        assert event.retry_count == 1
        assert event.available_at > first_available_at
        assert "SkillResolutionLLMReviewFailedError" in event.last_error
        assert "failed_batch_count=1" in event.last_error

        event.available_at = datetime.now(UTC)
        assert await worker.run_once() is True

    asyncio.run(exercise_retry())

    assert event.status == "processed"
    assert event.retry_count == 1
    assert event.last_error is None
    assert execute.await_count == 2
    assert run_lock.lease.assert_owned.await_count == 2
    assert len(sessions.sessions) == 4
    assert outbox.lock_calls == [
        ("evt_resolution_1",),
        ("evt_resolution_1",),
    ]


def test_llm_budget_defers_without_consuming_retry_then_processes(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    event = request_event(1, retry_count=4)
    worker, sessions, run_lock, outbox = make_worker(batches=[(event,), (event,)])
    execute = AsyncMock(
        side_effect=(budget_deferred_result(), successful_result())
    )
    monkeypatch.setattr(
        "artifex.ontology.skill_resolution_worker.execute_resolution_run",
        execute,
    )
    first_available_at = event.available_at

    async def exercise_continuation() -> None:
        assert await worker.run_once() is True
        assert event.status == "pending"
        assert event.retry_count == 4
        assert event.available_at > first_available_at
        assert event.last_error is None
        assert event.payload["skill_resolution_llm_continuation_page"] == 2

        event.available_at = datetime.now(UTC)
        assert await worker.run_once() is True

    asyncio.run(exercise_continuation())

    assert event.status == "processed"
    assert event.retry_count == 4
    assert execute.await_count == 2
    assert run_lock.lease.assert_owned.await_count == 2
    assert len(sessions.sessions) == 4
    assert outbox.lock_calls == [
        ("evt_resolution_1",),
        ("evt_resolution_1",),
    ]


def test_llm_budget_page_limit_fails_request_without_more_quota(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    event = request_event(1, retry_count=4)
    event.payload["skill_resolution_llm_continuation_page"] = 2
    worker, sessions, run_lock, outbox = make_worker(
        batches=[(event,)],
        worker_settings=settings(
            skill_resolution_llm_max_continuation_pages=2,
        ),
    )
    execute = AsyncMock(return_value=budget_deferred_result())
    monkeypatch.setattr(
        "artifex.ontology.skill_resolution_worker.execute_resolution_run",
        execute,
    )

    assert asyncio.run(worker.run_once()) is True

    assert event.status == "failed"
    assert event.retry_count == 4
    assert "SkillResolutionLLMContinuationLimitError" in event.last_error
    assert "max_pages=2" in event.last_error
    assert run_lock.lease.assert_owned.await_count == 1
    assert len(sessions.sessions) == 2
    assert outbox.lock_calls == [("evt_resolution_1",)]


def test_llm_budget_defers_and_exhausts_mixed_requests_atomically(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    exhausted = request_event(1, retry_count=2)
    exhausted.payload["skill_resolution_llm_continuation_page"] = 2
    continuing = request_event(2, retry_count=3)
    worker, sessions, _, outbox = make_worker(
        batches=[(exhausted, continuing)],
        worker_settings=settings(
            skill_resolution_llm_max_continuation_pages=2,
        ),
    )
    monkeypatch.setattr(
        "artifex.ontology.skill_resolution_worker.execute_resolution_run",
        AsyncMock(return_value=budget_deferred_result()),
    )

    assert asyncio.run(worker.run_once()) is True

    assert exhausted.status == "failed"
    assert exhausted.retry_count == 2
    assert "SkillResolutionLLMContinuationLimitError" in exhausted.last_error
    assert continuing.status == "pending"
    assert continuing.retry_count == 3
    assert continuing.last_error is None
    assert continuing.payload["skill_resolution_llm_continuation_page"] == 2
    assert len(sessions.sessions) == 2
    assert outbox.lock_calls == [
        ("evt_resolution_1", "evt_resolution_2"),
    ]


def test_executor_exception_is_recorded_in_new_short_session(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    event = request_event(1)
    worker, sessions, run_lock, _ = make_worker(batches=[(event,)])
    monkeypatch.setattr(
        "artifex.ontology.skill_resolution_worker.execute_resolution_run",
        AsyncMock(side_effect=ConnectionError("postgres unavailable")),
    )

    assert asyncio.run(worker.run_once()) is True

    assert event.status == "pending"
    assert event.retry_count == 1
    assert event.last_error == "ConnectionError: postgres unavailable"
    assert len(sessions.sessions) == 2
    assert run_lock.lease.assert_owned.await_count == 1


@pytest.mark.parametrize(
    "completion",
    (
        "executor_exception",
        "failed_cluster",
        "failed_llm_batch",
        "budget_deferred",
        "successful",
    ),
)
def test_lost_global_lease_does_not_finalize_pending_request(
    monkeypatch: pytest.MonkeyPatch,
    completion: str,
) -> None:
    event = request_event(1, retry_count=9)
    worker, sessions, run_lock, outbox = make_worker(batches=[(event,)])
    if completion == "executor_exception":
        execute = AsyncMock(
            side_effect=ConnectionError("postgres unavailable")
        )
    else:
        result_by_completion = {
            "failed_cluster": failed_result(),
            "failed_llm_batch": partially_reviewed_result(),
            "budget_deferred": budget_deferred_result(),
            "successful": successful_result(),
        }
        execute = AsyncMock(return_value=result_by_completion[completion])
    monkeypatch.setattr(
        "artifex.ontology.skill_resolution_worker.execute_resolution_run",
        execute,
    )
    run_lock.lease.assert_owned.side_effect = SkillResolutionRunLockLostError(
        "技能解析全局锁所有权已丢失"
    )

    with pytest.raises(
        SkillResolutionRunLockLostError,
        match="所有权已丢失",
    ):
        asyncio.run(worker.run_once())

    assert event.status == "pending"
    assert event.retry_count == 9
    assert event.last_error is None
    assert event.processed_at is None
    assert event.payload == {"task_id": "task_1"}
    assert len(sessions.sessions) == 1
    assert outbox.lock_calls == []
    assert run_lock.lease.assert_owned.await_count == 1


def test_cancellation_keeps_committed_request_pending_and_releases_lock(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    event = request_event(1)
    worker, sessions, run_lock, outbox = make_worker(batches=[(event,)])
    started = asyncio.Event()
    release = asyncio.Event()

    async def execute(*_args, **_kwargs):
        assert sessions.active == 0
        started.set()
        await release.wait()

    monkeypatch.setattr(
        "artifex.ontology.skill_resolution_worker.execute_resolution_run",
        execute,
    )

    async def exercise() -> None:
        task = asyncio.create_task(worker.run_once())
        await asyncio.wait_for(started.wait(), timeout=1)
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task

    asyncio.run(exercise())

    assert event.status == "pending"
    assert event.retry_count == 0
    assert len(sessions.sessions) == 1
    sessions.sessions[0].commit.assert_awaited_once_with()
    assert outbox.lock_calls == []
    assert run_lock.exited == 1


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
    calls = 0
    active = 0
    peak_active = 0

    async def execute(*_args, **_kwargs):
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
        worker.stop()
        await asyncio.wait_for(task, timeout=1)

    asyncio.run(exercise())
