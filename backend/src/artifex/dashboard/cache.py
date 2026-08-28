"""Workspace-isolated Dashboard cache and transaction-safe invalidation."""

from __future__ import annotations

import asyncio
import os
from collections import OrderedDict
from collections.abc import Awaitable, Callable, Hashable, Iterable
from dataclasses import dataclass
from enum import StrEnum
from time import monotonic
from typing import Any, TypeVar, cast

from sqlalchemy import event
from sqlalchemy.orm import ORMExecuteState, Session

from artifex.storage.postgres.workspace_scope import WORKSPACE_SESSION_KEY


DEFAULT_DASHBOARD_CACHE_TTL_SECONDS = 300.0
DEFAULT_DASHBOARD_CACHE_MAX_ENTRIES = 512
DASHBOARD_CACHE_TTL_ENV = "ARTIFEX_DASHBOARD_CACHE_TTL_SECONDS"
DASHBOARD_CACHE_MAX_ENTRIES_ENV = "ARTIFEX_DASHBOARD_CACHE_MAX_ENTRIES"


def _positive_from_env(name: str, default: float) -> float:
    """读取一个正数环境变量，坏值回落到默认并且不抛。

    缓存尺寸是运维旋钮，不是正确性开关：把服务因为一个手滑的环境变量拒绝启动，
    比按默认值跑一段时间糟得多。
    """

    raw = os.environ.get(name)
    if raw is None or not raw.strip():
        return default
    try:
        value = float(raw)
    except ValueError:
        return default
    return value if value > 0 else default


def dashboard_cache_ttl_seconds() -> float:
    return _positive_from_env(
        DASHBOARD_CACHE_TTL_ENV,
        DEFAULT_DASHBOARD_CACHE_TTL_SECONDS,
    )


def dashboard_cache_max_entries() -> int:
    """条目上限。

    默认 512 条要覆盖所有工作区、所有块类型；一次 role-growth 请求占三条，
    一次 dynamics 占五条，再叠上「N 来源 × 多窗口 × 多分页」，很容易把 LRU
    抖成纯开销。真实部署应当按工作区数量调大这个值，所以它必须可配。
    """

    return int(
        _positive_from_env(
            DASHBOARD_CACHE_MAX_ENTRIES_ENV,
            float(DEFAULT_DASHBOARD_CACHE_MAX_ENTRIES),
        )
    )
DASHBOARD_CACHE_SESSION_KEY = "artifex_dashboard_cache"
_PENDING_INVALIDATIONS_KEY = "artifex_dashboard_pending_invalidations"

ValueT = TypeVar("ValueT")


class DashboardCacheBlock(StrEnum):
    PANORAMA_SCAN = "panorama.scan"
    PANORAMA_FIELD_NAMES = "panorama.field_names"
    PANORAMA_OVERVIEW = "panorama.overview"
    PANORAMA_JOBS = "panorama.jobs"
    PANORAMA_SKILLS = "panorama.skills"
    GRAPH = "graph.dashboard"
    DYNAMICS = "dashboard.dynamics"
    DYNAMICS_SOURCE_SNAPSHOT = "dashboard.dynamics.source_snapshot"
    DYNAMICS_RUNS = "dashboard.dynamics.runs"
    DYNAMICS_RECORDS = "dashboard.dynamics.records"
    DYNAMICS_BACKLOG = "dashboard.dynamics.backlog"
    QUALITY = "dashboard.quality"
    QUALITY_POPULATION = "dashboard.quality.population"
    ATTENTION = "dashboard.attention"
    ATTENTION_SOURCES = "dashboard.attention.sources"
    ATTENTION_RUNS = "dashboard.attention.runs"
    ATTENTION_IMPORTS = "dashboard.attention.imports"
    ATTENTION_CANDIDATES = "dashboard.attention.candidates"
    ATTENTION_EXTRACTIONS = "dashboard.attention.extractions"
    ATTENTION_QUALITY = "dashboard.attention.quality"
    EVALUATION = "dashboard.evaluation"
    EVALUATION_ROWS = "dashboard.evaluation.rows"
    ROLE_GROWTH = "dashboard.role_growth"
    ROLE_GROWTH_POPULATION = "dashboard.role_growth.population"
    ROLE_GROWTH_BY_SOURCE = "dashboard.role_growth.by_source"
    ROLE_GROWTH_SOURCE_TOTALS = "dashboard.role_growth.source_totals"
    ROLE_GROWTH_SOURCE_CELLS = "dashboard.role_growth.source_cells"
    POSTING_TREND = "dashboard.posting_trend"
    POSTING_TREND_ROWS = "dashboard.posting_trend.rows"
    PUBLISHED_AT_COVERAGE = "dashboard.published_at_coverage"
    CLEANING = "dashboard.cleaning"
    CLEANING_AGGREGATE = "dashboard.cleaning.aggregate"
    CLEANING_CROSS_SOURCE = "dashboard.cleaning.cross_source"


