"""Periodic global ecosystem scan worker with database-backed deduplication."""

from __future__ import annotations

import asyncio
from datetime import UTC, datetime
from hashlib import sha256
from time import perf_counter

from loguru import logger

from artifex.core.async_wait import wait_for_event
from artifex.core.settings import Settings
from artifex.evolution.ecosystem_scan import run_ecosystem_scan
from artifex.evolution.ecosystem_sources import (
    DEFAULT_HOMEBREW_API_BASE_URL,
    DEFAULT_HOMEBREW_FALLBACK_API_BASE_URLS,
    WebSearchEcosystemFetcher,
    resolve_source_adapters,
)
from artifex.evolution.ecosystem_topic_modeler import EcosystemTopicModeler
from artifex.llm.embeddings import EmbeddingProvider
from artifex.storage.postgres import AsyncSessionFactory
from artifex.storage.postgres.ecosystem_trends import (
    SOURCE_POLICY_VERSION,
    TAXONOMY_VERSION,
    EcosystemTrendRepository,
)
from artifex.websearch import WebSearchService
from artifex.storage.qdrant.catalog import CatalogSemanticIndex


class EcosystemTrendScanWorker:
    """Run one installation-wide scan per deterministic schedule bucket."""

    def __init__(
        self,
        session_factory: AsyncSessionFactory,
        web_search: WebSearchService,
        settings: Settings,
        *,
        embedding_provider: EmbeddingProvider | None = None,
        topic_modeler: EcosystemTopicModeler | None = None,
        semantic_index: CatalogSemanticIndex | None = None,
    ) -> None:
        self._session_factory = session_factory
        self._web_search = web_search
        self._embedding_provider = (
            embedding_provider
            if getattr(settings, "embedding_enabled", False)
            else None
        )
        self._topic_modeler = (
            topic_modeler
            if getattr(settings, "ecosystem_trend_topic_modeling_enabled", True)
            else None
        )
        self._semantic_index = semantic_index if self._embedding_provider else None
        self._interval_hours = float(settings.ecosystem_trend_scan_interval_hours)
        self._interval_seconds = self._interval_hours * 3600.0
        self._homebrew_api_base_url = str(
            getattr(
                settings,
                "ecosystem_trend_homebrew_api_base_url",
                DEFAULT_HOMEBREW_API_BASE_URL,
            )
        )
        fallback_urls = getattr(
            settings,
            "ecosystem_trend_homebrew_fallback_api_base_urls",
            ",".join(DEFAULT_HOMEBREW_FALLBACK_API_BASE_URLS),
        )
        self._homebrew_fallback_api_base_urls = tuple(
            item for item in str(fallback_urls).split(",") if item
        )
        self._adapters = resolve_source_adapters(
            settings.ecosystem_trend_scan_sources,
            homebrew_api_base_url=self._homebrew_api_base_url,
            homebrew_fallback_api_base_urls=self._homebrew_fallback_api_base_urls,
        )
        self._source_types = tuple(item.source_type for item in self._adapters)
        self._max_items = int(settings.ecosystem_trend_scan_max_items_per_request)
        self._source_concurrency = int(settings.ecosystem_trend_scan_source_concurrency)
        self._stop_event = asyncio.Event()

    async def run(self) -> None:
        logger.info(
            "Ecosystem trend scan worker started: interval_hours={}, sources={}",
            self._interval_hours,
            ",".join(self._source_types),
        )
        try:
            while not self._stop_event.is_set():
                try:
                    await self.run_once()
                except asyncio.CancelledError:
                    raise
                except Exception:
                    logger.exception("Ecosystem trend scan worker iteration failed")
                await wait_for_event(
                    self._stop_event,
                    timeout=self._seconds_until_next_bucket(datetime.now(UTC)),
                )
        finally:
            logger.info("Ecosystem trend scan worker stopped")

    def stop(self) -> None:
        self._stop_event.set()

    async def run_once(self, *, now: datetime | None = None) -> bool:
        observed_at = now or datetime.now(UTC)
        bucket = int(observed_at.timestamp() // self._interval_seconds)
        source_key = ",".join(sorted(self._source_types))
        homebrew_api_key = (
            ",".join(
                (self._homebrew_api_base_url, *self._homebrew_fallback_api_base_urls)
            )
            if "homebrew" in self._source_types
            else ""
        )
        digest = sha256(
            f"{SOURCE_POLICY_VERSION}\x1f{TAXONOMY_VERSION}\x1f"
            f"{self._interval_hours}\x1f"
            f"{source_key}\x1f{self._max_items}\x1f{homebrew_api_key}\x1f{bucket}".encode()
        ).hexdigest()[:24]
        scan_run_id = f"ecoscan_sched_{digest}"
        async with self._session_factory() as session:
            claimed = await EcosystemTrendRepository(session).claim_scheduled_scan(
                scan_run_id=scan_run_id,
                started_at=observed_at,
                requested_sources=self._source_types,
            )
            await session.commit()
        if not claimed:
            return False

        started = perf_counter()
        try:
            report = await run_ecosystem_scan(
                fetcher=WebSearchEcosystemFetcher(self._web_search),
                session_factory=self._session_factory,
                adapters=self._adapters,
                max_items_per_request=self._max_items,
                source_concurrency=self._source_concurrency,
                now=observed_at,
                scan_run_id=scan_run_id,
                embedding_provider=self._embedding_provider,
                topic_modeler=self._topic_modeler,
                semantic_index=self._semantic_index,
            )
            logger.info(
                "Ecosystem trend scan completed: scan_run_id={}, status={}, "
                "evidence={}, topics={}, fetches={}, network_requests={}, "
                "cache_hits={}, duration_ms={}",
                report.scan_run_id,
                report.status,
                report.evidence_count,
                report.topic_count,
                report.fetch_request_count,
                report.web_request_count,
                report.cache_hit_count,
                report.duration_ms,
            )
            return True
        except asyncio.CancelledError:
            raise
        except Exception as error:
            async with self._session_factory() as session:
                await EcosystemTrendRepository(session).fail_scan(
                    scan_run_id=scan_run_id,
                    finished_at=datetime.now(UTC),
                    duration_ms=round((perf_counter() - started) * 1000),
                    error_code=type(error).__name__,
                    error_message=str(error),
                )
                await session.commit()
            raise

    def _seconds_until_next_bucket(self, now: datetime) -> float:
        next_bucket = (
            int(now.timestamp() // self._interval_seconds) + 1
        ) * self._interval_seconds
        return max(1.0, next_bucket - now.timestamp())


__all__ = ["EcosystemTrendScanWorker"]
