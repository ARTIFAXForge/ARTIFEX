from __future__ import annotations

import hashlib
import logging
import time
from dataclasses import dataclass, replace
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit
from uuid import uuid4
from typing import Any, Protocol

from artifex.rag.contracts import (
    SearchHit,
    SearchRequest,
    SearchResponse,
    SearchMetrics,
)
from artifex.rag.errors import SearchConfigurationError, SearchProviderError


_TRACKING = {"gclid", "fbclid", "ref", "ref_src"}
logger = logging.getLogger(__name__)


def normalize_url(url: str) -> str:
    """Return a stable URL suitable for identity/deduplication."""
    parts = urlsplit(url.strip())
    scheme = parts.scheme.lower() or "https"
    host = (parts.hostname or "").lower()
    if host.startswith("www."):
        host = host[4:]
    port = parts.port
    netloc = host
    if port and not (
        (scheme == "https" and port == 443) or (scheme == "http" and port == 80)
    ):
        netloc += f":{port}"
    pairs = [
        (key, value)
        for key, value in parse_qsl(parts.query, keep_blank_values=True)
        if not key.lower().startswith("utm_") and key.lower() not in _TRACKING
    ]
    path = parts.path.rstrip("/") or "/"
    return urlunsplit((scheme, netloc, path, urlencode(sorted(set(pairs))), ""))


def normalize_hit(hit: SearchHit) -> SearchHit:
    return replace(hit, canonical_url=normalize_url(hit.url))


class SearchProvider(Protocol):
    name: str

    async def search(self, request: SearchRequest) -> SearchResponse: ...


class FakeSearchProvider:
    name = "fake"

    def __init__(self, fixtures: dict[str, list[SearchHit]] | None = None) -> None:
        self.fixtures = fixtures or {}
        self.calls: list[SearchRequest] = []

    async def search(self, request: SearchRequest) -> SearchResponse:
        self.calls.append(request)
        hits = tuple(self.fixtures.get(request.query, ()))[: request.max_results]
        return SearchResponse(
            request.query, self.name, hits, f"fake_{uuid4().hex}", 0.0
        )


class MockSearchProvider(FakeSearchProvider):
    name = "mock"


class PlaceholderSearchProvider:
    name = "placeholder"

    async def search(self, request: SearchRequest) -> SearchResponse:
        raise SearchConfigurationError(
            "真实 Search Provider 未配置；请设置 WEB_SEARCH_PROVIDER、"
            "WEB_SEARCH_API_KEY 和 WEB_SEARCH_BASE_URL，或注入 FakeSearchProvider。"
        )


@dataclass(frozen=True, slots=True)
class SearchSettings:
    provider: str = ""
    api_key: str = ""
    base_url: str = ""
    model: str = ""
    engine_type: str = "LiteAdvanced"
    timeout: float = 15.0
    max_results: int = 10
    cache_ttl: float = 300.0
    max_queries_per_task: int = 5
    max_results_per_query: int = 20
    max_total_results: int = 100
    max_fetch_documents: int = 50
    max_content_length: int = 500_000
    retry_limit: int = 2
    minimum_evidence_count: int = 3
    minimum_independent_source_clusters: int = 2
    near_duplicate_threshold: float = 0.82
    local_rerank_enabled: bool = True
    rerank_min_score: float = 0.45
    fetch_top_k: int = 5
    document_gate_enabled: bool = True
    document_min_score: float = 0.50
    document_chunks_top_k: int = 3

    @classmethod
    def from_env(cls, env: dict[str, str] | None = None) -> "SearchSettings":
        import os

        values = env or os.environ

        def number(name: str, default: str, cast):
            try:
                return cast(values.get(name, default))
            except (TypeError, ValueError) as exc:
                raise SearchConfigurationError(f"{name} 配置无效") from exc

        return cls(
            provider=values.get("WEB_SEARCH_PROVIDER", "").strip(),
            api_key=values.get("WEB_SEARCH_API_KEY", "").strip(),
            base_url=values.get("WEB_SEARCH_BASE_URL", "").strip(),
            model=values.get("WEB_SEARCH_MODEL", "").strip(),
            engine_type=values.get("ALIYUN_IQS_ENGINE_TYPE", "LiteAdvanced").strip(),
            timeout=number("WEB_SEARCH_TIMEOUT", "15", float),
            max_results=number("WEB_SEARCH_MAX_RESULTS", "10", int),
            cache_ttl=number("WEB_SEARCH_CACHE_TTL", "300", float),
            local_rerank_enabled=values.get("WEB_SEARCH_LOCAL_RERANK_ENABLED", "true").lower() == "true",
            rerank_min_score=number("WEB_SEARCH_RERANK_MIN_SCORE", "0.45", float),
            fetch_top_k=number("WEB_SEARCH_FETCH_TOP_K", "5", int),
            document_gate_enabled=values.get("DOCUMENT_RELEVANCE_GATE_ENABLED", "true").lower() == "true",
            document_min_score=number("DOCUMENT_RELEVANCE_MIN_SCORE", "0.50", float),
            document_chunks_top_k=number("DOCUMENT_RELEVANT_CHUNKS_TOP_K", "3", int),
        )

    def require_real_provider(self) -> None:
        if not (self.provider and self.api_key and self.base_url):
            raise SearchConfigurationError(
                "WEB_SEARCH_PROVIDER/API_KEY/BASE_URL 必须同时配置"
            )

    def require_supported_provider(self) -> None:
        self.require_real_provider()
        if self.provider == "aliyun_iqs" and self.engine_type != "LiteAdvanced":
            raise SearchConfigurationError("ALIYUN_IQS_ENGINE_TYPE 必须为 LiteAdvanced")