@dataclass(frozen=True, slots=True)
class _CacheKey:
    workspace_id: str
    block: DashboardCacheBlock
    parameters: tuple[Hashable, ...]


@dataclass(frozen=True, slots=True)
class _CacheEntry:
    value: object
    expires_at: float


class DashboardCache:
    """Bounded process-local cache shared by HTTP requests and embedded workers."""

    def __init__(
        self,
        *,
        ttl_seconds: float = DEFAULT_DASHBOARD_CACHE_TTL_SECONDS,
        max_entries: int = DEFAULT_DASHBOARD_CACHE_MAX_ENTRIES,
        clock: Callable[[], float] = monotonic,
    ) -> None:
        if ttl_seconds <= 0:
            raise ValueError("Dashboard cache TTL must be positive")
        if max_entries < 1:
            raise ValueError("Dashboard cache must hold at least one entry")
        self._ttl_seconds = ttl_seconds
        self._max_entries = max_entries
        self._clock = clock
        self._entries: OrderedDict[_CacheKey, _CacheEntry] = OrderedDict()
        self._inflight: dict[_CacheKey, asyncio.Task[Any]] = {}
        self._generations: dict[tuple[str, DashboardCacheBlock], int] = {}

    @property
    def ttl_seconds(self) -> float:
        """条目存活时长；响应里回报它，读者才能判断手上的数据能陈到多旧。"""
        return self._ttl_seconds

    async def get_or_load(
        self,
        *,
        workspace_id: str,
        block: DashboardCacheBlock,
        parameters: tuple[Hashable, ...] = (),
        loader: Callable[[], Awaitable[ValueT]],
    ) -> ValueT:
        if not workspace_id:
            raise ValueError("Dashboard cache requires an explicit Workspace")

        key = _CacheKey(workspace_id, block, parameters)
        entry = self._entries.get(key)
        if entry is not None:
            if entry.expires_at > self._clock():
                self._entries.move_to_end(key)
                return cast(ValueT, entry.value)
            self._entries.pop(key, None)

        task = self._inflight.get(key)
        owns_load = task is None
        if owns_load:
            generation = self._generations.get((workspace_id, block), 0)
            task = asyncio.create_task(
                self._populate(key=key, generation=generation, loader=loader),
                name=f"artifex-dashboard-cache:{workspace_id}:{block.value}",
            )
            self._inflight[key] = task

        if owns_load:
            # The owner supplies the request-scoped database session. Its
            # cancellation must stop the load before that Session is closed.
            return cast(ValueT, await task)

        # A disconnected follower must not cancel the owner's database read.
        return cast(ValueT, await asyncio.shield(task))

    def invalidate(
        self,
        *,
        workspace_id: str | None,
        blocks: Iterable[DashboardCacheBlock],
    ) -> int:
        selected = frozenset(blocks)
        if not selected:
            return 0

        if workspace_id is None:
            targets = {
                (key.workspace_id, key.block)
                for key in (*self._entries, *self._inflight)
                if key.block in selected
            }
            targets.update(
                key for key in self._generations if key[1] in selected
            )
        else:
            targets = {(workspace_id, block) for block in selected}

        for target in targets:
            self._generations[target] = self._generations.get(target, 0) + 1

        evicted = 0
        for key in tuple(self._entries):
            if (key.workspace_id, key.block) in targets:
                self._entries.pop(key, None)
                evicted += 1

        # Let old readers finish, but never attach new readers to stale work.
        for key in tuple(self._inflight):
            if (key.workspace_id, key.block) in targets:
                self._inflight.pop(key, None)

        return evicted

    async def _populate(
        self,
        *,
        key: _CacheKey,
        generation: int,
        loader: Callable[[], Awaitable[Any]],
    ) -> Any:
        current_task = asyncio.current_task()
        try:
            value = await loader()
            if self._generations.get((key.workspace_id, key.block), 0) == generation:
                self._entries[key] = _CacheEntry(
                    value=value,
                    expires_at=self._clock() + self._ttl_seconds,
                )
                self._entries.move_to_end(key)
                while len(self._entries) > self._max_entries:
                    self._entries.popitem(last=False)
            return value
        finally:
            if self._inflight.get(key) is current_task:
                self._inflight.pop(key, None)


