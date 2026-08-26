from __future__ import annotations

import asyncio
from dataclasses import replace
from datetime import UTC, datetime
from typing import Any
from unittest.mock import AsyncMock, MagicMock

import pytest
from pydantic import SecretStr

from artifex.core.settings import Settings
from artifex.graph.projection import JobGraphProjection
from artifex.graph.sync_worker import GraphSyncWorker, NonRetryableGraphSyncError
from artifex.models.outbox import OutboxEvent, OutboxEventType
from artifex.storage.postgres.outbox import OutboxEventClaim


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
        self.execute = AsyncMock(side_effect=self._execute)
        self.commit = AsyncMock()
        self.rollback = AsyncMock()
        self.flush = AsyncMock()
        self.info: dict[str, object] = {}
        self.active = False
        self.lease_renewed = asyncio.Event()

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

    async def _execute(self, _statement: Any) -> MagicMock:
        return MagicMock(rowcount=1)

    async def __aenter__(self) -> FakePostgresSession:
        assert self.active is False
        self.active = True
        return self

    async def __aexit__(self, *_args: object) -> None:
        self.active = False
        if self.execute.await_count:
            self.lease_renewed.set()
        return None


class LosingLeasePostgresSession(FakePostgresSession):
    async def _execute(self, _statement: Any) -> MagicMock:
        self.lease_renewed.set()
        return MagicMock(rowcount=0)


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


class BlockingTransaction(FakeTransaction):
    def __init__(self) -> None:
        super().__init__()
        self.started = asyncio.Event()
        self.release = asyncio.Event()

    async def run(
        self,
        query: str,
        parameters: dict[str, Any],
    ) -> FakeResult:
        self.started.set()
        await self.release.wait()
        return await super().run(query, parameters)


class FakeNeo4jSession:
    def __init__(
        self,
        transaction: FakeTransaction,
        postgres_session: FakePostgresSession | None = None,
    ) -> None:
        self.transaction = transaction
        self.postgres_session = postgres_session

    async def __aenter__(self) -> FakeNeo4jSession:
        return self

    async def __aexit__(self, *_args: object) -> None:
        return None

    async def execute_write(self, callback: Any, *args: object) -> Any:
        if self.postgres_session is not None:
            assert self.postgres_session.active is False
        return await callback(self.transaction, *args)


def settings(
    *,
    max_retries: int = 3,
    lease_seconds: float = 300,
    renew_interval_seconds: float = 60,
) -> Settings:
    return Settings(
        _env_file=None,
        neo4j_user="neo4j",
        neo4j_password=SecretStr("neo4j-secret"),
        neo4j_db="neo4j",
        postgres_user="artifex",
        postgres_password=SecretStr("postgres-secret"),
        postgres_db="artifex",
        graph_sync_max_retries=max_retries,
        graph_sync_lease_seconds=lease_seconds,
        graph_sync_lease_renew_interval_seconds=renew_interval_seconds,
    )


def event(*, event_type: str = "job.published") -> OutboxEvent:
    return OutboxEvent(
        event_id="evt_001",
        event_type=event_type,
        aggregate_type="job",
        aggregate_id="job_001",
        payload={"job_id": "job_001", "job_version_id": "jobv_001"},
        status="pending",
        retry_count=0,
        available_at=datetime(2026, 7, 19, tzinfo=UTC),
        created_at=datetime(2026, 7, 19, tzinfo=UTC),
        workspace_id="ws_default",
    )