class ProviderRegistry:
    def __init__(self, providers: dict[str, SearchProvider] | None = None) -> None:
        self._providers = dict(providers or {})

    def register(self, name: str, provider: SearchProvider) -> None:
        self._providers[name] = provider

    def get(self, name: str) -> SearchProvider:
        try:
            return self._providers[name]
        except KeyError as exc:
            raise SearchConfigurationError(f"未知 Search Provider: {name}") from exc


def create_search_provider(
    settings: SearchSettings,
    client: Any,
) -> SearchProvider:
    """Create the configured real adapter without changing the provider boundary."""
    settings.require_supported_provider()
    if settings.provider == "aliyun_iqs":
        from artifex.rag.websearch.aliyun_iqs import AliyunIQSSearchProvider

        return AliyunIQSSearchProvider(
            client,
            api_key=settings.api_key,
            base_url=settings.base_url,
            engine_type=settings.engine_type,
            timeout=settings.timeout,
        )
    raise SearchConfigurationError(f"不支持的 Search Provider: {settings.provider}")


class QueryPlanner:
    def __init__(self, max_queries_per_task: int = 5) -> None:
        self.max_queries_per_task = max_queries_per_task

    def plan(
        self,
        task: str,
        *,
        expansions: tuple[str, ...] = (),
        language: str | None = None,
        time_range: str | None = None,
        allowed_domains: tuple[str, ...] = (),
        blocked_domains: tuple[str, ...] = (),
        search_type: str = "web",
    ) -> tuple[SearchRequest, ...]:
        raw = (task, *expansions)
        queries = tuple(dict.fromkeys(q.strip() for q in raw if q.strip()))[
            : self.max_queries_per_task
        ]
        return tuple(
            SearchRequest(
                q,
                language=language,
                time_range=time_range,
                allowed_domains=allowed_domains,
                blocked_domains=blocked_domains,
                search_type=search_type,
            )
            for q in queries
        )


class TTLSearchCache:
    def __init__(self, ttl_seconds: float = 300.0) -> None:
        self.ttl_seconds = ttl_seconds
        self._items: dict[str, tuple[float, SearchResponse]] = {}

    @staticmethod
    def key(provider: str, request: SearchRequest) -> str:
        raw = "|".join(
            (
                provider,
                normalize_query(request.query),
                request.time_range or "",
                ",".join(sorted(request.allowed_domains)),
                ",".join(sorted(request.blocked_domains)),
                str(request.max_results),
                str(request.metadata.get("engine_type", "")),
            )
        )
        return hashlib.sha256(raw.encode()).hexdigest()

    def get(self, provider: str, request: SearchRequest) -> SearchResponse | None:
        item = self._items.get(self.key(provider, request))
        if not item:
            return None
        if time.monotonic() - item[0] > self.ttl_seconds:
            self._items.pop(self.key(provider, request), None)
            return None
        return item[1]

    def put(
        self, provider: str, request: SearchRequest, response: SearchResponse
    ) -> None:
        self._items[self.key(provider, request)] = (time.monotonic(), response)


def normalize_query(query: str) -> str:
    return " ".join(query.casefold().split())


