from __future__ import annotations

import asyncio
from datetime import UTC, datetime, timedelta
from unittest.mock import AsyncMock, MagicMock

from artifex.models import Base
from artifex.models.outbox import OutboxEvent, OutboxEventType, OutboxStatus
from artifex.storage.postgres.outbox import OutboxRepository


def make_event(*, retry_count: int = 0) -> OutboxEvent:
    return OutboxEvent(
        event_id="evt_001",
        event_type="job.published",
        aggregate_type="job_version",
        aggregate_id="jobv_001",
        payload={"job_version_id": "jobv_001"},
        status=OutboxStatus.PENDING.value,
        retry_count=retry_count,
        available_at=datetime(2026, 7, 19, tzinfo=UTC),
    )


def test_outbox_table_is_registered_with_retry_and_pending_index() -> None:
    table = Base.metadata.tables["outbox_events"]

    assert set(table.columns.keys()) == {
        "event_id",
        "event_type",
        "aggregate_type",
        "aggregate_id",
        "payload",
        "status",
        "retry_count",
        "available_at",
        "processed_at",
        "last_error",
        "created_at",
        "workspace_id",
    }
    assert {index.name for index in table.indexes} == {
        "ix_outbox_events_aggregate",
        "ix_outbox_events_pending",
        "ix_outbox_events_workspace_id",
    }


def test_repository_enqueues_job_event_without_committing() -> None:
    session = MagicMock()
    repository = OutboxRepository(session)

    event = repository.enqueue_job_published("jobv_001")

    assert event.event_type == "job.published"
    assert event.aggregate_type == "job_version"
    assert event.aggregate_id == "jobv_001"
    assert event.payload == {"job_version_id": "jobv_001"}
    assert event.available_at is not None
    session.add.assert_called_once_with(event)
    session.commit.assert_not_called()


def test_repository_enqueues_skill_publication_without_committing() -> None:
    session = MagicMock()
    repository = OutboxRepository(session)

    event = repository.enqueue_skill_published("skill_python")

    assert event.event_type == "skill.published"
    assert event.aggregate_type == "skill"
    assert event.aggregate_id == "skill_python"
    assert event.payload == {"skill_id": "skill_python"}
    session.add.assert_called_once_with(event)
    session.commit.assert_not_called()


def test_repository_enqueues_archive_events_without_committing() -> None:
    session = MagicMock()
    repository = OutboxRepository(session)

    job_event = repository.enqueue_job_archived(
        job_id="job_001",
        job_version_id="jobv_001",
    )
    skill_event = repository.enqueue_skill_archived("skill_python")

    assert job_event.event_type == "job.archived"
    assert job_event.aggregate_type == "job"
    assert job_event.aggregate_id == "job_001"
    assert job_event.payload == {
        "job_id": "job_001",
        "job_version_id": "jobv_001",
    }
    assert skill_event.event_type == "skill.archived"
    assert skill_event.aggregate_type == "skill"
    assert skill_event.aggregate_id == "skill_python"
    assert skill_event.payload == {"skill_id": "skill_python"}
    assert session.add.call_count == 2
    session.commit.assert_not_called()


def test_repository_enqueues_skill_merge_reason_without_committing() -> None:
    session = MagicMock()
    repository = OutboxRepository(session)

    event = repository.enqueue_skill_merged(
        target_skill_id="skill_python",
        merged_skill_ids=["skill_z", "skill_a"],
        reason="同义技能",
    )

    assert event.event_type == "skill.merged"
    assert event.aggregate_type == "skill"
    assert event.aggregate_id == "skill_python"
    assert event.payload == {
        "target_skill_id": "skill_python",
        "merged_skill_ids": ["skill_a", "skill_z"],
        "reason": "同义技能",
    }
    session.add.assert_called_once_with(event)
    session.commit.assert_not_called()


def test_repository_enqueues_skill_resolution_request_without_committing() -> None:
    session = MagicMock()
    repository = OutboxRepository(session)

    event = repository.enqueue_skill_resolution_requested("task_import_001")

    assert event.event_type == "skill.resolution.requested"
    assert event.aggregate_type == "import_task"
    assert event.aggregate_id == "task_import_001"
    assert event.payload == {"task_id": "task_import_001"}
    session.add.assert_called_once_with(event)
    session.commit.assert_not_called()


def test_repository_claims_pending_event_with_skip_locked() -> None:
    session = MagicMock()
    event = make_event()
    session.scalar = AsyncMock(return_value=event)
    now = datetime(2026, 7, 19, 12, tzinfo=UTC)

    result = asyncio.run(OutboxRepository(session).claim_next_event(now=now))

    assert result is event
    statement = session.scalar.await_args.args[0]
    assert statement._for_update_arg is not None
    assert statement._for_update_arg.skip_locked is True
    compiled = str(statement.compile(compile_kwargs={"literal_binds": True}))
    assert "outbox_events.status = 'pending'" in compiled
    assert "outbox_events.available_at <=" in compiled


