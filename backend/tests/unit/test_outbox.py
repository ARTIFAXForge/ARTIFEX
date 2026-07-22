from __future__ import annotations

import asyncio
from datetime import UTC, datetime, timedelta
from unittest.mock import AsyncMock, MagicMock

from artifex.models import Base
from artifex.models.outbox import OutboxEvent, OutboxStatus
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
    }
    assert {index.name for index in table.indexes} == {
        "ix_outbox_events_aggregate",
        "ix_outbox_events_pending",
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
