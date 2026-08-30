from __future__ import annotations

import asyncio
from datetime import UTC, datetime
from types import SimpleNamespace
from typing import Any
from unittest.mock import AsyncMock, MagicMock

import pytest
from sqlalchemy import String, create_engine, update
from sqlalchemy.dialects import postgresql
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import DeclarativeBase, Mapped, Session, mapped_column

from artifex.dashboard.cache import (
    DASHBOARD_CACHE_SESSION_KEY,
    DashboardCache,
    DashboardCacheBlock,
)
from artifex.dashboard.schema import QualityFindingSeverity
from artifex.dashboard.service import DashboardService
from artifex.models.base import WorkspaceScoped
from artifex.panorama.schema import ScanRow
from artifex.panorama.service import PanoramaService
from artifex.storage.postgres.panorama import PanoramaRepository
from artifex.storage.postgres.workspace_scope import (
    WORKSPACE_SESSION_KEY,
    WorkspaceScopeViolation,
)


NOW = datetime(2026, 8, 26, 4, tzinfo=UTC)


class _CacheTestBase(DeclarativeBase):
    pass


class _TrackedSkill(WorkspaceScoped, _CacheTestBase):
    __tablename__ = "skills"

    skill_id: Mapped[str] = mapped_column(String, primary_key=True)
    workspace_id: Mapped[str] = mapped_column(String, primary_key=True)
    name: Mapped[str] = mapped_column(String)


class _TrackedSource(WorkspaceScoped, _CacheTestBase):
    __tablename__ = "data_sources"

    source_id: Mapped[str] = mapped_column(String, primary_key=True)
    workspace_id: Mapped[str] = mapped_column(String, primary_key=True)
    status: Mapped[str] = mapped_column(String)


class _TrackedOutbox(WorkspaceScoped, _CacheTestBase):
    __tablename__ = "outbox_events"

    event_id: Mapped[str] = mapped_column(String, primary_key=True)
    workspace_id: Mapped[str] = mapped_column(String, primary_key=True)
    event_type: Mapped[str] = mapped_column(String)
    status: Mapped[str] = mapped_column(String)


def _session(engine: Any, cache: DashboardCache, workspace_id: str) -> Session:
    return Session(
        engine,
        info={
            DASHBOARD_CACHE_SESSION_KEY: cache,
            WORKSPACE_SESSION_KEY: workspace_id,
        },
    )


def test_cache_coalesces_concurrent_loads() -> None:
    cache = DashboardCache()
    calls = 0

    async def exercise() -> list[str]:
        started = asyncio.Event()
        release = asyncio.Event()
        joined = asyncio.Event()
        waiting = 0

        async def loader() -> str:
            nonlocal calls
            calls += 1
            started.set()
            await release.wait()
            return "shared"

        async def request() -> str:
            nonlocal waiting
            waiting += 1
            if waiting == 4:
                joined.set()
            return await cache.get_or_load(
                workspace_id="ws_a",
                block=DashboardCacheBlock.PANORAMA_SCAN,
                parameters=("ai",),
                loader=loader,
            )

        tasks = [asyncio.create_task(request()) for _ in range(4)]
        await joined.wait()
        await started.wait()
        assert calls == 1
        release.set()
        return await asyncio.gather(*tasks)

    assert asyncio.run(exercise()) == ["shared"] * 4


def test_cancelled_cache_owner_stops_load_and_allows_retry() -> None:
    cache = DashboardCache()
    calls = 0

    async def exercise() -> None:
        started = asyncio.Event()
        cancelled = asyncio.Event()

        async def cancelled_loader() -> str:
            nonlocal calls
            calls += 1
            started.set()
            try:
                await asyncio.Event().wait()
            finally:
                cancelled.set()
            return "unreachable"

        owner = asyncio.create_task(
            cache.get_or_load(
                workspace_id="ws_a",
                block=DashboardCacheBlock.QUALITY,
                loader=cancelled_loader,
            )
        )
        await started.wait()
        owner.cancel()
        with pytest.raises(asyncio.CancelledError):
            await owner
        await cancelled.wait()

        assert await cache.get_or_load(
            workspace_id="ws_a",
            block=DashboardCacheBlock.QUALITY,
            loader=lambda: asyncio.sleep(0, result="recovered"),
        ) == "recovered"

    asyncio.run(exercise())
    assert calls == 1


