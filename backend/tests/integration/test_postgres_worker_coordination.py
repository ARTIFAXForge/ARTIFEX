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
from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncConnection, AsyncEngine, AsyncSession

from artifex.core.settings import Settings
from artifex.graph.projection import JobGraphProjection
from artifex.graph.projection_worker import GraphProjectionWorker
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
from artifex.models.graph_projection import (
    GraphProjectionState,
    GraphProjectionStatus,
)
from artifex.models.raw_job_posting import RawJobPosting
from artifex.models.source_discovery import (
    CrawlProfile,
    CrawlRun,
    DataSourceEndpoint,
    JobCandidate,
)
from artifex.ontology import skill_resolution_runner
from artifex.ontology.skill_resolution_service import AppliedSkillCluster
from artifex.ontology.skill_resolver import MergeCluster
from artifex.ontology.skill_service import MergeSkillsResult
from artifex.storage.postgres import (
    create_postgres_engine,
    create_postgres_session_factory,
)
from artifex.storage.postgres.import_tasks import ImportTaskRepository
from artifex.storage.postgres.extractions import (
    ExtractionRepository,
    GraphProjectionStateClaim,
)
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
    GraphProjectionState.__table__,
    DataSource.__table__,
    DataSourceEndpoint.__table__,
    CrawlProfile.__table__,
    CrawlRun.__table__,
    JobCandidate.__table__,
    RawJobPosting.__table__,
    ImportTask.__table__,
    ImportTaskItem.__table__,
)


def _postgres_test_settings() -> Settings:
    if os.environ.get(_RUN_POSTGRES_INTEGRATION) != "1":
        pytest.skip(f"set {_RUN_POSTGRES_INTEGRATION}=1 with an isolated test database")
    settings = Settings()
    if settings.environment.casefold() in {"prod", "production"}:
        pytest.fail("Integration tests refuse a production environment")
    database = (
        settings.mysql_db
        if settings.db_dialect == "mysql"
        else settings.postgres_db
    )
    if "test" not in database.casefold():
        pytest.fail("Integration tests require the isolated database name to contain 'test'")
    return settings


async def _set_search_path(
    bind: AsyncConnection | AsyncSession,
    quoted_schema: str | None,
) -> None:
    if not quoted_schema:
        return
    dialect = getattr(getattr(bind, "dialect", None), "name", None)
    if dialect is None:
        sync_session = getattr(bind, "sync_session", None)
        dialect = getattr(getattr(sync_session, "bind", None), "dialect", None)
        dialect = getattr(dialect, "name", None)
    if dialect == "mysql":
        return
    await bind.execute(text(f"SET LOCAL search_path TO {quoted_schema}"))


async def _reset_mysql_tables(engine: AsyncEngine) -> None:
    async with engine.begin() as connection:
        await connection.execute(text("SET FOREIGN_KEY_CHECKS=0"))
        for table in _TEST_TABLES:
            await connection.execute(text(f"TRUNCATE TABLE `{table.name}`"))
        await connection.execute(text("SET FOREIGN_KEY_CHECKS=1"))


@asynccontextmanager
async def _isolated_postgres() -> AsyncIterator[tuple[Settings, AsyncEngine, str]]:
    settings = _postgres_test_settings()
    engine = create_postgres_engine(settings)
    if engine.dialect.name == "mysql":
        await _reset_mysql_tables(engine)
        try:
            async with engine.begin() as connection:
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
            yield settings, engine, ""
        finally:
            await _reset_mysql_tables(engine)
            await engine.dispose()
        return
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
                await connection.execute(text(f"DROP SCHEMA {quoted_schema} CASCADE"))
        await engine.dispose()


