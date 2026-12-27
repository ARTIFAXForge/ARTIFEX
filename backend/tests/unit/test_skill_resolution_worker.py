from __future__ import annotations

import asyncio
from contextlib import asynccontextmanager
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace
from typing import Any

import pytest
from sqlalchemy.dialects import postgresql

from artifex.models.import_task import ImportTask
from artifex.ontology.skill_resolution_runner import SkillResolutionRunResult
from artifex.ontology.skill_resolution_worker import SkillResolutionWorker


def _settings(**overrides: Any) -> SimpleNamespace:
    values = {
        "skill_resolution_poll_interval_seconds": 60.0,
        "skill_resolution_event_batch_size": 100,
        "skill_resolution_max_retries": 2,
        "skill_resolution_retry_base_seconds": 0.01,
        "skill_resolution_retry_max_seconds": 0.05,
        "skill_resolution_llm_max_continuation_pages": 2,
        "skill_resolution_semantic_mode": "off",
        "embedding_enabled": False,
    }
    values.update(overrides)
    return SimpleNamespace(**values)


class _Rows(list[ImportTask]):
    def all(self) -> list[ImportTask]:
        return list(self)


class _Session:
    def __init__(self, rows: list[ImportTask]) -> None:
        self.info: dict[str, object] = {}
        self.rows = rows
        self.commits = 0

    async def __aenter__(self) -> "_Session":
        return self

    async def __aexit__(self, *_args: object) -> None:
        return None

    @asynccontextmanager
    async def begin(self):
        yield
        self.commits += 1

    async def scalars(self, _statement: object) -> _Rows:
        return _Rows(self.rows)


class _Lease:
    def __init__(self) -> None:
        self.assert_owned_calls = 0

    async def assert_owned(self) -> None:
        self.assert_owned_calls += 1


class _Lock:
    def __init__(self, *, acquired: bool = True) -> None:
        self.lease = _Lease()
        self.acquired = acquired
        self.entered = 0
        self.exited = 0

    @asynccontextmanager
    async def try_acquire(self):
        self.entered += 1
        try:
            yield self.lease if self.acquired else None
        finally:
            self.exited += 1


def _task(**overrides: Any) -> ImportTask:
    values = dict(
        workspace_id="ws_default",
        task_id="task_1",
        source_id="src_1",
        status="succeeded",
        origin="manual",
        review_status="not_required",
        resolution_status="pending",
        resolution_page=1,
        resolution_retries=0,
        resolution_due_at=datetime.now(UTC) - timedelta(seconds=1),
        accepted_count=1,
        processed_count=1,
        failed_count=0,
        rejected_count=0,
    )
    values.update(overrides)
    return ImportTask(**values)


def _metrics(**overrides: int) -> SimpleNamespace:
    values = {
        "skill_count": 1,
        "focus_skill_count": 1,
        "evaluated_pair_count": 0,
        "candidate_pair_count": 0,
        "merged_cluster_count": 0,
        "merged_skill_count": 0,
        "llm_eligible_pair_count": 0,
        "llm_cached_pair_count": 0,
        "llm_selected_pair_count": 0,
        "llm_budget_skipped_pair_count": 0,
        "llm_reviewed_pair_count": 0,
        "llm_calls": 0,
        "llm_input_tokens": 0,
        "llm_output_tokens": 0,
        "llm_failed_batch_count": 0,
        "llm_batch_count": 0,
    }
    values.update(overrides)
    return SimpleNamespace(**values)


def _success() -> SkillResolutionRunResult:
    plan = SimpleNamespace(metrics=_metrics())
    return SkillResolutionRunResult(plan=plan, outcomes=())


def test_pending_query_requires_succeeded_task_and_due_pending_flag() -> None:
    statement = SkillResolutionWorker._pending()
    sql = str(
        statement.compile(
            dialect=postgresql.dialect(),
            compile_kwargs={"literal_binds": True},
        )
    )
    assert "import_tasks.status = 'succeeded'" in sql
    assert "import_tasks.deleted_at IS NULL" in sql
    assert "import_tasks.resolution_status = 'pending'" in sql