def test_cache_partitions_workspace_and_panel() -> None:
    cache = DashboardCache()
    calls: dict[str, int] = {}

    async def read(workspace_id: str, block: DashboardCacheBlock) -> str:
        label = f"{workspace_id}:{block.value}"

        async def loader() -> str:
            calls[label] = calls.get(label, 0) + 1
            return f"{label}:{calls[label]}"

        return await cache.get_or_load(
            workspace_id=workspace_id,
            block=block,
            loader=loader,
        )

    async def exercise() -> None:
        assert await read("ws_a", DashboardCacheBlock.QUALITY) == (
            "ws_a:dashboard.quality:1"
        )
        assert await read("ws_b", DashboardCacheBlock.QUALITY) == (
            "ws_b:dashboard.quality:1"
        )
        assert await read("ws_a", DashboardCacheBlock.EVALUATION) == (
            "ws_a:dashboard.evaluation:1"
        )
        assert cache.invalidate(
            workspace_id="ws_a",
            blocks=(DashboardCacheBlock.QUALITY,),
        ) == 1
        assert await read("ws_a", DashboardCacheBlock.QUALITY) == (
            "ws_a:dashboard.quality:2"
        )
        assert await read("ws_b", DashboardCacheBlock.QUALITY) == (
            "ws_b:dashboard.quality:1"
        )
        assert await read("ws_a", DashboardCacheBlock.EVALUATION) == (
            "ws_a:dashboard.evaluation:1"
        )

    asyncio.run(exercise())


def test_cache_expires_and_evicts_least_recently_used_entry() -> None:
    now = [100.0]
    cache = DashboardCache(ttl_seconds=10, max_entries=2, clock=lambda: now[0])
    calls: dict[str, int] = {}

    async def read(key: str) -> str:
        async def loader() -> str:
            calls[key] = calls.get(key, 0) + 1
            return f"{key}:{calls[key]}"

        return await cache.get_or_load(
            workspace_id="ws_a",
            block=DashboardCacheBlock.QUALITY,
            parameters=(key,),
            loader=loader,
        )

    async def exercise() -> None:
        assert await read("a") == "a:1"
        assert await read("b") == "b:1"
        assert await read("a") == "a:1"
        assert await read("c") == "c:1"
        assert await read("b") == "b:2"
        now[0] += 11
        assert await read("b") == "b:3"

    asyncio.run(exercise())


def test_invalidation_never_repopulates_cache_with_stale_inflight_result() -> None:
    cache = DashboardCache()

    async def exercise() -> None:
        started = asyncio.Event()
        release = asyncio.Event()

        async def stale() -> str:
            started.set()
            await release.wait()
            return "stale"

        async def fresh() -> str:
            return "fresh"

        old_request = asyncio.create_task(
            cache.get_or_load(
                workspace_id="ws_a",
                block=DashboardCacheBlock.QUALITY,
                loader=stale,
            )
        )
        await started.wait()
        cache.invalidate(
            workspace_id="ws_a",
            blocks=(DashboardCacheBlock.QUALITY,),
        )
        assert await cache.get_or_load(
            workspace_id="ws_a",
            block=DashboardCacheBlock.QUALITY,
            loader=fresh,
        ) == "fresh"
        release.set()
        assert await old_request == "stale"
        assert await cache.get_or_load(
            workspace_id="ws_a",
            block=DashboardCacheBlock.QUALITY,
            loader=stale,
        ) == "fresh"

    asyncio.run(exercise())


def test_failed_cache_load_can_be_retried() -> None:
    cache = DashboardCache()
    calls = 0

    async def loader() -> str:
        nonlocal calls
        calls += 1
        if calls == 1:
            raise RuntimeError("temporary failure")
        return "recovered"

    async def exercise() -> None:
        with pytest.raises(RuntimeError, match="temporary failure"):
            await cache.get_or_load(
                workspace_id="ws_a",
                block=DashboardCacheBlock.QUALITY,
                loader=loader,
            )
        assert await cache.get_or_load(
            workspace_id="ws_a",
            block=DashboardCacheBlock.QUALITY,
            loader=loader,
        ) == "recovered"

    asyncio.run(exercise())
    assert calls == 2