def test_postgres_advisory_lock_is_cross_session() -> None:
    async def exercise() -> None:
        async with _isolated_postgres() as (_, engine, quoted_schema):
            session_factory = create_postgres_session_factory(
                engine,
                workspace_id=DEFAULT_WORKSPACE_ID,
            )
            if engine.dialect.name == "mysql":
                async with engine.connect() as holder:
                    assert (
                        await holder.scalar(
                            text("SELECT GET_LOCK('skill-resolution-run', 0)")
                        )
                        == 1
                    )
                    await holder.commit()
                    try:
                        async with (
                            session_factory() as first,
                            session_factory() as second,
                        ):
                            await _set_search_path(first, quoted_schema)
                            await _set_search_path(second, quoted_schema)
                            assert (
                                await SkillResolutionRepository(first).try_lock_run()
                                is False
                            )
                            assert (
                                await SkillResolutionRepository(second).try_lock_run()
                                is False
                            )
                            await first.rollback()
                            await second.rollback()
                    finally:
                        assert (
                            await holder.scalar(
                                text("SELECT RELEASE_LOCK('skill-resolution-run')")
                            )
                            == 1
                        )
                        await holder.commit()
                async with session_factory() as after_release:
                    await _set_search_path(after_release, quoted_schema)
                    assert (
                        await SkillResolutionRepository(after_release).try_lock_run()
                        is True
                    )
                    await after_release.rollback()
                return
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
                    if engine.dialect.name == "mysql":
                        holder = await observer.scalar(
                            text("SELECT IS_USED_LOCK('skill-resolution-run')")
                        )
                        assert int(holder) == lease.backend_pid
                    else:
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
                            merged_skill_ids=list(planned_cluster.source_skill_ids),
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

                if engine.dialect.name == "mysql":
                    async with engine.connect() as terminator:
                        await terminator.execute(
                            text(f"KILL CONNECTION {int(lease.backend_pid)}")
                        )
                        await terminator.commit()
                    terminated = True
                else:
                    async with engine.connect() as terminator:
                        terminated = await terminator.scalar(
                            text("SELECT pg_terminate_backend(:backend_pid, 5000)"),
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
            now = datetime(2026, 8, 16, tzinfo=UTC)
            async with session_factory() as seed_session:
                await _set_search_path(seed_session, quoted_schema)
                seed_session.add_all(
                    (
                        GraphProjectionState(
                            state_id="gproj_claim_a",
                            resource_type="job",
                            resource_id="job_claim_a",
                            desired_revision_no=1,
                            desired_revision_id="rev_a_1",
                            synced_revision_no=0,
                            status=GraphProjectionStatus.PENDING.value,
                            updated_at=now,
                            created_at=now,
                        ),
                        GraphProjectionState(
                            state_id="gproj_claim_b",
                            resource_type="job",
                            resource_id="job_claim_b",
                            desired_revision_no=1,
                            desired_revision_id="rev_b_1",
                            synced_revision_no=0,
                            status=GraphProjectionStatus.PENDING.value,
                            updated_at=now,
                            created_at=now,
                        ),
                    )
                )
                await seed_session.commit()

            async with session_factory() as first:
                await _set_search_path(first, quoted_schema)
                first_claims = await ExtractionRepository(
                    first
                ).claim_graph_projection_states(
                    limit=1,
                    worker_id="projection-worker-1",
                    lease_duration=timedelta(minutes=5),
                    now=now,
                )
                assert [claim.resource_id for claim in first_claims] == ["job_claim_a"]
                await first.commit()

            async with session_factory() as second:
                await _set_search_path(second, quoted_schema)
                second_claims = await ExtractionRepository(
                    second
                ).claim_graph_projection_states(
                    limit=1,
                    worker_id="projection-worker-2",
                    lease_duration=timedelta(minutes=5),
                    now=now,
                )
                assert [claim.resource_id for claim in second_claims] == ["job_claim_b"]
                await second.rollback()

    asyncio.run(exercise())


def test_postgres_graph_leases_serialize_each_aggregate_without_row_locks() -> None:
    async def exercise() -> None:
        async with _isolated_postgres() as (_, engine, quoted_schema):
            session_factory = create_postgres_session_factory(
                engine,
                workspace_id=DEFAULT_WORKSPACE_ID,
            )
            now = datetime(2026, 8, 1, 1, tzinfo=UTC)
            async with session_factory() as seed_session:
                await _set_search_path(seed_session, quoted_schema)
                seed_session.add(
                    GraphProjectionState(
                        state_id="gproj_lease_one",
                        resource_type="job",
                        resource_id="job_lease_one",
                        desired_revision_no=1,
                        desired_revision_id="rev_lease_1",
                        synced_revision_no=0,
                        status=GraphProjectionStatus.PENDING.value,
                        updated_at=now,
                        created_at=now,
                    )
                )
                await seed_session.commit()

            async with session_factory() as first:
                await _set_search_path(first, quoted_schema)
                first_claims = await ExtractionRepository(
                    first
                ).claim_graph_projection_states(
                    limit=1,
                    worker_id="projection-worker-1",
                    lease_duration=timedelta(minutes=5),
                    now=now,
                )
                assert [claim.resource_id for claim in first_claims] == [
                    "job_lease_one"
                ]
                assert first_claims[0].reclaimed is False
                await first.commit()

            async with session_factory() as second:
                await _set_search_path(second, quoted_schema)
                second_claims = await ExtractionRepository(
                    second
                ).claim_graph_projection_states(
                    limit=1,
                    worker_id="projection-worker-2",
                    lease_duration=timedelta(minutes=5),
                    now=now + timedelta(minutes=1),
                )
                assert second_claims == ()
                await second.rollback()

            async with session_factory() as third:
                await _set_search_path(third, quoted_schema)
                third_claims = await ExtractionRepository(
                    third
                ).claim_graph_projection_states(
                    limit=1,
                    worker_id="projection-worker-3",
                    lease_duration=timedelta(minutes=5),
                    now=now + timedelta(minutes=6),
                )
                assert [claim.resource_id for claim in third_claims] == [
                    "job_lease_one"
                ]
                assert third_claims[0].reclaimed is True
                await third.rollback()

    asyncio.run(exercise())


def test_postgres_graph_projection_failure_stops_until_requeued() -> None:
    async def exercise() -> None:
        async with _isolated_postgres() as (_, engine, quoted_schema):
            session_factory = create_postgres_session_factory(
                engine,
                workspace_id=DEFAULT_WORKSPACE_ID,
            )
            initial_now = datetime(2026, 8, 16, tzinfo=UTC)
            state_id = "gproj_retry_terminal"
            async with session_factory() as seed_session:
                await _set_search_path(seed_session, quoted_schema)
                seed_session.add(
                    GraphProjectionState(
                        state_id=state_id,
                        resource_type="job",
                        resource_id="job_projection_retry",
                        desired_revision_no=1,
                        desired_revision_id="rev_1",
                        synced_revision_no=0,
                        status=GraphProjectionStatus.PENDING.value,
                        updated_at=initial_now,
                        created_at=initial_now,
                    )
                )
                await seed_session.commit()

            async with session_factory() as claim_session:
                await _set_search_path(claim_session, quoted_schema)
                claims = await ExtractionRepository(
                    claim_session
                ).claim_graph_projection_states(
                    limit=1,
                    worker_id="projection-worker-1",
                    lease_duration=timedelta(minutes=5),
                    now=initial_now,
                )
                assert len(claims) == 1
                claim = claims[0]
                assert claim.retry_count == 0
                await claim_session.commit()

            failure_now = initial_now + timedelta(minutes=1)
            async with session_factory() as failure_session:
                await _set_search_path(failure_session, quoted_schema)
                marked = await ExtractionRepository(
                    failure_session
                ).mark_graph_projection_failure(
                    claim,
                    error=RuntimeError("Neo4j unavailable"),
                    max_retries=1,
                    next_retry_at=failure_now + timedelta(seconds=2),
                    now=failure_now,
                )
                assert marked is True
                await failure_session.commit()

            async with session_factory() as blocked_session:
                await _set_search_path(blocked_session, quoted_schema)
                state = await blocked_session.get(GraphProjectionState, state_id)
                assert state is not None
                assert state.status == GraphProjectionStatus.FAILED.value
                assert state.retry_count == 1
                assert state.next_retry_at is None
                assert state.locked_by is None
                assert state.locked_until is None
                assert state.last_error == "RuntimeError: Neo4j unavailable"
                assert not await ExtractionRepository(
                    blocked_session
                ).claim_graph_projection_states(
                    limit=1,
                    worker_id="projection-worker-2",
                    lease_duration=timedelta(minutes=5),
                    now=failure_now + timedelta(days=1),
                )
                await blocked_session.rollback()

            async with session_factory() as requeue_session:
                await _set_search_path(requeue_session, quoted_schema)
                requeued = await ExtractionRepository(
                    requeue_session
                ).requeue_failed_graph_projection_states(
                    job_ids=("job_projection_retry",),
                    now=failure_now + timedelta(minutes=2),
                )
                assert requeued == 1
                await requeue_session.commit()

            async with session_factory() as resumed_session:
                await _set_search_path(resumed_session, quoted_schema)
                claims = await ExtractionRepository(
                    resumed_session
                ).claim_graph_projection_states(
                    limit=1,
                    worker_id="projection-worker-3",
                    lease_duration=timedelta(minutes=5),
                    now=failure_now + timedelta(minutes=2),
                )
                assert len(claims) == 1
                assert claims[0].retry_count == 0
                await resumed_session.rollback()

    asyncio.run(exercise())


def test_postgres_graph_projection_newer_revision_resets_terminal_failure() -> None:
    async def exercise() -> None:
        async with _isolated_postgres() as (_, engine, quoted_schema):
            session_factory = create_postgres_session_factory(
                engine,
                workspace_id=DEFAULT_WORKSPACE_ID,
            )
            now = datetime(2026, 8, 16, tzinfo=UTC)
            state_id = "gproj_newer_revision"
            async with session_factory() as seed_session:
                await _set_search_path(seed_session, quoted_schema)
                seed_session.add(
                    GraphProjectionState(
                        state_id=state_id,
                        resource_type="job",
                        resource_id="job_projection_newer_revision",
                        desired_revision_no=1,
                        desired_revision_id="rev_1",
                        synced_revision_no=0,
                        status=GraphProjectionStatus.FAILED.value,
                        retry_count=3,
                        next_retry_at=None,
                        last_error="RuntimeError: old projection failure",
                        updated_at=now,
                        created_at=now,
                    )
                )
                await seed_session.commit()

            async with session_factory() as update_session:
                await _set_search_path(update_session, quoted_schema)
                state = await ExtractionRepository(
                    update_session
                ).upsert_graph_projection_state(
                    job_id="job_projection_newer_revision",
                    revision_no=2,
                    revision_id="rev_2",
                )
                assert state.status == GraphProjectionStatus.PENDING.value
                assert state.retry_count == 0
                assert state.next_retry_at is None
                assert state.last_error is None
                await update_session.commit()

            async with session_factory() as claim_session:
                await _set_search_path(claim_session, quoted_schema)
                state = await claim_session.get(GraphProjectionState, state_id)
                assert state is not None
                assert state.desired_revision_no == 2
                assert state.desired_revision_id == "rev_2"
                claims = await ExtractionRepository(
                    claim_session
                ).claim_graph_projection_states(
                    limit=1,
                    worker_id="projection-worker-1",
                    lease_duration=timedelta(minutes=5),
                    now=now + timedelta(minutes=1),
                )
                assert len(claims) == 1
                assert claims[0].desired_revision_no == 2
                assert claims[0].retry_count == 0
                await claim_session.rollback()

    asyncio.run(exercise())


def test_postgres_graph_projection_stale_completion_preserves_newer_desired() -> None:
    async def exercise() -> None:
        async with _isolated_postgres() as (_, engine, quoted_schema):
            session_factory = create_postgres_session_factory(
                engine,
                workspace_id=DEFAULT_WORKSPACE_ID,
            )
            initial_now = datetime(2026, 8, 16, tzinfo=UTC)
            state_id = "gproj_stale_completion"
            resource_id = "job_projection_stale_completion"
            async with session_factory() as seed_session:
                await _set_search_path(seed_session, quoted_schema)
                seed_session.add(
                    GraphProjectionState(
                        state_id=state_id,
                        resource_type="job",
                        resource_id=resource_id,
                        desired_revision_no=1,
                        desired_revision_id="rev_1",
                        synced_revision_no=0,
                        status=GraphProjectionStatus.PENDING.value,
                        updated_at=initial_now,
                        created_at=initial_now,
                    )
                )
                await seed_session.commit()

            async with session_factory() as claim_session:
                await _set_search_path(claim_session, quoted_schema)
                claims = await ExtractionRepository(
                    claim_session
                ).claim_graph_projection_states(
                    limit=1,
                    worker_id="projection-worker-1",
                    lease_duration=timedelta(minutes=5),
                    now=initial_now,
                )
                assert len(claims) == 1
                claim = claims[0]
                await claim_session.commit()

            async with session_factory() as update_session:
                await _set_search_path(update_session, quoted_schema)
                await ExtractionRepository(
                    update_session
                ).upsert_graph_projection_state(
                    job_id=resource_id,
                    revision_no=2,
                    revision_id="rev_2",
                )
                await update_session.commit()

            async with session_factory() as finalize_session:
                await _set_search_path(finalize_session, quoted_schema)
                marked = await ExtractionRepository(
                    finalize_session
                ).mark_graph_projection_synced(
                    claim,
                    synced_revision_no=1,
                    now=initial_now + timedelta(minutes=1),
                )
                assert marked is True
                await finalize_session.commit()

            async with session_factory() as verification_session:
                await _set_search_path(verification_session, quoted_schema)
                state = await verification_session.get(GraphProjectionState, state_id)
                assert state is not None
                assert state.desired_revision_no == 2
                assert state.synced_revision_no == 1
                assert state.status == GraphProjectionStatus.PENDING.value
                assert state.retry_count == 0
                assert state.locked_by is None
                assert state.locked_until is None
                claims = await ExtractionRepository(
                    verification_session
                ).claim_graph_projection_states(
                    limit=1,
                    worker_id="projection-worker-2",
                    lease_duration=timedelta(minutes=5),
                    now=initial_now + timedelta(minutes=1),
                )
                assert len(claims) == 1
                assert claims[0].desired_revision_no == 2
                await verification_session.rollback()

    asyncio.run(exercise())


def test_postgres_graph_projection_batches_preserve_claim_fences() -> None:
    async def exercise() -> None:
        async with _isolated_postgres() as (_, engine, quoted_schema):
            session_factory = create_postgres_session_factory(
                engine,
                workspace_id=DEFAULT_WORKSPACE_ID,
            )
            now = datetime(2026, 8, 16, tzinfo=UTC)

            def state(
                suffix: str,
                *,
                locked_by: str = "projection-worker-1",
                desired_revision_no: int = 1,
                retry_count: int = 0,
            ) -> GraphProjectionState:
                return GraphProjectionState(
                    state_id=f"gproj_batch_{suffix}",
                    resource_type="job",
                    resource_id=f"job_projection_batch_{suffix}",
                    desired_revision_no=desired_revision_no,
                    desired_revision_id=f"rev_{desired_revision_no}",
                    synced_revision_no=0,
                    status=GraphProjectionStatus.PENDING.value,
                    retry_count=retry_count,
                    locked_by=locked_by,
                    locked_until=now + timedelta(minutes=5),
                    attempt_count=1,
                    updated_at=now,
                    created_at=now,
                )

            def claim_for(suffix: str) -> GraphProjectionStateClaim:
                return GraphProjectionStateClaim(
                    state_id=f"gproj_batch_{suffix}",
                    workspace_id=DEFAULT_WORKSPACE_ID,
                    resource_type="job",
                    resource_id=f"job_projection_batch_{suffix}",
                    desired_revision_no=1,
                    desired_revision_id="rev_1",
                    worker_id="projection-worker-1",
                    attempt_count=1,
                    retry_count=0,
                    reclaimed=False,
                )

            async with session_factory() as seed_session:
                await _set_search_path(seed_session, quoted_schema)
                seed_session.add_all(
                    (
                        state("synced"),
                        state("newer", desired_revision_no=2),
                        state("failed", retry_count=1),
                        state("release"),
                        state("stale", locked_by="projection-worker-2"),
                    )
                )
                await seed_session.commit()

            finalized_at = now + timedelta(minutes=1)
            async with session_factory() as update_session:
                await _set_search_path(update_session, quoted_schema)
                repository = ExtractionRepository(update_session)
                synced = await repository.mark_graph_projections_synced(
                    (
                        (claim_for("synced"), 1),
                        (claim_for("newer"), 1),
                        (claim_for("stale"), 1),
                    ),
                    now=finalized_at,
                )
                failed = await repository.mark_graph_projection_failures(
                    (
                        (
                            claim_for("failed"),
                            RuntimeError("Neo4j unavailable"),
                            finalized_at + timedelta(seconds=2),
                        ),
                        (
                            claim_for("stale"),
                            RuntimeError("stale owner"),
                            finalized_at + timedelta(seconds=2),
                        ),
                    ),
                    max_retries=2,
                    now=finalized_at,
                )
                released = await repository.release_graph_projection_claims(
                    (claim_for("release"), claim_for("stale"))
                )
                assert (synced, failed, released) == (2, 1, 1)
                await update_session.commit()

            async with session_factory() as verification_session:
                await _set_search_path(verification_session, quoted_schema)
                states = {
                    row.state_id: row
                    for row in (
                        await verification_session.scalars(
                            select(GraphProjectionState).where(
                                GraphProjectionState.state_id.like("gproj_batch_%")
                            )
                        )
                    ).all()
                }
                synced_state = states["gproj_batch_synced"]
                assert synced_state.status == GraphProjectionStatus.SYNCED.value
                assert synced_state.synced_revision_no == 1
                assert synced_state.locked_by is None

                newer_state = states["gproj_batch_newer"]
                assert newer_state.status == GraphProjectionStatus.PENDING.value
                assert newer_state.synced_revision_no == 1
                assert newer_state.locked_by is None

                failed_state = states["gproj_batch_failed"]
                assert failed_state.status == GraphProjectionStatus.FAILED.value
                assert failed_state.retry_count == 2
                assert failed_state.next_retry_at is None
                assert failed_state.last_error == "RuntimeError: Neo4j unavailable"
                assert failed_state.locked_by is None

                release_state = states["gproj_batch_release"]
                assert release_state.status == GraphProjectionStatus.PENDING.value
                assert release_state.locked_by is None

                stale_state = states["gproj_batch_stale"]
                assert stale_state.status == GraphProjectionStatus.PENDING.value
                assert stale_state.synced_revision_no == 0
                assert stale_state.retry_count == 0
                assert stale_state.last_error is None
                assert stale_state.locked_by == "projection-worker-2"
                await verification_session.rollback()

    asyncio.run(exercise())


def test_postgres_graph_projection_sweep_stops_legacy_exhausted_states() -> None:
    async def exercise() -> None:
        async with _isolated_postgres() as (_, engine, quoted_schema):
            session_factory = create_postgres_session_factory(
                engine,
                workspace_id=DEFAULT_WORKSPACE_ID,
            )
            now = datetime(2026, 8, 16, tzinfo=UTC)
            state_id = "gproj_legacy_exhausted"
            async with session_factory() as seed_session:
                await _set_search_path(seed_session, quoted_schema)
                seed_session.add(
                    GraphProjectionState(
                        state_id=state_id,
                        resource_type="job",
                        resource_id="job_projection_legacy_exhausted",
                        desired_revision_no=3,
                        desired_revision_id="rev_3",
                        synced_revision_no=2,
                        status=GraphProjectionStatus.PENDING.value,
                        retry_count=10,
                        next_retry_at=now - timedelta(seconds=1),
                        last_error="CypherSyntaxError: old failure",
                        updated_at=now,
                        created_at=now,
                    )
                )
                await seed_session.commit()

            async with session_factory() as sweep_session:
                await _set_search_path(sweep_session, quoted_schema)
                transitioned = await ExtractionRepository(
                    sweep_session
                ).fail_exhausted_graph_projection_states(
                    max_retries=10,
                    now=now,
                )
                assert transitioned == 1
                await sweep_session.commit()

            async with session_factory() as verification_session:
                await _set_search_path(verification_session, quoted_schema)
                state = await verification_session.get(GraphProjectionState, state_id)
                assert state is not None
                assert state.status == GraphProjectionStatus.FAILED.value
                assert state.next_retry_at is None
                assert state.last_error == "CypherSyntaxError: old failure"
                assert not await ExtractionRepository(
                    verification_session
                ).claim_graph_projection_states(
                    limit=1,
                    worker_id="projection-worker-1",
                    lease_duration=timedelta(minutes=5),
                    now=now + timedelta(days=1),
                )
                await verification_session.rollback()

    asyncio.run(exercise())


def test_postgres_graph_projection_worker_marks_terminal_failure() -> None:
    async def exercise() -> None:
        async with _isolated_postgres() as (
            base_settings,
            engine,
            quoted_schema,
        ):
            session_factory = create_postgres_session_factory(
                engine,
                workspace_id=DEFAULT_WORKSPACE_ID,
            )
            now = datetime(2026, 8, 16, tzinfo=UTC)
            state_id = "gproj_worker_terminal"
            resource_id = "job_projection_worker_terminal"
            async with session_factory() as seed_session:
                await _set_search_path(seed_session, quoted_schema)
                seed_session.add(
                    GraphProjectionState(
                        state_id=state_id,
                        resource_type="job",
                        resource_id=resource_id,
                        desired_revision_no=1,
                        desired_revision_id="rev_1",
                        synced_revision_no=0,
                        status=GraphProjectionStatus.PENDING.value,
                        updated_at=now,
                        created_at=now,
                    )
                )
                await seed_session.commit()

            @asynccontextmanager
            async def worker_session() -> AsyncIterator[AsyncSession]:
                async with session_factory() as session:
                    await _set_search_path(session, quoted_schema)
                    yield session

            class FailingNeo4jSession:
                async def __aenter__(self) -> FailingNeo4jSession:
                    return self

                async def __aexit__(self, *_args: object) -> None:
                    return None

                async def execute_write(self, callback: object) -> None:
                    await callback(object())  # type: ignore[operator]

            class FailingGraphRepository:
                async def replace_job_projections_batch(
                    self,
                    _projections: tuple[JobGraphProjection, ...],
                ) -> None:
                    raise ConnectionError("Neo4j unavailable")

            projection_repository = MagicMock()
            projection_repository.get_current_job_projection = AsyncMock(
                return_value=JobGraphProjection(
                    job_id=resource_id,
                    job_version_id="jobv_projection_worker_terminal",
                    version=1,
                    normalized_name="projection-worker-test",
                    job_name="Projection Worker Test",
                    definition="Test graph projection retry boundary.",
                    field="other",
                    level="junior",
                    status="published",
                    confidence=1.0,
                    published_at=now,
                    skills=(),
                    projection_revision=1,
                )
            )
            worker = GraphProjectionWorker(
                worker_session,  # type: ignore[arg-type]
                FailingNeo4jSession,  # type: ignore[arg-type]
                base_settings.model_copy(
                    update={
                        "graph_sync_max_retries": 1,
                        "graph_projection_batch_size": 1,
                    }
                ),
                projection_repository_factory=lambda _session: projection_repository,
                graph_repository_factory=lambda _transaction: FailingGraphRepository(),
                worker_id="projection-worker-terminal",
            )

            assert await worker.run_once() is True
            assert await worker.run_once() is False

            async with session_factory() as verification_session:
                await _set_search_path(verification_session, quoted_schema)
                state = await verification_session.get(GraphProjectionState, state_id)
                assert state is not None
                assert state.status == GraphProjectionStatus.FAILED.value
                assert state.retry_count == 1
                assert state.next_retry_at is None
                assert state.locked_by is None
                assert state.locked_until is None
                assert state.last_error == "ConnectionError: Neo4j unavailable"
                assert worker.metrics == {
                    "claimed": 1,
                    "batches": 0,
                    "succeeded": 0,
                    "failed": 1,
                    "lease_reclaimed": 0,
                }
                await verification_session.rollback()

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
                quality_evaluator=MagicMock(),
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

                assert task is not None
                assert task.status == TaskStatus.SUCCEEDED.value
                assert task.processed_count == 1
                assert task.resolution_status == "pending"
                assert task.resolution_page == 1
                assert task.resolution_retries == 0
                notifier.assert_called_once_with()
                await verification_session.rollback()

    asyncio.run(exercise())
