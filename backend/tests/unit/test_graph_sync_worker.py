from __future__ import annotations

import asyncio
from datetime import UTC, datetime
from typing import Any
from unittest.mock import AsyncMock, MagicMock

import pytest
from pydantic import SecretStr

from artifex.core.settings import Settings
from artifex.graph.projection import JobGraphProjection
from artifex.graph.sync_worker import GraphSyncWorker, NonRetryableGraphSyncError
from artifex.models.outbox import OutboxEvent, OutboxEventType


class FakeResult:
    async def consume(self) -> None:
        return None


def projection() -> JobGraphProjection:
    return JobGraphProjection(
        job_id="job_001",
        job_version_id="jobv_001",
        version=1,
        normalized_name="机器学习工程师",
        job_name="机器学习工程师",
        definition="负责机器学习系统研发。",
        field="artificial_intelligence",
        level="senior",
        status="published",
        confidence=0.9,
        published_at=datetime(2026, 7, 19, tzinfo=UTC),
        skills=(),
    )


class FakePostgresSession:
    def __init__(self, event: OutboxEvent | None) -> None:
        self.event = event
        self.scalar = AsyncMock(side_effect=self._scalar)
        self.commit = AsyncMock()
        self.rollback = AsyncMock()

    async def _scalar(self, statement: Any) -> OutboxEvent | None:
        if self.event is None:
            return None
        compiled = str(statement.compile(compile_kwargs={"literal_binds": True}))
        if (
            "outbox_events.event_type IN" in compiled
            and f"'{self.event.event_type}'" not in compiled
        ):
            return None
        return self.event

    async def __aenter__(self) -> FakePostgresSession:
        return self

    async def __aexit__(self, *_args: object) -> None:
        return None


class FakeTransaction:
    def __init__(self, error: BaseException | None = None) -> None:
        self.error = error
        self.calls: list[tuple[str, dict[str, Any]]] = []

    async def run(
        self,
        query: str,
        parameters: dict[str, Any],
    ) -> FakeResult:
        if self.error is not None:
            raise self.error
        self.calls.append((query, parameters))
        return FakeResult()


class FakeNeo4jSession:
    def __init__(self, transaction: FakeTransaction) -> None:
        self.transaction = transaction

    async def __aenter__(self) -> FakeNeo4jSession:
        return self

    async def __aexit__(self, *_args: object) -> None:
        return None

    async def execute_write(self, callback: Any, *args: object) -> Any:
        return await callback(self.transaction, *args)


def settings(*, max_retries: int = 3) -> Settings:
    return Settings(
        _env_file=None,
        llm_base_url="https://llm.example.com/v1",
        llm_api_key=SecretStr("secret-key"),
        llm_model="example-model",
        neo4j_user="neo4j",
        neo4j_password=SecretStr("neo4j-secret"),
        neo4j_db="neo4j",
        postgres_user="artifex",
        postgres_password=SecretStr("postgres-secret"),
        postgres_db="artifex",
        graph_sync_max_retries=max_retries,
    )


def event(*, event_type: str = "job.published") -> OutboxEvent:
    return OutboxEvent(
        event_id="evt_001",
        event_type=event_type,
        aggregate_type="job_version",
        aggregate_id="jobv_001",
        payload={"job_version_id": "jobv_001"},
        status="pending",
        retry_count=0,
        available_at=datetime(2026, 7, 19, tzinfo=UTC),
    )


def make_worker(
    outbox_event: OutboxEvent,
    *,
    neo4j_error: BaseException | None = None,
    max_retries: int = 3,
) -> tuple[GraphSyncWorker, FakePostgresSession, FakeTransaction]:
    postgres_session = FakePostgresSession(outbox_event)
    graph_projection_repository = MagicMock()
    graph_projection_repository.get_published_job_projection = AsyncMock(
        return_value=projection()
    )
    transaction = FakeTransaction(neo4j_error)
    neo4j_session = FakeNeo4jSession(transaction)
    worker = GraphSyncWorker(
        lambda: postgres_session,  # type: ignore[arg-type,return-value]
        lambda: neo4j_session,  # type: ignore[arg-type,return-value]
        settings(max_retries=max_retries),
        projection_repository_factory=lambda _session: (
            graph_projection_repository
        ),
    )
    return worker, postgres_session, transaction


