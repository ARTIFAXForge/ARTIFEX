from __future__ import annotations

import asyncio
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from datetime import UTC, datetime, timedelta
from decimal import Decimal
import os
from unittest.mock import AsyncMock, MagicMock
from uuid import uuid4

import pytest
from sqlalchemy import func, select, text
from sqlalchemy.ext.asyncio import AsyncConnection, AsyncEngine, AsyncSession

from artifex.core.settings import Settings
from artifex.ingestion.import_worker import ImportWorker
from artifex.models import Base
from artifex.models.base import DEFAULT_ORGANIZATION_ID, DEFAULT_WORKSPACE_ID
from artifex.models.data_source import (
    DataSource,
    DataSourceStatus,
    SourceType,
    TrustLevel,
)
from artifex.models.identity import Organization, User, Workspace
from artifex.models.import_task import (
    ImportItemStatus,
    ImportTask,
    ImportTaskItem,
    TaskStatus,
)
from artifex.models.outbox import OutboxEvent, OutboxEventType, OutboxStatus
from artifex.models.raw_job_posting import RawJobPosting
from artifex.ontology import skill_resolution_runner
from artifex.ontology.skill_resolution_service import AppliedSkillCluster
from artifex.ontology.skill_resolver import MergeCluster
from artifex.ontology.skill_service import MergeSkillsResult
from artifex.storage.postgres import (
    create_postgres_engine,
    create_postgres_session_factory,
)
from artifex.storage.postgres.import_tasks import ImportTaskRepository
from artifex.storage.postgres.outbox import OutboxRepository
from artifex.storage.postgres.skill_resolution import (
    SkillResolutionRepository,
    SkillResolutionRunLock,
    SkillResolutionRunLockLostError,
)
from artifex.storage.postgres.skills import SkillRepository


_RUN_POSTGRES_INTEGRATION = "ARTIFEX_RUN_POSTGRES_INTEGRATION"
_TEST_TABLES = (
    User.__table__,
    Organization.__table__,
    Workspace.__table__,
    DataSource.__table__,
    RawJobPosting.__table__,
    ImportTask.__table__,
    ImportTaskItem.__table__,
    OutboxEvent.__table__,
)
_GRAPH_EVENT_TYPES = (
    OutboxEventType.JOB_PUBLISHED,
    OutboxEventType.JOB_ARCHIVED,
    OutboxEventType.SKILL_PUBLISHED,
    OutboxEventType.SKILL_ARCHIVED,
    OutboxEventType.SKILL_MERGED,
)


def _postgres_test_settings() -> Settings:
    if os.environ.get(_RUN_POSTGRES_INTEGRATION) != "1":
        pytest.skip(
            f"set {_RUN_POSTGRES_INTEGRATION}=1 with an isolated test database"
        )
    settings = Settings()
    if settings.environment.casefold() in {"prod", "production"}:
        pytest.fail("PostgreSQL integration tests refuse a production environment")
    if "test" not in settings.postgres_db.casefold():
        pytest.fail(
            "PostgreSQL integration tests require ARTIFEX_POSTGRES_DB "
            "to contain 'test'"
        )
    return settings


async def _set_search_path(
    bind: AsyncConnection | AsyncSession,
    quoted_schema: str,
) -> None:
    await bind.execute(text(f"SET LOCAL search_path TO {quoted_schema}"))


@asynccontextmanager
async def _isolated_postgres() -> AsyncIterator[
    tuple[Settings, AsyncEngine, str]
]:
    settings = _postgres_test_settings()
    engine = create_postgres_engine(settings)
    schema = f"artifex_test_{uuid4().hex}"
    quoted_schema = engine.dialect.identifier_preparer.quote(schema)
    created = False
    try:
        async with engine.begin() as connection:
            await connection.execute(text(f"CREATE SCHEMA {quoted_schema}"))
            await _set_search_path(connection, quoted_schema)
            await connection.run_sync(
                lambda sync_connection: Base.metadata.create_all(
                    sync_connection,
                    tables=list(_TEST_TABLES),
                )
            )
            await connection.execute(
                Organization.__table__.insert().values(
                    organization_id=DEFAULT_ORGANIZATION_ID,
                    name="ARTIFEX",
                    slug="default",
                )
            )
            await connection.execute(
                Workspace.__table__.insert().values(
                    workspace_id=DEFAULT_WORKSPACE_ID,
                    organization_id=DEFAULT_ORGANIZATION_ID,
                    name="Default Workspace",
                    slug="default",
                )
            )
        created = True
        yield settings, engine, quoted_schema
    finally:
        if created:
            async with engine.begin() as connection:
                await connection.execute(
                    text(f"DROP SCHEMA {quoted_schema} CASCADE")
                )
        await engine.dispose()