_PANORAMA_POPULATION = frozenset(
    {
        DashboardCacheBlock.PANORAMA_SCAN,
        DashboardCacheBlock.PANORAMA_OVERVIEW,
        DashboardCacheBlock.PANORAMA_JOBS,
        DashboardCacheBlock.PANORAMA_SKILLS,
    }
)
_QUALITY = frozenset(
    {DashboardCacheBlock.QUALITY, DashboardCacheBlock.QUALITY_POPULATION}
)
_ATTENTION_QUALITY = frozenset(
    {DashboardCacheBlock.ATTENTION, DashboardCacheBlock.ATTENTION_QUALITY}
)
_ROLE_GROWTH = frozenset(
    {
        DashboardCacheBlock.ROLE_GROWTH,
        DashboardCacheBlock.ROLE_GROWTH_POPULATION,
        DashboardCacheBlock.ROLE_GROWTH_BY_SOURCE,
        DashboardCacheBlock.ROLE_GROWTH_SOURCE_TOTALS,
        DashboardCacheBlock.ROLE_GROWTH_SOURCE_CELLS,
    }
)

# 发帖趋势和覆盖率只读 raw_job_postings / job_version_sources / jobs，
# 单独成组：它们不该被 cleaned_job_postings 的写入连带失效。
_POSTING_TREND = frozenset(
    {
        DashboardCacheBlock.POSTING_TREND,
        DashboardCacheBlock.POSTING_TREND_ROWS,
        DashboardCacheBlock.PUBLISHED_AT_COVERAGE,
    }
)
_CLEANING = frozenset(
    {
        DashboardCacheBlock.CLEANING,
        DashboardCacheBlock.CLEANING_AGGREGATE,
        DashboardCacheBlock.CLEANING_CROSS_SOURCE,
    }
)
_CATALOG = (
    _PANORAMA_POPULATION
    | _QUALITY
    | _ATTENTION_QUALITY
    | {DashboardCacheBlock.GRAPH}
)

_BLOCKS_BY_TABLE: dict[str, frozenset[DashboardCacheBlock]] = {
    "jobs": frozenset(
        _CATALOG
        | _ROLE_GROWTH
        | {
            DashboardCacheBlock.ATTENTION_EXTRACTIONS,
            DashboardCacheBlock.CLEANING,
            DashboardCacheBlock.CLEANING_CROSS_SOURCE,
        }
    ),
    "job_versions": frozenset(
        _CATALOG
        | _ROLE_GROWTH
        | {
            DashboardCacheBlock.ATTENTION_EXTRACTIONS,
            DashboardCacheBlock.CLEANING,
            DashboardCacheBlock.CLEANING_CROSS_SOURCE,
        }
    ),
    "job_version_skills": frozenset(_CATALOG),
    "skills": frozenset(_CATALOG),
    "occupation_fields": frozenset(
        {
            DashboardCacheBlock.PANORAMA_FIELD_NAMES,
            DashboardCacheBlock.PANORAMA_OVERVIEW,
            DashboardCacheBlock.PANORAMA_JOBS,
            DashboardCacheBlock.GRAPH,
        }
    ),
    "job_quality_evaluations": frozenset(_QUALITY | _ATTENTION_QUALITY),
    "data_sources": frozenset(
        _QUALITY
        | {
            DashboardCacheBlock.DYNAMICS,
            DashboardCacheBlock.DYNAMICS_SOURCE_SNAPSHOT,
            DashboardCacheBlock.ATTENTION,
            DashboardCacheBlock.ATTENTION_SOURCES,
            DashboardCacheBlock.CLEANING,
        }
    ),
    "data_source_endpoints": frozenset(
        {DashboardCacheBlock.DYNAMICS, DashboardCacheBlock.DYNAMICS_SOURCE_SNAPSHOT}
    ),
    "crawl_profiles": frozenset(
        {DashboardCacheBlock.DYNAMICS, DashboardCacheBlock.DYNAMICS_SOURCE_SNAPSHOT}
    ),
    "crawl_runs": frozenset(
        {
            DashboardCacheBlock.DYNAMICS,
            DashboardCacheBlock.DYNAMICS_RUNS,
            DashboardCacheBlock.ATTENTION,
            DashboardCacheBlock.ATTENTION_RUNS,
        }
    ),
    "job_candidates": frozenset(
        {
            DashboardCacheBlock.DYNAMICS,
            DashboardCacheBlock.DYNAMICS_RECORDS,
            DashboardCacheBlock.DYNAMICS_BACKLOG,
            DashboardCacheBlock.ATTENTION,
            DashboardCacheBlock.ATTENTION_CANDIDATES,
        }
    ),
    "job_source_bindings": frozenset(
        {DashboardCacheBlock.DYNAMICS, DashboardCacheBlock.DYNAMICS_RECORDS}
    ),
    "import_tasks": frozenset(
        {DashboardCacheBlock.ATTENTION, DashboardCacheBlock.ATTENTION_IMPORTS}
    ),
    "import_task_items": frozenset(
        {DashboardCacheBlock.ATTENTION, DashboardCacheBlock.ATTENTION_IMPORTS}
    ),
    "extraction_runs": frozenset(
        _CLEANING
        | {DashboardCacheBlock.ATTENTION, DashboardCacheBlock.ATTENTION_EXTRACTIONS}
    ),
    "raw_job_postings": frozenset(
        _ROLE_GROWTH
        | _POSTING_TREND
        | _CLEANING
        | _QUALITY
        | _ATTENTION_QUALITY
        | {DashboardCacheBlock.ATTENTION_EXTRACTIONS}
    ),
    "job_status_observations": frozenset(_QUALITY),
    "cleaned_job_postings": frozenset(_ROLE_GROWTH | _CLEANING),
    "job_version_sources": frozenset(
        _ROLE_GROWTH
        | _POSTING_TREND
        | _ATTENTION_QUALITY
        | {DashboardCacheBlock.CLEANING, DashboardCacheBlock.CLEANING_CROSS_SOURCE}
    ),
    "evaluation_runs": frozenset(
        {
            DashboardCacheBlock.EVALUATION,
            DashboardCacheBlock.EVALUATION_ROWS,
            DashboardCacheBlock.CLEANING,
        }
    ),
    "graph_projection_states": frozenset({DashboardCacheBlock.GRAPH}),
}