def test_run_once_returns_false_when_global_lock_is_busy() -> None:
    lock = _Lock(acquired=False)
    worker = SkillResolutionWorker(
        lambda: _Session([]),  # type: ignore[arg-type]
        _settings(),  # type: ignore[arg-type]
        lock,  # type: ignore[arg-type]
        resolver=SimpleNamespace(),
    )
    assert asyncio.run(worker.run_once()) is False
    assert lock.exited == 1


def test_success_settlement_marks_task_succeeded(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    task = _task()
    sessions = [_Session([task]), _Session([task])]
    lock = _Lock()

    async def execute(*_args: object, **_kwargs: object) -> SkillResolutionRunResult:
        return _success()

    monkeypatch.setattr(
        "artifex.ontology.skill_resolution_worker.execute_resolution_run",
        execute,
    )
    worker = SkillResolutionWorker(
        lambda: sessions.pop(0),  # type: ignore[arg-type]
        _settings(),  # type: ignore[arg-type]
        lock,  # type: ignore[arg-type]
        resolver=SimpleNamespace(),
    )
    assert asyncio.run(worker.run_once()) is True
    assert task.resolution_status == "succeeded"
    assert task.resolution_error is None
    assert lock.lease.assert_owned_calls == 1


def test_failure_retries_then_fails_at_budget(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    async def boom(*_args: object, **_kwargs: object) -> SkillResolutionRunResult:
        raise ConnectionError("database unavailable")

    monkeypatch.setattr(
        "artifex.ontology.skill_resolution_worker.execute_resolution_run",
        boom,
    )

    def run_once_for(task: ImportTask) -> None:
        sessions = [_Session([task]), _Session([task])]
        lock = _Lock()
        worker = SkillResolutionWorker(
            lambda: sessions.pop(0),  # type: ignore[arg-type]
            _settings(),  # type: ignore[arg-type]
            lock,  # type: ignore[arg-type]
            resolver=SimpleNamespace(),
        )
        assert asyncio.run(worker.run_once()) is True

    task = _task()
    run_once_for(task)
    assert task.resolution_status == "pending"
    assert task.resolution_retries == 1
    assert task.resolution_due_at is not None and task.resolution_due_at > datetime.now(UTC)
    assert "ConnectionError" in (task.resolution_error or "")

    task.resolution_due_at = datetime.now(UTC) - timedelta(seconds=1)
    run_once_for(task)
    assert task.resolution_status == "failed"
    assert task.resolution_retries == 2


def test_budget_continuation_advances_page_and_enforces_max_pages(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    plan = SimpleNamespace(metrics=_metrics(llm_budget_skipped_pair_count=3))

    async def deferred(*_args: object, **_kwargs: object) -> SkillResolutionRunResult:
        return SkillResolutionRunResult(plan=plan, outcomes=())

    monkeypatch.setattr(
        "artifex.ontology.skill_resolution_worker.execute_resolution_run",
        deferred,
    )
    task = _task()
    task.resolution_page = 2

    sessions = [_Session([task]), _Session([task])]
    worker = SkillResolutionWorker(
        lambda: sessions.pop(0),  # type: ignore[arg-type]
        _settings(skill_resolution_llm_max_continuation_pages=2),  # type: ignore[arg-type]
        _Lock(),  # type: ignore[arg-type]
        resolver=SimpleNamespace(),
    )
    assert asyncio.run(worker.run_once()) is True
    assert task.resolution_status == "failed"
    assert "分页" in (task.resolution_error or "")

    task = _task()
    task.resolution_page = 1
    sessions = [_Session([task]), _Session([task])]
    worker = SkillResolutionWorker(
        lambda: sessions.pop(0),  # type: ignore[arg-type]
        _settings(skill_resolution_llm_max_continuation_pages=2),  # type: ignore[arg-type]
        _Lock(),  # type: ignore[arg-type]
        resolver=SimpleNamespace(),
    )
    assert asyncio.run(worker.run_once()) is True
    assert task.resolution_status == "pending"
    assert task.resolution_page == 2