def test_worker_marks_event_processed_only_after_neo4j_write() -> None:
    outbox_event = event()
    worker, postgres_session, transaction = make_worker(outbox_event)

    assert asyncio.run(worker.run_once()) is True

    assert outbox_event.status == "processed"
    assert outbox_event.processed_at is not None
    assert len(transaction.calls) == 1
    postgres_session.commit.assert_awaited_once_with()
    postgres_session.rollback.assert_not_awaited()


def test_worker_claims_only_graph_projection_events() -> None:
    outbox_event = event()
    worker, postgres_session, _ = make_worker(outbox_event)

    assert asyncio.run(worker.run_once()) is True

    statement = postgres_session.scalar.await_args.args[0]
    compiled = str(statement.compile(compile_kwargs={"literal_binds": True}))
    for event_type in (
        OutboxEventType.JOB_PUBLISHED,
        OutboxEventType.JOB_ARCHIVED,
        OutboxEventType.SKILL_PUBLISHED,
        OutboxEventType.SKILL_ARCHIVED,
        OutboxEventType.SKILL_MERGED,
    ):
        assert f"'{event_type.value}'" in compiled
    assert OutboxEventType.SKILL_RESOLUTION_REQUESTED.value not in compiled


def test_worker_retries_transient_neo4j_failure_without_losing_event() -> None:
    outbox_event = event()
    worker, postgres_session, _ = make_worker(
        outbox_event,
        neo4j_error=ConnectionError("neo4j unavailable"),
    )

    assert asyncio.run(worker.run_once()) is True

    assert outbox_event.status == "pending"
    assert outbox_event.retry_count == 1
    assert outbox_event.last_error == "ConnectionError: neo4j unavailable"
    postgres_session.commit.assert_awaited_once_with()


def test_worker_does_not_claim_unknown_event_type() -> None:
    outbox_event = event(event_type="unknown.event")
    worker, postgres_session, _ = make_worker(outbox_event)

    assert asyncio.run(worker.run_once()) is False

    assert outbox_event.status == "pending"
    assert outbox_event.retry_count == 0
    postgres_session.commit.assert_not_awaited()
    postgres_session.rollback.assert_not_awaited()


def test_worker_rejects_unknown_event_if_dispatch_is_invoked() -> None:
    outbox_event = event(event_type="unknown.event")
    worker, postgres_session, _ = make_worker(outbox_event)

    with pytest.raises(
        NonRetryableGraphSyncError,
        match="Unsupported graph sync event type",
    ):
        asyncio.run(worker._process_event(outbox_event, postgres_session))


def test_worker_rebuilds_affected_jobs_and_removes_merged_skills() -> None:
    outbox_event = OutboxEvent(
        event_id="evt_skill_merge_001",
        event_type="skill.merged",
        aggregate_type="skill",
        aggregate_id="skill_target",
        payload={
            "target_skill_id": "skill_target",
            "merged_skill_ids": ["skill_old_1", "skill_old_2"],
        },
        status="pending",
        retry_count=0,
        available_at=datetime(2026, 7, 19, tzinfo=UTC),
    )
    postgres_session = FakePostgresSession(outbox_event)
    projection_repository = MagicMock()
    projection_repository.list_published_job_version_ids_for_skill = AsyncMock(
        return_value=("jobv_001",)
    )
    projection_repository.get_published_job_projection = AsyncMock(
        return_value=projection()
    )
    transaction = FakeTransaction()
    neo4j_session = FakeNeo4jSession(transaction)
    worker = GraphSyncWorker(
        lambda: postgres_session,  # type: ignore[arg-type,return-value]
        lambda: neo4j_session,  # type: ignore[arg-type,return-value]
        settings(),
        projection_repository_factory=lambda _session: projection_repository,
    )

    assert asyncio.run(worker.run_once()) is True

    assert outbox_event.status == "processed"
    assert len(transaction.calls) == 2
    assert transaction.calls[1][1] == {
        "skill_ids": ["skill_old_1", "skill_old_2"],
        "workspace_id": "ws_default",
    }
    list_versions = (
        projection_repository.list_published_job_version_ids_for_skill
    )
    list_versions.assert_awaited_once_with("skill_target")