_GRAPH_SYNC_EVENT_TYPES = frozenset(
    {
        "extraction.revision.changed",
        "job.published",
        "job.archived",
        "skill.published",
        "skill.archived",
        "skill.merged",
    }
)


def _remember_changes(
    session: Session,
    *,
    workspace_id: str | None,
    blocks: frozenset[DashboardCacheBlock],
) -> None:
    if not blocks:
        return
    pending = session.info.setdefault(_PENDING_INVALIDATIONS_KEY, {})
    if not isinstance(pending, dict):
        raise RuntimeError("Dashboard cache invalidation state is invalid")
    pending.setdefault(workspace_id, set()).update(blocks)


@event.listens_for(Session, "after_flush")
def _collect_flushed_dashboard_changes(
    session: Session,
    _flush_context: object,
) -> None:
    if not isinstance(session.info.get(DASHBOARD_CACHE_SESSION_KEY), DashboardCache):
        return

    for instance in (*session.new, *session.dirty, *session.deleted):
        table_name = getattr(instance, "__tablename__", None)
        if table_name == "outbox_events":
            if (
                getattr(instance, "status", None) == "processed"
                and getattr(instance, "event_type", None) in _GRAPH_SYNC_EVENT_TYPES
            ):
                blocks = frozenset({DashboardCacheBlock.GRAPH})
            else:
                continue
        else:
            blocks = _BLOCKS_BY_TABLE.get(table_name, frozenset())

        workspace_id = getattr(instance, "workspace_id", None)
        if not isinstance(workspace_id, str) or not workspace_id:
            workspace_id = session.info.get(WORKSPACE_SESSION_KEY)
        _remember_changes(
            session,
            workspace_id=(workspace_id if isinstance(workspace_id, str) else None),
            blocks=blocks,
        )


@event.listens_for(Session, "do_orm_execute")
def _collect_bulk_dashboard_changes(execute_state: ORMExecuteState) -> None:
    session = execute_state.session
    if not isinstance(session.info.get(DASHBOARD_CACHE_SESSION_KEY), DashboardCache):
        return
    if not (
        execute_state.is_update
        or execute_state.is_delete
        or getattr(execute_state, "is_insert", False)
    ):
        return

    table = getattr(execute_state.statement, "table", None)
    blocks = _BLOCKS_BY_TABLE.get(getattr(table, "name", None), frozenset())
    workspace_id = session.info.get(WORKSPACE_SESSION_KEY)
    _remember_changes(
        session,
        workspace_id=(workspace_id if isinstance(workspace_id, str) else None),
        blocks=blocks,
    )


@event.listens_for(Session, "after_commit")
def _invalidate_committed_dashboard_changes(session: Session) -> None:
    pending = session.info.pop(_PENDING_INVALIDATIONS_KEY, None)
    cache = session.info.get(DASHBOARD_CACHE_SESSION_KEY)
    if not isinstance(cache, DashboardCache) or not isinstance(pending, dict):
        return
    for workspace_id, blocks in pending.items():
        cache.invalidate(workspace_id=workspace_id, blocks=blocks)


@event.listens_for(Session, "after_rollback")
def _discard_rolled_back_dashboard_changes(session: Session) -> None:
    session.info.pop(_PENDING_INVALIDATIONS_KEY, None)


__all__ = [
    "DASHBOARD_CACHE_SESSION_KEY",
    "DEFAULT_DASHBOARD_CACHE_MAX_ENTRIES",
    "DEFAULT_DASHBOARD_CACHE_TTL_SECONDS",
    "DashboardCache",
    "DashboardCacheBlock",
]
