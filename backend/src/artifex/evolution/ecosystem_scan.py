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

from loguru import logger

from artifex.evolution.ecosystem_discovery import (
    LOCAL_EMBEDDING_MODEL,
    discover_topics,
)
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
from artifex.evolution.ecosystem_topic_modeler import (
    EcosystemTopicModeler,
    defer_unmodeled_topics,
)
from artifex.llm.embeddings import EmbeddingProvider
from artifex.storage.postgres.database import AsyncSessionFactory
from artifex.storage.postgres.ecosystem_trends import EcosystemTrendRepository
from artifex.storage.postgres.ecosystem_trends import source_cache_key
from artifex.storage.qdrant.catalog import (
    GLOBAL_CATALOG_SCOPE,
    CatalogCorpus,
    CatalogDocument,
    CatalogSemanticIndex,
    CatalogSemanticUnavailable,
)


@dataclass(frozen=True, slots=True)
class EcosystemScanReport:
    scan_run_id: str
    status: str
    evidence_count: int
    matched_evidence_count: int
    novel_evidence_count: int
    ambiguous_evidence_count: int
    noise_evidence_count: int
    discovered_topic_count: int
    topic_count: int
    fetch_request_count: int
    web_request_count: int
    cache_hit_count: int
    llm_request_count: int
    llm_tokens: int
    duration_ms: int
    stage_timings_ms: dict[str, int]
    source_results: tuple[SourceCollectionResult, ...]
    signals: tuple[TrendTopicSignal, ...]
    topic_modeling_error: str | None = None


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
    embedding_provider: EmbeddingProvider | None = None,
    topic_modeler: EcosystemTopicModeler | None = None,
    semantic_index: CatalogSemanticIndex | None = None,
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
        topic_definitions = await repository.load_topic_definitions()
        pending_evidence = await repository.load_pending_novelty_evidence(
            now=observed_at
        )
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
    discovery_evidence = (
        tuple(
            {item.evidence_id: item for item in (*pending_evidence, *evidence)}.values()
        )
        if evidence
        else evidence
    )
    embedding_started = perf_counter()
    vectors = None
    embedding_model = LOCAL_EMBEDDING_MODEL
    if discovery_evidence and embedding_provider is not None:
        documents = tuple(
            _ecosystem_catalog_document(item) for item in discovery_evidence
        )
        vectors = {}
        embedding_model = str(
            getattr(embedding_provider, "model", "configured-embedding-provider")
        )
        if semantic_index is not None:
            try:
                vectors.update(await semantic_index.get_vectors(documents))
            except CatalogSemanticUnavailable as error:
                logger.warning(
                    "Ecosystem vector cache unavailable; recomputing current batch: {}",
                    type(error).__name__,
                )
        missing = tuple(
            (item, document)
            for item, document in zip(
                discovery_evidence,
                documents,
                strict=True,
            )
            if item.evidence_id not in vectors
        )
        projected_documents: list[CatalogDocument] = []
        projected_vectors: list[list[float]] = []
        for index in range(0, len(missing), 64):
            batch = missing[index : index + 64]
            projected = await embedding_provider.embed(
                [
                    document.text
                    for _item, document in batch
                ]
            )
            if len(projected) != len(batch):
                raise ValueError(
                    "ecosystem embeddings must contain one vector per evidence"
                )
            vectors.update(
                {
                    item.evidence_id: vector
                    for (item, _document), vector in zip(
                        batch,
                        projected,
                        strict=True,
                    )
                }
            )
            projected_documents.extend(document for _item, document in batch)
            projected_vectors.extend(projected)
        if semantic_index is not None and projected_documents:
            try:
                await semantic_index.upsert_vectors(
                    projected_documents,
                    projected_vectors,
                )
            except CatalogSemanticUnavailable as error:
                logger.warning(
                    "Ecosystem vector cache update failed; scan remains authoritative: {}",
                    type(error).__name__,
                )
    embedding_ms = round((perf_counter() - embedding_started) * 1000)
    discovery_started = perf_counter()
    discovery = discover_topics(
        discovery_evidence,
        now=observed_at,
        definitions=topic_definitions,
        previous_signals=previous_signals,
        semantic_vectors=vectors,
        embedding_model=embedding_model,
    )
    discovery_ms = round((perf_counter() - discovery_started) * 1000)
    modeling_started = perf_counter()
    llm_request_count = 0
    llm_tokens = 0
    topic_modeling_error = None
    modeling_error_code = None
    if topic_modeler is not None:
        try:
            modeled = await topic_modeler.model(discovery, evidence=discovery_evidence)
        except Exception as error:
            modeling_error_code = (
                "ECOSYSTEM_TOPIC_MODELING_TIMEOUT"
                if isinstance(error, TimeoutError)
                else "ECOSYSTEM_TOPIC_MODELING_UNAVAILABLE"
            )
            topic_modeling_error = f"{type(error).__name__}: {str(error) or 'topic induction did not finish'}"
            discovery = defer_unmodeled_topics(discovery)
            logger.warning(
                "Ecosystem topic induction unavailable; preserving evidence and "
                "deferring unreviewed candidates: {}",
                topic_modeling_error,
            )
        else:
            discovery = modeled.discovery
            llm_request_count = modeled.metrics.requests
            llm_tokens = modeled.metrics.input_tokens + modeled.metrics.output_tokens
            if modeled.error is not None:
                modeling_error_code = (
                    "ECOSYSTEM_TOPIC_MODELING_TIMEOUT"
                    if isinstance(modeled.error, TimeoutError)
                    else "ECOSYSTEM_TOPIC_MODELING_UNAVAILABLE"
                )
                topic_modeling_error = (
                    f"{type(modeled.error).__name__}: "
                    f"{str(modeled.error) or 'topic induction did not finish'}"
                )
                logger.warning(
                    "Ecosystem topic induction partially unavailable; preserving "
                    "{} successful model requests and deferring the remaining "
                    "candidates: {}",
                    llm_request_count,
                    topic_modeling_error,
                )
    modeling_ms = round((perf_counter() - modeling_started) * 1000)
    trend_started = perf_counter()
    signals = build_trend_signals(
        discovery_evidence,
        now=observed_at,
        previous_signals=previous_signals,
        unavailable_source_types=(
            item.source_type for item in results if item.status != "succeeded"
        ),
        definitions=topic_definitions,
        discovery_report=discovery,
        freeze_unobserved_topics=topic_modeling_error is not None,
    )
    trend_processing_ms = round((perf_counter() - trend_started) * 1000)
    finished_at = datetime.now(UTC)
    resolved_scan_run_id = scan_run_id or f"ecoscan_{uuid4().hex[:24]}"
    stage_timings_ms = {
        "cache_load": cache_load_ms,
        "collection": collection_ms,
        "cache_write": cache_write_ms,
        "semantic_embedding": embedding_ms,
        "topic_discovery": discovery_ms,
        "topic_modeling": modeling_ms,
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
            discovery=discovery,
            duration_ms=0,
            stage_timings_ms=stage_timings_ms,
            llm_request_count=llm_request_count,
            llm_tokens=llm_tokens,
            error_code=modeling_error_code,
            error_message=topic_modeling_error,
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
            {
                value
                for signal in signals
                for value in signal.evidence_ids
                if value in {item.evidence_id for item in evidence}
            }
        ),
        novel_evidence_count=run.novel_evidence_count,
        ambiguous_evidence_count=run.ambiguous_evidence_count,
        noise_evidence_count=run.noise_evidence_count,
        discovered_topic_count=run.discovered_topic_count,
        topic_count=len(signals),
        fetch_request_count=fetch_request_count,
        web_request_count=max(0, fetch_request_count - cache_hit_count),
        cache_hit_count=cache_hit_count,
        llm_request_count=llm_request_count,
        llm_tokens=llm_tokens,
        duration_ms=duration_ms,
        stage_timings_ms=stage_timings_ms,
        source_results=results,
        signals=signals,
        topic_modeling_error=topic_modeling_error,
    )


def _ecosystem_catalog_document(item) -> CatalogDocument:
    text = " ".join(
        (
            item.title,
            item.raw_text[:800],
            item.canonical_entity or "",
            " ".join(item.tags),
        )
    ).strip()
    return CatalogDocument(
        corpus=CatalogCorpus.ECOSYSTEM,
        workspace_id=GLOBAL_CATALOG_SCOPE,
        document_id=item.evidence_id,
        version_id=None,
        text=text,
        content_hash=item.content_digest,
        metadata={
            # ``EcosystemSourceType`` is a string Literal in the DTO contract,
            # while a few adapters/tests may provide a compatible StrEnum.
            # Normalize both forms before indexing the evidence document.
            "source_type": getattr(item.source_type, "value", item.source_type),
            "published_at": item.published_at.isoformat()
            if item.published_at is not None
            else None,
        },
    )


__all__ = [
    "EcosystemScanReport",
    "PersistentCachingEcosystemFetcher",
    "run_ecosystem_scan",
]