def test_worker_rebuilds_affected_jobs_when_a_skill_is_published() -> None:
    outbox_event = OutboxEvent(
        event_id="evt_skill_publish_001",
        event_type="skill.published",
        aggregate_type="skill",
        aggregate_id="skill_python",
        payload={"skill_id": "skill_python"},
        status="pending",
        retry_count=0,
        available_at=datetime(2026, 7, 22, tzinfo=UTC),
    )
    postgres_session = FakePostgresSession(outbox_event)
    projection_repository = MagicMock()
    projection_repository.list_published_job_version_ids_for_skill = AsyncMock(
        return_value=("jobv_001",)
    )
    projection_repository.get_published_job_projection = AsyncMock(
        return_value=projection()
    )
    transaction = FakeTransaction()
    neo4j_session = FakeNeo4jSession(transaction)
    worker = GraphSyncWorker(
        lambda: postgres_session,  # type: ignore[arg-type,return-value]
        lambda: neo4j_session,  # type: ignore[arg-type,return-value]
        settings(),
        projection_repository_factory=lambda _session: projection_repository,
    )

    assert asyncio.run(worker.run_once()) is True

    assert outbox_event.status == "processed"
    assert len(transaction.calls) == 1
    list_versions = (
        projection_repository.list_published_job_version_ids_for_skill
    )
    list_versions.assert_awaited_once_with("skill_python")


def test_worker_deletes_a_job_projection_when_its_publication_is_archived() -> None:
    outbox_event = OutboxEvent(
        event_id="evt_job_archive_001",
        event_type="job.archived",
        aggregate_type="job",
        aggregate_id="job_001",
        payload={"job_id": "job_001", "job_version_id": "jobv_001"},
        status="pending",
        retry_count=0,
        available_at=datetime(2026, 7, 22, tzinfo=UTC),
    )
    worker, _, transaction = make_worker(outbox_event)

    assert asyncio.run(worker.run_once()) is True

    assert outbox_event.status == "processed"
    assert len(transaction.calls) == 1
    assert transaction.calls[0][1] == {
        "job_id": "job_001",
        "workspace_id": "ws_default",
    }


def test_worker_rebuilds_affected_jobs_when_a_skill_is_archived() -> None:
    outbox_event = OutboxEvent(
        event_id="evt_skill_archive_001",
        event_type="skill.archived",
        aggregate_type="skill",
        aggregate_id="skill_python",
        payload={"skill_id": "skill_python"},
        status="pending",
        retry_count=0,
        available_at=datetime(2026, 7, 22, tzinfo=UTC),
    )
    postgres_session = FakePostgresSession(outbox_event)
    projection_repository = MagicMock()
    projection_repository.list_published_job_version_ids_for_skill = AsyncMock(
        return_value=("jobv_001",)
    )
    projection_repository.get_published_job_projection = AsyncMock(
        return_value=projection()
    )
    transaction = FakeTransaction()
    neo4j_session = FakeNeo4jSession(transaction)
    worker = GraphSyncWorker(
        lambda: postgres_session,  # type: ignore[arg-type,return-value]
        lambda: neo4j_session,  # type: ignore[arg-type,return-value]
        settings(),
        projection_repository_factory=lambda _session: projection_repository,
    )

    assert asyncio.run(worker.run_once()) is True

    assert outbox_event.status == "processed"
    assert len(transaction.calls) == 1
    projection_repository.list_published_job_version_ids_for_skill.assert_awaited_once_with(
        "skill_python"
    )