def test_successful_orm_commit_invalidates_only_dependent_workspace_blocks() -> None:
    cache = DashboardCache()
    engine = create_engine("sqlite+pysqlite:///:memory:")
    _CacheTestBase.metadata.create_all(engine)
    calls: dict[tuple[str, DashboardCacheBlock], int] = {}

    async def read(workspace_id: str, block: DashboardCacheBlock) -> int:
        identity = (workspace_id, block)

        async def loader() -> int:
            calls[identity] = calls.get(identity, 0) + 1
            return calls[identity]

        return await cache.get_or_load(
            workspace_id=workspace_id,
            block=block,
            loader=loader,
        )

    try:
        with _session(engine, cache, "ws_a") as session:
            session.add(_TrackedSkill(skill_id="skill_a", name="Python"))
            session.commit()

        async def warm() -> None:
            assert await read("ws_a", DashboardCacheBlock.PANORAMA_SCAN) == 1
            assert await read("ws_a", DashboardCacheBlock.QUALITY) == 1
            assert await read("ws_a", DashboardCacheBlock.EVALUATION) == 1
            assert await read("ws_b", DashboardCacheBlock.PANORAMA_SCAN) == 1

        asyncio.run(warm())

        with _session(engine, cache, "ws_a") as session:
            skill = session.get(
                _TrackedSkill,
                {"skill_id": "skill_a", "workspace_id": "ws_a"},
            )
            assert skill is not None
            skill.name = "Python 3"
            session.flush()
            assert asyncio.run(read("ws_a", DashboardCacheBlock.PANORAMA_SCAN)) == 1
            session.commit()

        async def verify() -> None:
            assert await read("ws_a", DashboardCacheBlock.PANORAMA_SCAN) == 2
            assert await read("ws_a", DashboardCacheBlock.QUALITY) == 2
            assert await read("ws_a", DashboardCacheBlock.EVALUATION) == 1
            assert await read("ws_b", DashboardCacheBlock.PANORAMA_SCAN) == 1

        asyncio.run(verify())
    finally:
        engine.dispose()


def test_rollback_preserves_cache_and_bulk_update_invalidates_after_commit() -> None:
    cache = DashboardCache()
    engine = create_engine("sqlite+pysqlite:///:memory:")
    _CacheTestBase.metadata.create_all(engine)
    calls = 0

    async def read() -> int:
        async def loader() -> int:
            nonlocal calls
            calls += 1
            return calls

        return await cache.get_or_load(
            workspace_id="ws_a",
            block=DashboardCacheBlock.PANORAMA_SCAN,
            loader=loader,
        )

    try:
        with _session(engine, cache, "ws_a") as session:
            session.add(_TrackedSkill(skill_id="skill_a", name="Python"))
            session.commit()

        assert asyncio.run(read()) == 1
        with _session(engine, cache, "ws_a") as session:
            session.execute(
                update(_TrackedSkill)
                .where(_TrackedSkill.skill_id == "skill_a")
                .values(name="rolled back")
            )
            session.rollback()
        assert asyncio.run(read()) == 1

        with _session(engine, cache, "ws_a") as session:
            session.execute(
                update(_TrackedSkill)
                .where(_TrackedSkill.skill_id == "skill_a")
                .values(name="committed")
            )
            assert asyncio.run(read()) == 1
            session.commit()
        assert asyncio.run(read()) == 2
    finally:
        engine.dispose()


def test_completed_graph_sync_event_invalidates_only_dashboard_graph() -> None:
    cache = DashboardCache()
    engine = create_engine("sqlite+pysqlite:///:memory:")
    _CacheTestBase.metadata.create_all(engine)
    calls: dict[DashboardCacheBlock, int] = {}

    async def read(block: DashboardCacheBlock) -> int:
        async def loader() -> int:
            calls[block] = calls.get(block, 0) + 1
            return calls[block]

        return await cache.get_or_load(
            workspace_id="ws_a",
            block=block,
            loader=loader,
        )

    try:
        with _session(engine, cache, "ws_a") as session:
            session.add(
                _TrackedOutbox(
                    event_id="event_a",
                    event_type="job.published",
                    status="pending",
                )
            )
            session.commit()

        assert asyncio.run(read(DashboardCacheBlock.GRAPH)) == 1
        assert asyncio.run(read(DashboardCacheBlock.PANORAMA_SCAN)) == 1

        with _session(engine, cache, "ws_a") as session:
            event = session.get(
                _TrackedOutbox,
                {"event_id": "event_a", "workspace_id": "ws_a"},
            )
            assert event is not None
            event.status = "processed"
            session.commit()

        assert asyncio.run(read(DashboardCacheBlock.GRAPH)) == 2
        assert asyncio.run(read(DashboardCacheBlock.PANORAMA_SCAN)) == 1
    finally:
        engine.dispose()


class _CountingPanoramaRepository:
    def __init__(self) -> None:
        self.scan_calls = 0
        self.field_name_calls = 0

    async def scan(self, **_kwargs: object) -> list[ScanRow]:
        self.scan_calls += 1
        return [
            ScanRow(
                job_id="job_a",
                job_name="后端工程师",
                level="senior",
                field="software",
                skill_id="skill_python",
                skill_name="Python",
                category="software_development",
                weight=0.9,
                is_required=True,
            )
        ]

    async def field_names(self) -> dict[str, str]:
        self.field_name_calls += 1
        return {"software": "软件开发"}