def test_postgres_advisory_lock_is_cross_session() -> None:
    async def exercise() -> None:
        async with _isolated_postgres() as (_, engine, quoted_schema):
            session_factory = create_postgres_session_factory(
                engine,
                workspace_id=DEFAULT_WORKSPACE_ID,
            )
            async with session_factory() as first, session_factory() as second:
                await _set_search_path(first, quoted_schema)
                await _set_search_path(second, quoted_schema)

                assert await SkillResolutionRepository(first).try_lock_run() is True
                assert await SkillResolutionRepository(second).try_lock_run() is False

                await first.rollback()
                assert await SkillResolutionRepository(second).try_lock_run() is True
                await second.rollback()

    asyncio.run(exercise())


def test_postgres_session_run_lock_blocks_manual_merge_without_transaction() -> None:
    async def exercise() -> None:
        async with _isolated_postgres() as (_, engine, quoted_schema):
            session_factory = create_postgres_session_factory(
                engine,
                workspace_id=DEFAULT_WORKSPACE_ID,
            )
            run_lock = SkillResolutionRunLock(engine)
            async with run_lock.try_acquire() as lease:
                assert lease is not None
                async with session_factory() as observer:
                    await _set_search_path(observer, quoted_schema)
                    state = await observer.scalar(
                        text(
                            "SELECT state FROM pg_stat_activity "
                            "WHERE pid = :backend_pid"
                        ),
                        {"backend_pid": lease.backend_pid},
                    )
                    assert state == "idle"
                    assert (
                        await SkillRepository(observer).try_lock_resolution_run()
                        is False
                    )
                    await observer.rollback()

            async with session_factory() as after_release:
                await _set_search_path(after_release, quoted_schema)
                assert (
                    await SkillRepository(after_release).try_lock_resolution_run()
                    is True
                )
                await after_release.rollback()

    asyncio.run(exercise())