def test_repository_filters_claim_by_event_types() -> None:
    session = MagicMock()
    event = make_event()
    session.scalar = AsyncMock(return_value=event)
    now = datetime(2026, 7, 19, 12, tzinfo=UTC)

    result = asyncio.run(
        OutboxRepository(session).claim_next_event(
            event_types=(
                OutboxEventType.JOB_PUBLISHED,
                OutboxEventType.SKILL_MERGED,
            ),
            now=now,
        )
    )

    assert result is event
    statement = session.scalar.await_args.args[0]
    compiled = str(statement.compile(compile_kwargs={"literal_binds": True}))
    assert "outbox_events.event_type IN ('job.published', 'skill.merged')" in compiled


def test_repository_claims_filtered_event_batch_with_skip_locked() -> None:
    session = MagicMock()
    first = make_event()
    second = make_event()
    second.event_id = "evt_002"
    rows = MagicMock()
    rows.all.return_value = [first, second]
    session.scalars = AsyncMock(return_value=rows)
    now = datetime(2026, 7, 19, 12, tzinfo=UTC)

    result = asyncio.run(
        OutboxRepository(session).claim_events(
            event_types=(OutboxEventType.SKILL_RESOLUTION_REQUESTED,),
            limit=100,
            now=now,
        )
    )

    assert result == (first, second)
    statement = session.scalars.await_args.args[0]
    assert statement._for_update_arg is not None
    assert statement._for_update_arg.skip_locked is True
    compiled = str(statement.compile(compile_kwargs={"literal_binds": True}))
    assert "outbox_events.event_type IN ('skill.resolution.requested')" in compiled
    assert "ORDER BY outbox_events.available_at, outbox_events.created_at, " in compiled
    assert "outbox_events.event_id" in compiled
    assert "LIMIT 100" in compiled


def test_repository_does_not_query_for_empty_event_type_filter() -> None:
    session = MagicMock()
    session.scalar = AsyncMock()
    session.scalars = AsyncMock()
    repository = OutboxRepository(session)

    next_event = asyncio.run(repository.claim_next_event(event_types=()))
    events = asyncio.run(repository.claim_events(event_types=(), limit=10))

    assert next_event is None
    assert events == ()
    session.scalar.assert_not_awaited()
    session.scalars.assert_not_awaited()


def test_repository_refetches_pending_events_for_update_in_stable_order() -> None:
    session = MagicMock()
    first = make_event()
    second = make_event()
    second.event_id = "evt_002"
    rows = MagicMock()
    rows.all.return_value = [first, second]
    session.scalars = AsyncMock(return_value=rows)

    result = asyncio.run(
        OutboxRepository(session).lock_pending_events(
            ["evt_002", "evt_001", "evt_002"],
            event_types=(OutboxEventType.SKILL_RESOLUTION_REQUESTED,),
        )
    )

    assert result == (first, second)
    statement = session.scalars.await_args.args[0]
    assert statement._for_update_arg is not None
    assert statement._for_update_arg.skip_locked is False
    compiled = str(statement.compile(compile_kwargs={"literal_binds": True}))
    assert "outbox_events.event_id IN ('evt_001', 'evt_002')" in compiled
    assert "outbox_events.status = 'pending'" in compiled
    assert "outbox_events.event_type IN ('skill.resolution.requested')" in compiled
    assert "ORDER BY outbox_events.event_id" in compiled


def test_repository_does_not_query_when_refetch_ids_are_empty() -> None:
    session = MagicMock()
    session.scalars = AsyncMock()

    result = asyncio.run(OutboxRepository(session).lock_pending_events([]))

    assert result == ()
    session.scalars.assert_not_awaited()


def test_repository_marks_success_and_exponential_retry_state() -> None:
    event = make_event()
    processed_at = datetime(2026, 7, 19, 12, tzinfo=UTC)

    OutboxRepository.mark_processed(event, now=processed_at)

    assert event.status == "processed"
    assert event.processed_at == processed_at
    assert event.last_error is None

    event = make_event()
    OutboxRepository.mark_retry_or_failed(
        event,
        error=ConnectionError("neo4j unavailable"),
        max_retries=3,
        retry_delay=timedelta(seconds=4),
        now=processed_at,
    )
    assert event.status == "pending"
    assert event.retry_count == 1
    assert event.available_at == processed_at + timedelta(seconds=4)
    assert event.last_error == "ConnectionError: neo4j unavailable"

    event.processed_at = processed_at
    event.last_error = "old error"
    retry_count = event.retry_count
    OutboxRepository.defer_pending(
        event,
        delay=timedelta(seconds=2),
        now=processed_at,
    )
    assert event.status == "pending"
    assert event.retry_count == retry_count
    assert event.available_at == processed_at + timedelta(seconds=2)
    assert event.processed_at is None
    assert event.last_error is None

    retry_count = event.retry_count
    OutboxRepository.mark_failed(
        event,
        error=RuntimeError("continuation limit"),
    )
    assert event.status == "failed"
    assert event.retry_count == retry_count
    assert event.processed_at is None
    assert event.last_error == "RuntimeError: continuation limit"

    event.retry_count = 2
    OutboxRepository.mark_retry_or_failed(
        event,
        error=RuntimeError("still unavailable"),
        max_retries=3,
        retry_delay=timedelta(seconds=8),
        now=processed_at,
    )
    assert event.status == "failed"
    assert event.retry_count == 3
