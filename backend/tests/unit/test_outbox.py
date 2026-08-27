from __future__ import annotations

import asyncio
from datetime import UTC, datetime, timedelta
from unittest.mock import AsyncMock, MagicMock

import pytest
from sqlalchemy.dialects import postgresql

from artifex.models import Base
from artifex.models.outbox import OutboxEvent, OutboxEventType, OutboxStatus
from artifex.storage.postgres.outbox import OutboxRepository


def make_event(*, retry_count: int = 0) -> OutboxEvent:
    return OutboxEvent(
        event_id="evt_001",
        event_type="job.published",
        aggregate_type="job",
        aggregate_id="job_001",
        payload={"job_id": "job_001", "job_version_id": "jobv_001"},
        status=OutboxStatus.PENDING.value,
        retry_count=retry_count,
        available_at=datetime(2026, 7, 19, tzinfo=UTC),
        created_at=datetime(2026, 7, 19, tzinfo=UTC),
        workspace_id="ws_default",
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
        "locked_by",
        "locked_until",
        "attempt_count",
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

    event = repository.enqueue_job_published(
        job_id="job_001",
        job_version_id="jobv_001",
    )

    assert event.event_type == "job.published"
    assert event.aggregate_type == "job"
    assert event.aggregate_id == "job_001"
    assert event.payload == {
        "job_id": "job_001",
        "job_version_id": "jobv_001",
    }
    assert event.available_at is not None
    assert session.add.call_count == 2
    assert session.add.call_args_list[0].args == (event,)
    retrieval_event = session.add.call_args_list[1].args[0]
    assert retrieval_event.event_type == "job.retrieval.updated"
    assert retrieval_event.payload == {
        "job_id": "job_001",
        "job_version_id": "jobv_001",
    }
    session.commit.assert_not_called()


def test_repository_enqueues_idempotent_evidence_projection_event() -> None:
    async def exercise() -> None:
        session = MagicMock()
        session.execute = AsyncMock()
        repository = OutboxRepository(session)

        await repository.enqueue_evidence_projection_required(
            workspace_id="ws_a",
            version_id="kver_1",
            document_id="kdoc_1",
        )

        statement = session.execute.await_args.args[0]
        compiled = statement.compile(dialect=postgresql.dialect())
        assert compiled.params["event_id"] == "evt_evidence_projection_kver_1"
        assert compiled.params["event_type"] == "knowledge.updated"
        assert compiled.params["aggregate_type"] == "knowledge_document"
        assert compiled.params["aggregate_id"] == "kdoc_1"
        assert compiled.params["payload"] == {
            "version_id": "kver_1",
            "document_id": "kdoc_1",
        }
        assert "ON CONFLICT (event_id) DO NOTHING" in str(compiled)
        session.commit.assert_not_called()

    asyncio.run(exercise())


def test_repository_enqueues_job_quality_scoring_request_without_committing() -> None:
    session = MagicMock()
    repository = OutboxRepository(session)

    event = repository.enqueue_job_quality_scoring_requested(
        job_id="job_001",
        job_version_id="jobv_002",
        revision_id="exrev_002",
    )

    assert event.event_type == "job.quality.scoring.requested"
    assert event.aggregate_type == "job"
    assert event.aggregate_id == "job_001"
    assert event.payload == {
        "job_id": "job_001",
        "job_version_id": "jobv_002",
        "revision_id": "exrev_002",
    }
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
    assert session.add.call_count == 2
    assert session.add.call_args_list[0].args == (event,)
    retrieval_event = session.add.call_args_list[1].args[0]
    assert retrieval_event.event_type == "skill.retrieval.updated"
    assert retrieval_event.payload == {"skill_ids": ["skill_python"]}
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
    assert session.add.call_count == 4
    job_retrieval_event = session.add.call_args_list[1].args[0]
    skill_retrieval_event = session.add.call_args_list[3].args[0]
    assert job_retrieval_event.event_type == "job.retrieval.deleted"
    assert job_retrieval_event.payload == {
        "job_id": "job_001",
        "job_version_id": "jobv_001",
    }
    assert skill_retrieval_event.event_type == "skill.retrieval.deleted"
    assert skill_retrieval_event.payload == {"skill_ids": ["skill_python"]}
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
    assert session.add.call_count == 2
    assert session.add.call_args_list[0].args == (event,)
    retrieval_event = session.add.call_args_list[1].args[0]
    assert retrieval_event.event_type == "skill.retrieval.updated"
    assert retrieval_event.payload == {
        "skill_ids": ["skill_python", "skill_a", "skill_z"]
    }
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


def test_repository_enqueues_agent_run_wakeup_without_committing() -> None:
    session = MagicMock()
    repository = OutboxRepository(session)

    event = repository.enqueue_agent_run_wakeup("run_001")

    assert OutboxEventType.AGENT_RUN_WAKEUP.value == "agent.run.wakeup"
    assert event.event_type == "agent.run.wakeup"
    assert event.aggregate_type == "agent_run"
    assert event.aggregate_id == "run_001"
    assert event.payload == {"run_id": "run_001"}
    session.add.assert_called_once_with(event)
    session.commit.assert_not_called()


def test_repository_claims_pending_event_with_skip_locked() -> None:
    session = MagicMock()
    event = make_event()
    session.scalar = AsyncMock(return_value=event)
    now = datetime(2026, 7, 19, 12, tzinfo=UTC)

    result = asyncio.run(
        OutboxRepository(session).claim_next_event(
            event_types=(OutboxEventType.JOB_PUBLISHED,),
            now=now,
        )
    )

    assert result is event
    statement = session.scalar.await_args.args[0]
    assert statement._for_update_arg is not None
    assert statement._for_update_arg.skip_locked is True
    compiled = str(statement.compile(compile_kwargs={"literal_binds": True}))
    assert "outbox_events.status = 'pending'" in compiled
    assert "outbox_events.available_at <=" in compiled
    assert "outbox_events.event_type IN ('job.published')" in compiled
    assert OutboxEventType.AGENT_RUN_WAKEUP.value not in compiled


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


def test_repository_claims_detached_lease_with_aggregate_order_guard() -> None:
    session = MagicMock()
    event = make_event()
    session.scalar = AsyncMock(return_value=event)
    session.flush = AsyncMock()
    now = datetime(2026, 7, 19, 12, tzinfo=UTC)

    claim = asyncio.run(
        OutboxRepository(session).claim_next_event_with_lease(
            event_types=(
                OutboxEventType.JOB_PUBLISHED,
                OutboxEventType.JOB_ARCHIVED,
            ),
            worker_id="graph-worker-1",
            lease_duration=timedelta(minutes=5),
            now=now,
            enforce_aggregate_order=True,
        )
    )

    assert claim is not None
    assert claim.event_id == "evt_001"
    assert claim.attempt_count == 1
    assert claim.reclaimed is False
    assert claim.payload is not event.payload
    assert event.locked_by == "graph-worker-1"
    assert event.locked_until == now + timedelta(minutes=5)
    assert event.attempt_count == 1
    session.flush.assert_awaited_once_with()
    statement = session.scalar.await_args.args[0]
    assert statement._for_update_arg is not None
    assert statement._for_update_arg.skip_locked is True
    compiled = str(statement.compile(compile_kwargs={"literal_binds": True}))
    assert "outbox_events.locked_until IS NULL" in compiled
    assert "outbox_events.locked_until <=" in compiled
    assert "NOT (EXISTS" in compiled
    assert "outbox_events_1.workspace_id = outbox_events.workspace_id" in compiled
    assert "outbox_events_1.aggregate_type = outbox_events.aggregate_type" in compiled
    assert "outbox_events_1.aggregate_id = outbox_events.aggregate_id" in compiled
    assert "outbox_events_1.status = 'pending'" in compiled
    assert "outbox_events_1.created_at < outbox_events.created_at" in compiled


def test_repository_renews_locks_and_releases_only_exact_claim() -> None:
    event = make_event()
    event.locked_by = "graph-worker-1"
    event.locked_until = datetime(2026, 7, 19, 12, 5, tzinfo=UTC)
    event.attempt_count = 2
    session = MagicMock()
    update_result = MagicMock(rowcount=1)
    session.execute = AsyncMock(return_value=update_result)
    session.scalar = AsyncMock(return_value=event)
    repository = OutboxRepository(session)
    now = datetime(2026, 7, 19, 12, tzinfo=UTC)

    renewed = asyncio.run(
        repository.renew_claim(
            event_id=event.event_id,
            worker_id="graph-worker-1",
            attempt_count=2,
            now=now,
            locked_until=now + timedelta(minutes=5),
        )
    )
    locked = asyncio.run(
        repository.lock_active_claim(
            event_id=event.event_id,
            worker_id="graph-worker-1",
            attempt_count=2,
            now=now,
        )
    )
    released = asyncio.run(
        repository.release_claim(
            event_id=event.event_id,
            worker_id="graph-worker-1",
            attempt_count=2,
        )
    )

    assert renewed is True
    assert locked is event
    assert released is True
    assert event.locked_by is None
    assert event.locked_until is None
    renew_statement = session.execute.await_args.args[0]
    compiled_renew = str(
        renew_statement.compile(compile_kwargs={"literal_binds": True})
    )
    assert "outbox_events.locked_by = 'graph-worker-1'" in compiled_renew
    assert "outbox_events.attempt_count = 2" in compiled_renew
    for call in session.scalar.await_args_list:
        statement = call.args[0]
        assert statement._for_update_arg is not None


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


def test_repository_rejects_missing_or_empty_single_claim_whitelist() -> None:
    session = MagicMock()
    session.scalar = AsyncMock()
    repository = OutboxRepository(session)

    with pytest.raises(TypeError):
        repository.claim_next_event()  # type: ignore[call-arg]
    with pytest.raises(ValueError, match="at least one explicit event type"):
        asyncio.run(
            repository.claim_next_event(event_types=None)  # type: ignore[arg-type]
        )
    with pytest.raises(ValueError, match="at least one explicit event type"):
        asyncio.run(repository.claim_next_event(event_types=()))
    with pytest.raises(ValueError, match="at least one explicit event type"):
        asyncio.run(repository.claim_next_event(event_types=("   ",)))
    with pytest.raises(ValueError, match="must be an explicit sequence"):
        asyncio.run(
            repository.claim_next_event(
                event_types=OutboxEventType.JOB_PUBLISHED,  # type: ignore[arg-type]
            )
        )

    session.scalar.assert_not_awaited()


def test_repository_rejects_missing_or_empty_batch_claim_whitelist() -> None:
    session = MagicMock()
    session.scalars = AsyncMock()
    repository = OutboxRepository(session)

    with pytest.raises(TypeError):
        repository.claim_events(limit=10)  # type: ignore[call-arg]
    with pytest.raises(ValueError, match="at least one explicit event type"):
        asyncio.run(repository.claim_events(event_types=(), limit=10))
    with pytest.raises(ValueError, match="at least one explicit event type"):
        asyncio.run(
            repository.claim_events(
                event_types=None,  # type: ignore[arg-type]
                limit=10,
            )
        )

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
    event.locked_by = "graph-worker-1"
    event.locked_until = processed_at + timedelta(minutes=5)

    OutboxRepository.mark_processed(event, now=processed_at)

    assert event.status == "processed"
    assert event.processed_at == processed_at
    assert event.last_error is None
    assert event.locked_by is None
    assert event.locked_until is None

    event = make_event()
    event.locked_by = "graph-worker-1"
    event.locked_until = processed_at + timedelta(minutes=5)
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
    assert event.locked_by is None
    assert event.locked_until is None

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


def test_repository_requeues_failed_event_without_erasing_failure_diagnostics() -> None:
    recovered_at = datetime(2026, 7, 19, 12, tzinfo=UTC)
    event = make_event(retry_count=3)
    event.status = OutboxStatus.FAILED.value
    event.last_error = "RateLimitError: quota exhausted"
    event.attempt_count = 3

    OutboxRepository.requeue_failed(
        event,
        retry_delay=timedelta(minutes=10),
        now=recovered_at,
    )

    assert event.status == OutboxStatus.PENDING.value
    assert event.retry_count == 0
    assert event.attempt_count == 3
    assert event.available_at == recovered_at + timedelta(minutes=10)
    assert event.last_error == "RateLimitError: quota exhausted"
    assert event.processed_at is None
    assert event.locked_by is None
    assert event.locked_until is None


def test_repository_refuses_to_requeue_a_non_failed_event() -> None:
    event = make_event()

    with pytest.raises(ValueError, match="failed"):
        OutboxRepository.requeue_failed(event, retry_delay=timedelta())