def test_panorama_scan_selects_only_required_projection_columns() -> None:
    result = MagicMock()
    result.all.return_value = [
        SimpleNamespace(
            job_id="job_a",
            job_name="后端工程师",
            job_level="senior",
            job_field="software",
            skill_id="skill_python",
            skill_name="Python",
            skill_category="software_development",
            skill_weight="0.9",
            requirement_type="required",
        )
    ]
    session = MagicMock()
    session.execute = AsyncMock(return_value=result)
    repository = PanoramaRepository(session)

    rows = asyncio.run(repository.scan(max_rows=20))

    assert rows == [
        ScanRow(
            job_id="job_a",
            job_name="后端工程师",
            level="senior",
            field="software",
            skill_id="skill_python",
            skill_name="Python",
            category="software_development",
            weight=0.9,
            is_required=True,
        )
    ]
    query = session.execute.await_args.args[0]
    sql = str(
        query.compile(
            dialect=postgresql.dialect(),
            compile_kwargs={"literal_binds": True},
        )
    )
    assert "jobs.note" not in sql
    assert "skills.description" not in sql
    assert "LIMIT 20" in sql


def test_panorama_views_share_one_concurrent_population_scan() -> None:
    cache = DashboardCache()
    repository = _CountingPanoramaRepository()
    service = PanoramaService(repository, cache=cache, workspace_id="ws_a")

    async def exercise() -> None:
        overview_one, overview_eight, jobs, skills = await asyncio.gather(
            service.overview(top_n=1),
            service.overview(top_n=8),
            service.jobs(page=1, page_size=8),
            service.skills(min_demand=1, page=1, page_size=8),
        )
        assert overview_one.total_jobs == 1
        assert overview_eight.total_jobs == 1
        assert jobs.total == 1
        assert skills.total == 1
        assert repository.scan_calls == 1
        assert repository.field_name_calls == 1

        await service.overview(top_n=8)
        await service.jobs(page=1, page_size=8)
        assert repository.scan_calls == 1
        assert repository.field_name_calls == 1

    asyncio.run(exercise())


def test_projected_panorama_scan_still_requires_workspace_scope() -> None:
    async def exercise() -> None:
        async with AsyncSession() as session:
            repository = PanoramaRepository(session)
            with pytest.raises(WorkspaceScopeViolation, match="Workspace scope"):
                await repository.scan()

    asyncio.run(exercise())


class _CountingAttentionRepository:
    def __init__(self) -> None:
        self.calls: dict[str, int] = {}

    def _record(self, name: str) -> None:
        self.calls[name] = self.calls.get(name, 0) + 1

    async def snapshot_as_of(self) -> datetime:
        self._record("snapshot")
        return NOW

    async def source_attention_rows(self, **_kwargs: object) -> list:
        self._record("sources")
        return []

    async def latest_failed_run_rows(self, **_kwargs: object) -> list:
        self._record("runs")
        return []

    async def pending_import_rows(self, **_kwargs: object) -> list:
        self._record("imports")
        return []

    async def candidate_failure_rows(self, **_kwargs: object) -> list:
        self._record("candidates")
        return []

    async def latest_extraction_failure_rows(self, **_kwargs: object) -> list:
        self._record("extractions")
        return []

    async def attention_quality_rows(self, **_kwargs: object) -> list:
        self._record("quality")
        return []


def test_source_update_reuses_expensive_attention_quality_chunk() -> None:
    cache = DashboardCache()
    engine = create_engine("sqlite+pysqlite:///:memory:")
    _CacheTestBase.metadata.create_all(engine)
    repository = _CountingAttentionRepository()
    service = DashboardService(repository, cache=cache, workspace_id="ws_a")

    try:
        with _session(engine, cache, "ws_a") as session:
            session.add(_TrackedSource(source_id="source_a", status="active"))
            session.commit()

        asyncio.run(service.attention_items(min_severity=QualityFindingSeverity.MINOR))
        assert repository.calls == {
            "snapshot": 1,
            "sources": 1,
            "runs": 1,
            "imports": 1,
            "candidates": 1,
            "extractions": 1,
            "quality": 1,
        }

        with _session(engine, cache, "ws_a") as session:
            source = session.get(
                _TrackedSource,
                {"source_id": "source_a", "workspace_id": "ws_a"},
            )
            assert source is not None
            source.status = "degraded"
            session.commit()

        asyncio.run(service.attention_items(min_severity=QualityFindingSeverity.MINOR))
        assert repository.calls == {
            "snapshot": 2,
            "sources": 2,
            "runs": 1,
            "imports": 1,
            "candidates": 1,
            "extractions": 1,
            "quality": 1,
        }
    finally:
        engine.dispose()