class SearchOrchestrator:
    def __init__(
        self,
        provider: SearchProvider,
        *,
        planner: QueryPlanner | None = None,
        cache: TTLSearchCache | None = None,
        settings: SearchSettings | None = None,
    ) -> None:
        self.provider = provider
        self.planner = planner or QueryPlanner()
        self.cache = cache or TTLSearchCache()
        self.settings = settings or SearchSettings()

    async def search(
        self,
        task: str,
        *,
        expansions: tuple[str, ...] = (),
        metrics: SearchMetrics | None = None,
    ) -> tuple[SearchHit, ...]:
        requests = self.planner.plan(task, expansions=expansions)
        if len(requests) > self.settings.max_queries_per_task:
            raise SearchProviderError("query 数量超过 max_queries_per_task")
        all_hits: list[SearchHit] = []
        for request in requests:
            if metrics:
                metrics.query_count += 1
                metrics.provider = self.provider.name
            response = self.cache.get(self.provider.name, request)
            if response is not None:
                if metrics:
                    metrics.cache_hits += 1
            else:
                response = await self.provider.search(request)
                self.cache.put(self.provider.name, request, response)
                if metrics:
                    metrics.provider_calls += 1
            all_hits.extend(normalize_hit(h) for h in response.results)
        if metrics:
            metrics.raw_search_hits += len(all_hits)
        unique: dict[str, SearchHit] = {}
        for hit in sorted(all_hits, key=lambda h: (h.rank, -(h.provider_score or 0))):
            unique.setdefault(hit.canonical_url, hit)
        hits = tuple(unique.values())[: self.settings.max_total_results]
        if metrics:
            metrics.deduplicated_hits = len(hits)
        return hits

    async def search_requests(
        self,
        requests: tuple[SearchRequest, ...],
        *,
        metrics: SearchMetrics | None = None,
        max_total_results: int | None = None,
        relevance: dict[str, Any] | None = None,
    ) -> tuple[SearchHit, ...]:
        """Execute an already planned, policy-bearing request list."""
        if len(requests) > self.settings.max_queries_per_task:
            raise SearchProviderError("query 数量超过 max_queries_per_task")
        all_hits: list[SearchHit] = []
        for request in requests:
            if metrics:
                metrics.query_count += 1
                metrics.provider = self.provider.name
            response = self.cache.get(self.provider.name, request)
            if response is not None:
                if metrics:
                    metrics.cache_hits += 1
            else:
                response = await self.provider.search(request)
                self.cache.put(self.provider.name, request, response)
                if metrics:
                    metrics.provider_calls += 1
            all_hits.extend(normalize_hit(hit) for hit in response.results)
        if metrics:
            metrics.raw_search_hits += len(all_hits)
        unique: dict[str, SearchHit] = {}
        for hit in sorted(all_hits, key=lambda item: (item.rank, -(item.provider_score or 0))):
            unique.setdefault(hit.canonical_url, hit)
        hits = tuple(unique.values())
        if relevance and relevance.get("embedding_provider") and self.settings.local_rerank_enabled:
            from artifex.rag.websearch.relevance import rerank_search_hits

            try:
                hits = await rerank_search_hits(
                    hits,
                    task_text=str(relevance.get("task_text", "")),
                    embedding_provider=relevance["embedding_provider"],
                )
                threshold = float(relevance.get("min_score", self.settings.rerank_min_score))
                for hit in hits:
                    logger.info(
                        "SEARCH_PRECISION title=%s domain=%s iqs_rank=%s local_relevance_score=%.4f decision=%s",
                        hit.title[:120],
                        (urlsplit(hit.url).hostname or ""),
                        hit.rank,
                        float(hit.metadata.get("local_relevance_score", 0.0)),
                        "ACCEPT" if float(hit.metadata.get("local_relevance_score", 0.0)) >= threshold else "REJECT",
                    )
                hits = tuple(
                    hit for hit in hits
                    if float(hit.metadata.get("local_relevance_score", 0.0)) >= threshold
                )
                if metrics:
                    metrics.rerank_accepted += len(hits)
                logger.info(
                    "SEARCH_PRECISION query=%s iqs_results=%s rerank_accepted=%s fetch_selected=%s",
                    ",".join(request.query for request in requests),
                    len(all_hits),
                    len(hits),
                    min(len(hits), int(relevance.get("fetch_top_k", self.settings.fetch_top_k))),
                )
            except Exception as exc:
                if metrics:
                    metrics.errors.append(f"SEARCH_RERANK_FAILED: {type(exc).__name__}")
        elif relevance:
            from artifex.rag.websearch.relevance import rank_search_hits

            hits = rank_search_hits(
                hits,
                target_role=relevance.get("target_role", ""),
                objective=relevance.get("objective", ""),
                preferred_source_types=tuple(relevance.get("preferred_source_types", ())),
                fetch_stats=relevance.get("fetch_stats"),
            )
        limit = max_total_results or self.settings.max_total_results
        if relevance and relevance.get("embedding_provider") and self.settings.local_rerank_enabled:
            limit = min(limit, int(relevance.get("fetch_top_k", self.settings.fetch_top_k)))
        from artifex.rag.websearch.relevance import select_fetch_hits

        hits = select_fetch_hits(
            hits,
            top_k=limit,
            recruitment_task=bool(relevance and relevance.get("recruitment_task")),
        )
        if metrics and relevance and relevance.get("embedding_provider") and self.settings.local_rerank_enabled:
            metrics.fetch_selected += len(hits)
        if metrics:
            metrics.deduplicated_hits += len(hits)
        return hits


__all__ = [name for name in globals() if not name.startswith("_")]