def claim(outbox_event: OutboxEvent) -> OutboxEventClaim:
    return OutboxEventClaim(
        event_id=outbox_event.event_id,
        event_type=outbox_event.event_type,
        aggregate_type=outbox_event.aggregate_type,
        aggregate_id=outbox_event.aggregate_id,
        payload=dict(outbox_event.payload),
        workspace_id=outbox_event.workspace_id,
        retry_count=outbox_event.retry_count,
        attempt_count=outbox_event.attempt_count or 1,
        reclaimed=False,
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
    neo4j_session = FakeNeo4jSession(transaction, postgres_session)
    worker = GraphSyncWorker(
        lambda: postgres_session,  # type: ignore[arg-type,return-value]
        lambda: neo4j_session,  # type: ignore[arg-type,return-value]
        settings(max_retries=max_retries),
        projection_repository_factory=lambda _session: graph_projection_repository,
        worker_id="graph-worker-1",
    )
    return worker, postgres_session, transaction


def test_worker_marks_event_processed_only_after_neo4j_write() -> None:
    outbox_event = event()
    worker, postgres_session, transaction = make_worker(outbox_event)

    assert asyncio.run(worker.run_once()) is True

    assert outbox_event.status == "processed"
    assert outbox_event.processed_at is not None
    assert len(transaction.calls) == 1
    assert postgres_session.commit.await_count == 2
    postgres_session.rollback.assert_awaited_once_with()
    assert outbox_event.locked_by is None
    assert outbox_event.locked_until is None


def test_worker_claims_graph_projection_and_revision_diagnostic_events() -> None:
    outbox_event = event()
    worker, postgres_session, _ = make_worker(outbox_event)

    assert asyncio.run(worker.run_once()) is True

    statement = postgres_session.scalar.await_args_list[0].args[0]
    compiled = str(statement.compile(compile_kwargs={"literal_binds": True}))
    for event_type in (
        OutboxEventType.JOB_PUBLISHED,
        OutboxEventType.JOB_ARCHIVED,
        OutboxEventType.SKILL_PUBLISHED,
        OutboxEventType.SKILL_ARCHIVED,
        OutboxEventType.SKILL_MERGED,
        OutboxEventType.EXTRACTION_REVISION_CHANGED,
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
    assert postgres_session.commit.await_count == 2
    assert outbox_event.locked_by is None
    assert outbox_event.locked_until is None


def test_worker_cancellation_releases_only_its_durable_claim() -> None:
    async def exercise() -> None:
        outbox_event = event()
        postgres_session = FakePostgresSession(outbox_event)
        projection_repository = MagicMock()
        projection_repository.get_published_job_projection = AsyncMock(
            return_value=projection()
        )
        transaction = BlockingTransaction()
        neo4j_session = FakeNeo4jSession(transaction, postgres_session)
        worker = GraphSyncWorker(
            lambda: postgres_session,  # type: ignore[arg-type,return-value]
            lambda: neo4j_session,  # type: ignore[arg-type,return-value]
            settings(),
            projection_repository_factory=lambda _session: projection_repository,
            worker_id="graph-worker-1",
        )

        task = asyncio.create_task(worker.run_once())
        await asyncio.wait_for(transaction.started.wait(), timeout=1)
        assert postgres_session.active is False
        assert outbox_event.locked_by == "graph-worker-1"

        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task

        assert outbox_event.status == "pending"
        assert outbox_event.locked_by is None
        assert outbox_event.locked_until is None
        assert postgres_session.commit.await_count == 2

    asyncio.run(exercise())


def test_worker_renews_lease_while_neo4j_write_is_in_flight() -> None:
    async def exercise() -> None:
        outbox_event = event()
        postgres_session = FakePostgresSession(outbox_event)
        projection_repository = MagicMock()
        projection_repository.get_published_job_projection = AsyncMock(
            return_value=projection()
        )
        transaction = BlockingTransaction()
        worker = GraphSyncWorker(
            lambda: postgres_session,  # type: ignore[arg-type,return-value]
            lambda: FakeNeo4jSession(  # type: ignore[arg-type,return-value]
                transaction,
                postgres_session,
            ),
            settings(lease_seconds=1, renew_interval_seconds=0.01),
            projection_repository_factory=lambda _session: projection_repository,
            worker_id="graph-worker-1",
        )

        task = asyncio.create_task(worker.run_once())
        await asyncio.wait_for(transaction.started.wait(), timeout=1)
        await asyncio.wait_for(postgres_session.lease_renewed.wait(), timeout=1)

        assert postgres_session.active is False
        assert postgres_session.execute.await_count == 1

        transaction.release.set()
        assert await asyncio.wait_for(task, timeout=1) is True
        assert outbox_event.status == "processed"

    asyncio.run(exercise())


def test_worker_cancels_neo4j_write_after_lease_ownership_is_lost() -> None:
    async def exercise() -> None:
        outbox_event = event()
        postgres_session = LosingLeasePostgresSession(outbox_event)
        projection_repository = MagicMock()
        projection_repository.get_published_job_projection = AsyncMock(
            return_value=projection()
        )
        transaction = BlockingTransaction()
        worker = GraphSyncWorker(
            lambda: postgres_session,  # type: ignore[arg-type,return-value]
            lambda: FakeNeo4jSession(  # type: ignore[arg-type,return-value]
                transaction,
                postgres_session,
            ),
            settings(lease_seconds=1, renew_interval_seconds=0.01),
            projection_repository_factory=lambda _session: projection_repository,
            worker_id="graph-worker-1",
        )

        task = asyncio.create_task(worker.run_once())
        await asyncio.wait_for(transaction.started.wait(), timeout=1)
        await asyncio.wait_for(postgres_session.lease_renewed.wait(), timeout=1)

        assert await asyncio.wait_for(task, timeout=0.5) is True
        assert outbox_event.status == "pending"
        assert transaction.calls == []

    asyncio.run(exercise())


def test_worker_does_not_claim_unknown_event_type() -> None:
    outbox_event = event(event_type="unknown.event")
    worker, postgres_session, _ = make_worker(outbox_event)

    assert asyncio.run(worker.run_once()) is False

    assert outbox_event.status == "pending"
    assert outbox_event.retry_count == 0
    postgres_session.commit.assert_not_awaited()
    postgres_session.rollback.assert_awaited_once_with()


def test_worker_rejects_unknown_event_if_dispatch_is_invoked() -> None:
    outbox_event = event(event_type="unknown.event")
    worker, postgres_session, _ = make_worker(outbox_event)

    with pytest.raises(
        NonRetryableGraphSyncError,
        match="Unsupported graph sync event type",
    ):
        asyncio.run(worker._process_event(claim(outbox_event)))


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
        created_at=datetime(2026, 7, 19, tzinfo=UTC),
        workspace_id="ws_default",
    )
    postgres_session = FakePostgresSession(outbox_event)
    projection_repository = MagicMock()
    projection_repository.list_published_job_version_ids_for_skill = AsyncMock(
        return_value=("jobv_001", "jobv_002")
    )
    projection_repository.get_published_job_projections = AsyncMock(
        return_value=(
            projection(),
            replace(
                projection(),
                job_id="job_002",
                job_version_id="jobv_002",
            ),
        )
    )
    transaction = FakeTransaction()
    neo4j_session = FakeNeo4jSession(transaction, postgres_session)
    worker = GraphSyncWorker(
        lambda: postgres_session,  # type: ignore[arg-type,return-value]
        lambda: neo4j_session,  # type: ignore[arg-type,return-value]
        settings(),
        projection_repository_factory=lambda _session: projection_repository,
        worker_id="graph-worker-1",
    )

    assert asyncio.run(worker.run_once()) is True

    assert outbox_event.status == "processed"
    assert len(transaction.calls) == 2
    assert len(transaction.calls[0][1]["jobs"]) == 2
    assert transaction.calls[1][1] == {
        "skill_ids": ["skill_old_1", "skill_old_2"],
        "workspace_id": "ws_default",
    }
    list_versions = projection_repository.list_published_job_version_ids_for_skill
    list_versions.assert_awaited_once_with("skill_target")
    projection_repository.get_published_job_projections.assert_awaited_once_with(
        ("jobv_001", "jobv_002")
    )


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
        created_at=datetime(2026, 7, 22, tzinfo=UTC),
        workspace_id="ws_default",
    )
    postgres_session = FakePostgresSession(outbox_event)
    projection_repository = MagicMock()
    projection_repository.list_published_job_version_ids_for_skill = AsyncMock(
        return_value=("jobv_001",)
    )
    projection_repository.get_published_job_projections = AsyncMock(
        return_value=(projection(),)
    )
    transaction = FakeTransaction()
    neo4j_session = FakeNeo4jSession(transaction, postgres_session)
    worker = GraphSyncWorker(
        lambda: postgres_session,  # type: ignore[arg-type,return-value]
        lambda: neo4j_session,  # type: ignore[arg-type,return-value]
        settings(),
        projection_repository_factory=lambda _session: projection_repository,
        worker_id="graph-worker-1",
    )

    assert asyncio.run(worker.run_once()) is True

    assert outbox_event.status == "processed"
    assert len(transaction.calls) == 1
    list_versions = projection_repository.list_published_job_version_ids_for_skill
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
        created_at=datetime(2026, 7, 22, tzinfo=UTC),
        workspace_id="ws_default",
    )
    worker, _, transaction = make_worker(outbox_event)

    assert asyncio.run(worker.run_once()) is True

    assert outbox_event.status == "processed"
    assert len(transaction.calls) == 1
    assert transaction.calls[0][1] == {
        "job_id": "job_001",
        "job_version_id": "jobv_001",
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
        created_at=datetime(2026, 7, 22, tzinfo=UTC),
        workspace_id="ws_default",
    )
    postgres_session = FakePostgresSession(outbox_event)
    projection_repository = MagicMock()
    projection_repository.list_published_job_version_ids_for_skill = AsyncMock(
        return_value=("jobv_001",)
    )
    projection_repository.get_published_job_projections = AsyncMock(
        return_value=(projection(),)
    )
    transaction = FakeTransaction()
    neo4j_session = FakeNeo4jSession(transaction, postgres_session)
    worker = GraphSyncWorker(
        lambda: postgres_session,  # type: ignore[arg-type,return-value]
        lambda: neo4j_session,  # type: ignore[arg-type,return-value]
        settings(),
        projection_repository_factory=lambda _session: projection_repository,
        worker_id="graph-worker-1",
    )

    assert asyncio.run(worker.run_once()) is True

    assert outbox_event.status == "processed"
    assert len(transaction.calls) == 1
    projection_repository.list_published_job_version_ids_for_skill.assert_awaited_once_with(
        "skill_python"
    )
