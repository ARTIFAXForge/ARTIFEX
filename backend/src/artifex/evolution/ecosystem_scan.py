"""Global scan orchestration with persistent response caching.

Network collection never holds a database transaction open.  Cache reads and
writes use short independent sessions, then the completed evidence graph is
persisted atomically in a final transaction.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, datetime
from time import perf_counter
from uuid import uuid4

from artifex.evolution.ecosystem_engine import build_trend_signals
from artifex.evolution.ecosystem_schema import (
    EcosystemSourceType,
    SourceCollectionResult,
    TrendTopicSignal,
)
from artifex.evolution.ecosystem_sources import (
    DEFAULT_SOURCE_ADAPTERS,
    EcosystemSourceAdapter,
    EcosystemSourceFetcher,
    SourceHttpResponse,
    collect_ecosystem_sources,
)
from artifex.storage.postgres.database import AsyncSessionFactory
from artifex.storage.postgres.ecosystem_trends import EcosystemTrendRepository
from artifex.storage.postgres.ecosystem_trends import source_cache_key


@dataclass(frozen=True, slots=True)
class EcosystemScanReport:
    scan_run_id: str
    status: str
    evidence_count: int
    matched_evidence_count: int
    topic_count: int
    fetch_request_count: int
    web_request_count: int
    cache_hit_count: int
    duration_ms: int
    stage_timings_ms: dict[str, int]
    source_results: tuple[SourceCollectionResult, ...]
    signals: tuple[TrendTopicSignal, ...]


class PersistentCachingEcosystemFetcher:
    """Use PostgreSQL cache entries without sharing AsyncSession concurrently."""

    def __init__(
        self,
        upstream: EcosystemSourceFetcher,
        session_factory: AsyncSessionFactory,
        cached_responses: dict[str, SourceHttpResponse] | None = None,
    ) -> None:
        self._upstream = upstream
        self._session_factory = session_factory
        self._cached_responses = cached_responses or {}
        self._pending: dict[
            str, tuple[EcosystemSourceType, str, SourceHttpResponse, float]
        ] = {}

    async def get(
        self,
        url: str,
        *,
        source_type: EcosystemSourceType,
        cache_ttl_seconds: float,
    ) -> SourceHttpResponse:
        key = source_cache_key(source_type, url)
        cached = self._cached_responses.get(key)
        if cached is not None:
            return cached

        response = await self._upstream.get(
            url,
            source_type=source_type,  # type: ignore[arg-type]
            cache_ttl_seconds=cache_ttl_seconds,
        )
        self._pending[key] = (source_type, url, response, cache_ttl_seconds)
        return response

    async def flush(self) -> None:
        if not self._pending:
            return
        async with self._session_factory() as session:
            repository = EcosystemTrendRepository(session)
            await repository.put_cached_responses(self._pending.values())
            await session.commit()
        self._pending.clear()


async def run_ecosystem_scan(
    *,
    fetcher: EcosystemSourceFetcher,
    session_factory: AsyncSessionFactory,
    adapters: tuple[EcosystemSourceAdapter, ...] = DEFAULT_SOURCE_ADAPTERS,
    max_items_per_request: int = 30,
    source_concurrency: int = 4,
    now: datetime | None = None,
    scan_run_id: str | None = None,
) -> EcosystemScanReport:
    observed_at = now or datetime.now(UTC)
    if observed_at.tzinfo is None:
        raise ValueError("ecosystem scan time must be timezone-aware")
    started_at = datetime.now(UTC)
    started = perf_counter()
    cache_load_started = perf_counter()
    async with session_factory() as session:
        repository = EcosystemTrendRepository(session)
        previous_signals = await repository.load_latest_signals()
        cached_responses = await repository.load_active_cached_responses(
            now=datetime.now(UTC)
        )
    cache_load_ms = round((perf_counter() - cache_load_started) * 1000)

    cached_fetcher = PersistentCachingEcosystemFetcher(
        fetcher,
        session_factory,
        cached_responses,
    )
    collection_started = perf_counter()
    results = await collect_ecosystem_sources(
        cached_fetcher,
        now=observed_at,
        adapters=adapters,
        max_items_per_request=max_items_per_request,
        source_concurrency=source_concurrency,
    )
    collection_ms = round((perf_counter() - collection_started) * 1000)
    cache_write_started = perf_counter()
    await cached_fetcher.flush()
    cache_write_ms = round((perf_counter() - cache_write_started) * 1000)
    evidence = tuple(item for result in results for item in result.evidence)
    trend_started = perf_counter()
    signals = build_trend_signals(
        evidence,
        now=observed_at,
        previous_signals=previous_signals,
        unavailable_source_types=(
            item.source_type for item in results if item.status != "succeeded"
        ),
    )
    trend_processing_ms = round((perf_counter() - trend_started) * 1000)
    finished_at = datetime.now(UTC)
    resolved_scan_run_id = scan_run_id or f"ecoscan_{uuid4().hex[:24]}"
    stage_timings_ms = {
        "cache_load": cache_load_ms,
        "collection": collection_ms,
        "cache_write": cache_write_ms,
        "trend_processing": trend_processing_ms,
    }
    persistence_started = perf_counter()
    async with session_factory() as session:
        run = await EcosystemTrendRepository(session).save_scan(
            scan_run_id=resolved_scan_run_id,
            started_at=started_at,
            finished_at=finished_at,
            results=results,
            evidence=evidence,
            signals=signals,
            duration_ms=0,
            stage_timings_ms=stage_timings_ms,
        )
        persistence_ms = round((perf_counter() - persistence_started) * 1000)
        stage_timings_ms["persistence"] = persistence_ms
        duration_ms = round((perf_counter() - started) * 1000)
        run.duration_ms = duration_ms
        run.stage_timings_ms = dict(stage_timings_ms)
        await session.commit()

    fetch_request_count = sum(item.request_count for item in results)
    cache_hit_count = sum(item.cache_hit_count for item in results)

    return EcosystemScanReport(
        scan_run_id=resolved_scan_run_id,
        status=run.status,
        evidence_count=len(evidence),
        matched_evidence_count=len(
            {value for signal in signals for value in signal.evidence_ids}
        ),
        topic_count=len(signals),
        fetch_request_count=fetch_request_count,
        web_request_count=max(0, fetch_request_count - cache_hit_count),
        cache_hit_count=cache_hit_count,
        duration_ms=duration_ms,
        stage_timings_ms=stage_timings_ms,
        source_results=results,
        signals=signals,
    )


__all__ = [
    "EcosystemScanReport",
    "PersistentCachingEcosystemFetcher",
    "run_ecosystem_scan",
]