def test_postgres_lock_loss_before_apply_commit_rolls_back_and_allows_takeover(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    class TransactionSession:
        def __init__(self) -> None:
            self.commit = AsyncMock()
            self.rollback = AsyncMock()

        async def __aenter__(self):
            return self

        async def __aexit__(self, *_args):
            return None

    class SessionFactory:
        def __init__(self, session: TransactionSession) -> None:
            self.session = session

        def __call__(self):
            return self.session

    async def exercise() -> None:
        async with _isolated_postgres() as (_, engine, _quoted_schema):
            revalidated = asyncio.Event()
            continue_to_commit = asyncio.Event()
            session = TransactionSession()
            cluster = MergeCluster(
                target_skill_id="skill_excel",
                target_name="Excel",
                source_skill_ids=("skill_ms_excel",),
                source_names=("MS Excel",),
                confidence=0.99,
                rules=("llm_reviewed_exact",),
                reasons=("same_entity_alias",),
            )

            class BlockingService:
                async def revalidate_and_merge(
                    self,
                    planned_cluster: MergeCluster,
                    *,
                    reviews=(),
                ) -> AppliedSkillCluster:
                    assert planned_cluster is cluster
                    assert reviews == ()
                    revalidated.set()
                    await continue_to_commit.wait()
                    return AppliedSkillCluster(
                        cluster=planned_cluster,
                        merge_result=MergeSkillsResult(
                            target_skill_id=planned_cluster.target_skill_id,
                            merged_skill_ids=list(
                                planned_cluster.source_skill_ids
                            ),
                            status="succeeded",
                            migrated_alias_count=1,
                            migrated_relation_count=0,
                            migrated_evidence_count=0,
                            collapsed_relation_count=0,
                        ),
                    )

            monkeypatch.setattr(
                skill_resolution_runner,
                "_resolution_service",
                lambda _session, _resolver: BlockingService(),
            )
            run_lock = SkillResolutionRunLock(engine)
            async with run_lock.try_acquire() as lease:
                assert lease is not None
                apply_task = asyncio.create_task(
                    skill_resolution_runner.execute_plan(
                        SessionFactory(session),  # type: ignore[arg-type]
                        MagicMock(),
                        (cluster,),
                        apply=True,
                        run_lease=lease,
                    )
                )
                await asyncio.wait_for(revalidated.wait(), timeout=5)

                async with engine.connect() as terminator:
                    terminated = await terminator.scalar(
                        text(
                            "SELECT pg_terminate_backend("
                            ":backend_pid, 5000)"
                        ),
                        {"backend_pid": lease.backend_pid},
                    )
                    await terminator.commit()
                assert terminated is True
                continue_to_commit.set()

                with pytest.raises(
                    SkillResolutionRunLockLostError,
                    match="无法确认|连接已关闭|所有权已丢失",
                ):
                    await asyncio.wait_for(apply_task, timeout=5)

                session.rollback.assert_awaited_once_with()
                session.commit.assert_not_awaited()
                async with run_lock.try_acquire() as replacement:
                    assert replacement is not None
                    await replacement.assert_owned()

    asyncio.run(exercise())


def test_postgres_outbox_consumers_filter_and_skip_locked() -> None:
    async def exercise() -> None:
        async with _isolated_postgres() as (_, engine, quoted_schema):
            session_factory = create_postgres_session_factory(
                engine,
                workspace_id=DEFAULT_WORKSPACE_ID,
            )
            available_at = datetime(2026, 8, 1, tzinfo=UTC)
            async with session_factory() as seed_session:
                await _set_search_path(seed_session, quoted_schema)
                seed_session.add_all(
                    (
                        OutboxEvent(
                            event_id="evt_graph",
                            event_type=OutboxEventType.JOB_PUBLISHED.value,
                            aggregate_type="job",
                            aggregate_id="job_test",
                            payload={
                                "job_id": "job_test",
                                "job_version_id": "jobv_test",
                            },
                            status=OutboxStatus.PENDING.value,
                            retry_count=0,
                            available_at=available_at,
                        ),
                        OutboxEvent(
                            event_id="evt_resolution",
                            event_type=(
                                OutboxEventType.SKILL_RESOLUTION_REQUESTED.value
                            ),
                            aggregate_type="import_task",
                            aggregate_id="task_test",
                            payload={"task_id": "task_test"},
                            status=OutboxStatus.PENDING.value,
                            retry_count=0,
                            available_at=available_at,
                        ),
                    )
                )
                await seed_session.commit()

            async with session_factory() as first, session_factory() as second:
                await _set_search_path(first, quoted_schema)
                await _set_search_path(second, quoted_schema)
                first_repository = OutboxRepository(first)
                second_repository = OutboxRepository(second)

                graph_event = await first_repository.claim_next_event(
                    event_types=_GRAPH_EVENT_TYPES,
                )
                assert graph_event is not None
                assert graph_event.event_id == "evt_graph"

                assert (
                    await second_repository.claim_next_event(
                        event_types=_GRAPH_EVENT_TYPES,
                    )
                    is None
                )
                resolution_event = await second_repository.claim_next_event(
                    event_types=(OutboxEventType.SKILL_RESOLUTION_REQUESTED,),
                )
                assert resolution_event is not None
                assert resolution_event.event_id == "evt_resolution"

                await first.rollback()
                await second.rollback()

    asyncio.run(exercise())


def test_postgres_graph_leases_serialize_each_aggregate_without_row_locks() -> None:
    async def exercise() -> None:
        async with _isolated_postgres() as (_, engine, quoted_schema):
            session_factory = create_postgres_session_factory(
                engine,
                workspace_id=DEFAULT_WORKSPACE_ID,
            )
            available_at = datetime(2026, 8, 1, tzinfo=UTC)
            async with session_factory() as seed_session:
                await _set_search_path(seed_session, quoted_schema)
                seed_session.add_all(
                    (
                        OutboxEvent(
                            event_id="evt_job_001_publish",
                            event_type=OutboxEventType.JOB_PUBLISHED.value,
                            aggregate_type="job",
                            aggregate_id="job_001",
                            payload={
                                "job_id": "job_001",
                                "job_version_id": "jobv_001",
                            },
                            status=OutboxStatus.PENDING.value,
                            retry_count=0,
                            available_at=available_at,
                            created_at=available_at,
                        ),
                        OutboxEvent(
                            event_id="evt_job_001_archive",
                            event_type=OutboxEventType.JOB_ARCHIVED.value,
                            aggregate_type="job",
                            aggregate_id="job_001",
                            payload={
                                "job_id": "job_001",
                                "job_version_id": "jobv_001",
                            },
                            status=OutboxStatus.PENDING.value,
                            retry_count=0,
                            available_at=available_at,
                            created_at=available_at + timedelta(microseconds=1),
                        ),
                        OutboxEvent(
                            event_id="evt_job_002_publish",
                            event_type=OutboxEventType.JOB_PUBLISHED.value,
                            aggregate_type="job",
                            aggregate_id="job_002",
                            payload={
                                "job_id": "job_002",
                                "job_version_id": "jobv_002",
                            },
                            status=OutboxStatus.PENDING.value,
                            retry_count=0,
                            available_at=available_at,
                            created_at=available_at + timedelta(microseconds=2),
                        ),
                    )
                )
                await seed_session.commit()

            first_now = datetime(2026, 8, 1, 1, tzinfo=UTC)
            async with session_factory() as first:
                await _set_search_path(first, quoted_schema)
                first_claim = await OutboxRepository(
                    first
                ).claim_next_event_with_lease(
                    event_types=_GRAPH_EVENT_TYPES,
                    worker_id="graph-worker-1",
                    lease_duration=timedelta(minutes=5),
                    now=first_now,
                    enforce_aggregate_order=True,
                )
                assert first_claim is not None
                assert first_claim.event_id == "evt_job_001_publish"
                await first.commit()

            async with session_factory() as second:
                await _set_search_path(second, quoted_schema)
                second_claim = await OutboxRepository(
                    second
                ).claim_next_event_with_lease(
                    event_types=_GRAPH_EVENT_TYPES,
                    worker_id="graph-worker-2",
                    lease_duration=timedelta(minutes=5),
                    now=first_now,
                    enforce_aggregate_order=True,
                )
                assert second_claim is not None
                assert second_claim.event_id == "evt_job_002_publish"
                await second.commit()

            async with session_factory() as finalize:
                await _set_search_path(finalize, quoted_schema)
                repository = OutboxRepository(finalize)
                first_event = await repository.lock_active_claim(
                    event_id="evt_job_001_publish",
                    worker_id="graph-worker-1",
                    attempt_count=1,
                    now=first_now,
                )
                assert first_event is not None
                repository.mark_processed(first_event, now=first_now)
                await finalize.commit()

            async with session_factory() as third:
                await _set_search_path(third, quoted_schema)
                third_claim = await OutboxRepository(
                    third
                ).claim_next_event_with_lease(
                    event_types=_GRAPH_EVENT_TYPES,
                    worker_id="graph-worker-3",
                    lease_duration=timedelta(minutes=5),
                    now=first_now,
                    enforce_aggregate_order=True,
                )
                assert third_claim is not None
                assert third_claim.event_id == "evt_job_001_archive"
                await third.rollback()

    asyncio.run(exercise())


def test_postgres_terminal_transition_enqueues_resolution_once() -> None:
    async def exercise() -> None:
        async with _isolated_postgres() as (
            settings,
            engine,
            quoted_schema,
        ):
            session_factory = create_postgres_session_factory(
                engine,
                workspace_id=DEFAULT_WORKSPACE_ID,
            )
            task_id = "task_postgres_coordination"
            async with session_factory() as seed_session:
                await _set_search_path(seed_session, quoted_schema)
                seed_session.add_all(
                    (
                        DataSource(
                            source_id="src_postgres_coordination",
                            name="PostgreSQL coordination test",
                            source_type=SourceType.MANUAL.value,
                            trust_level=TrustLevel.HIGH.value,
                            status=DataSourceStatus.ACTIVE.value,
                        ),
                        ImportTask(
                            task_id=task_id,
                            source_id="src_postgres_coordination",
                            status=TaskStatus.RUNNING.value,
                            accepted_count=1,
                            rejected_count=0,
                            processed_count=0,
                            failed_count=0,
                            progress=Decimal("0"),
                        ),
                        ImportTaskItem(
                            task_id=task_id,
                            raw_posting_id=None,
                            external_id="test-item",
                            status=ImportItemStatus.SUCCEEDED.value,
                        ),
                    )
                )
                await seed_session.commit()

            barrier = asyncio.Barrier(2)

            class BarrierImportTaskRepository(ImportTaskRepository):
                async def refresh_task_progress(
                    self,
                    target_task_id: str,
                    *,
                    now: datetime | None = None,
                ) -> bool:
                    await barrier.wait()
                    return await super().refresh_task_progress(
                        target_task_id,
                        now=now,
                    )

            @asynccontextmanager
            async def worker_session() -> AsyncIterator[AsyncSession]:
                async with session_factory() as session:
                    await _set_search_path(session, quoted_schema)
                    yield session

            notifier = MagicMock()
            worker = ImportWorker(
                worker_session,  # type: ignore[arg-type]
                MagicMock(),
                settings,
                import_repository_factory=BarrierImportTaskRepository,
                skill_resolution_notifier=notifier,
            )

            await asyncio.gather(
                worker._refresh_task(task_id),
                worker._refresh_task(task_id),
            )

            async with session_factory() as verification_session:
                await _set_search_path(verification_session, quoted_schema)
                task = await verification_session.get(ImportTask, task_id)
                event_count = await verification_session.scalar(
                    select(func.count())
                    .select_from(OutboxEvent)
                    .where(
                        OutboxEvent.event_type
                        == OutboxEventType.SKILL_RESOLUTION_REQUESTED.value,
                        OutboxEvent.aggregate_id == task_id,
                    )
                )

                assert task is not None
                assert task.status == TaskStatus.SUCCEEDED.value
                assert task.processed_count == 1
                assert event_count == 1
                notifier.assert_called_once_with()
                await verification_session.rollback()

    asyncio.run(exercise())
