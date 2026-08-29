"""Code-callable web search, page fetch, and deterministic cleaning service."""

from __future__ import annotations

import asyncio
from collections import OrderedDict
from collections.abc import Iterable, Sequence
from dataclasses import dataclass, replace
import html as html_module
import re
import ssl
from time import monotonic
from typing import Protocol
from urllib.parse import urlsplit

import httpx2

from artifex.cleaning.job_posting import EmptyJobPostingError, JobPostingCleaner
from artifex.core.settings import Settings
from artifex.websearch.fetcher import (
    AddressResolver,
    DnsOverHttpsResolver,
    WebPageFetcher,
)
from artifex.websearch.models import (
    CleanedWebPage,
    SearchResponse,
    WebCrawlRequest,
    WebFetchError,
    WebFetchRequest,
    WebFetchResponse,
    WebPage,
    WebPageCleaningError,
    WebSearchProvider,
)
from artifex.websearch.providers import (
    DuckDuckGoSearchProvider,
    OfflineSearchProvider,
)
from artifex.websearch.security import (
    DEFAULT_FAKE_IP_CIDRS,
    normalize_http_url,
    parse_fake_ip_cidrs,
    validate_public_host,
)


_CHARSET_RE = re.compile(r"charset=\s*[\"']?([\w.-]+)", re.IGNORECASE)
_TITLE_RE = re.compile(
    r"<title\b[^>]*>(?P<title>.*?)</title\s*>",
    re.IGNORECASE | re.DOTALL,
)
_TAG_RE = re.compile(r"<[^>]+>")
_FETCH_HEADERS = {
    "Accept": "text/html,application/xhtml+xml;q=0.9,*/*;q=0.1",
    "User-Agent": "ARTIFEX-WebSearch/1.0",
}


@dataclass(frozen=True, slots=True)
class WebSearchServiceConfig:
    """Operational limits for one service instance."""

    search_timeout_seconds: float = 8.0
    connect_timeout_seconds: float = 5.0
    read_timeout_seconds: float = 20.0
    fetch_timeout_seconds: float = 20.0
    max_response_bytes: int = 10 * 1024 * 1024
    max_redirects: int = 5
    cache_ttl_seconds: float = 15 * 60
    cache_max_bytes: int = 50 * 1024 * 1024
    max_concurrent_fetches: int = 8
    domain_concurrency: int = 2
    domain_minimum_interval_seconds: float = 0.0
    max_results: int = 10
    allow_fake_ip_proxy: bool = False
    fake_ip_cidrs: tuple[str, ...] = DEFAULT_FAKE_IP_CIDRS

    def __post_init__(self) -> None:
        if (
            self.search_timeout_seconds <= 0
            or self.connect_timeout_seconds <= 0
            or self.read_timeout_seconds <= 0
            or self.fetch_timeout_seconds <= 0
        ):
            raise ValueError("web search timeouts must be positive")
        if self.max_response_bytes < 1 or self.max_redirects < 0:
            raise ValueError("web fetch limits are invalid")
        if self.cache_ttl_seconds < 0 or self.cache_max_bytes < 0:
            raise ValueError("web cache limits are invalid")
        if self.max_concurrent_fetches < 1 or not 1 <= self.max_results <= 10:
            raise ValueError("web search concurrency/results limits are invalid")
        if self.domain_concurrency < 1 or self.domain_minimum_interval_seconds < 0:
            raise ValueError("web search domain limits are invalid")
        _validate_fake_ip_cidrs(self.fake_ip_cidrs)


@dataclass(frozen=True, slots=True)
class _CacheEntry:
    page: WebPage
    expires_at: float
    size_bytes: int


class BrowserPageCrawler(Protocol):
    async def fetch(
        self,
        request: WebCrawlRequest,
        *,
        allowed_domains: tuple[str, ...],
        blocked_domains: tuple[str, ...],
    ) -> WebFetchResponse: ...

    async def close(self) -> None: ...


class WebSearchService:
    """Search public metadata and fetch bounded HTML pages.

    The service owns no persistence and never follows an unvalidated redirect.
    It reuses :class:`JobPostingCleaner` for page cleaning, so cleaned output has
    the same schema, evidence segments, duplicate handling, and content hash as
    imported job documents.
    """

    def __init__(
        self,
        provider: WebSearchProvider | None = None,
        *,
        cleaner: JobPostingCleaner | None = None,
        config: WebSearchServiceConfig | None = None,
        client: httpx2.AsyncClient | None = None,
        owns_client: bool = False,
        resolver: AddressResolver | None = None,
        browser_crawler: BrowserPageCrawler | None = None,
    ) -> None:
        self._config = config or WebSearchServiceConfig()
        self._provider = provider or OfflineSearchProvider()
        self._cleaner = cleaner or JobPostingCleaner()
        if client is None:
            client = httpx2.AsyncClient(
                timeout=self._config.fetch_timeout_seconds,
                follow_redirects=False,
                max_redirects=0,
                headers=_FETCH_HEADERS,
            )
            owns_client = True
        self._client = client
        self._owns_client = owns_client
        self._page_fetcher = WebPageFetcher(
            client,
            resolver=resolver,
            connect_timeout_seconds=min(
                self._config.connect_timeout_seconds,
                self._config.fetch_timeout_seconds,
            ),
            read_timeout_seconds=min(
                self._config.read_timeout_seconds,
                self._config.fetch_timeout_seconds,
            ),
            total_timeout_seconds=self._config.fetch_timeout_seconds,
            max_redirects=self._config.max_redirects,
            max_response_bytes=self._config.max_response_bytes,
            domain_concurrency=self._config.domain_concurrency,
            domain_minimum_interval_seconds=(
                self._config.domain_minimum_interval_seconds
            ),
            allow_fake_ip_proxy=self._config.allow_fake_ip_proxy,
            fake_ip_cidrs=self._config.fake_ip_cidrs,
        )
        self._browser_crawler = browser_crawler
        self._fetch_semaphore = asyncio.Semaphore(self._config.max_concurrent_fetches)
        self._cache: OrderedDict[str, _CacheEntry] = OrderedDict()
        self._cache_bytes = 0
        self._cache_lock = asyncio.Lock()
        self._closed = False

    async def __aenter__(self) -> WebSearchService:
        return self

    async def __aexit__(self, *_args: object) -> None:
        await self.close()

    async def close(self) -> None:
        if self._closed:
            return
        self._closed = True
        if self._browser_crawler is not None:
            await self._browser_crawler.close()
        if self._owns_client and self._client is not None:
            await self._client.aclose()
        close_provider = getattr(self._provider, "close", None)
        if close_provider is not None:
            await close_provider()

    async def clear_cache(self) -> None:
        async with self._cache_lock:
            self._cache.clear()
            self._cache_bytes = 0

    async def search(
        self,
        query: str,
        *,
        max_results: int = 8,
        allowed_domains: Sequence[str] = (),
        blocked_domains: Sequence[str] = (),
    ) -> SearchResponse:
        self._ensure_open()
        normalized_query = _validate_query(query)
        limit = _validate_result_limit(max_results, self._config.max_results)
        allowed, blocked = _normalize_domain_filters(
            allowed_domains,
            blocked_domains,
        )
        output = await self._provider.search(
            query=normalized_query,
            max_results=limit,
        )
        filtered = tuple(
            replace(hit, rank=rank)
            for rank, hit in enumerate(
                (
                    hit
                    for hit in output.results
                    if _domain_allowed(
                        urlsplit(hit.url).hostname or "",
                        allowed=allowed,
                        blocked=blocked,
                    )
                ),
                start=1,
            )
        )[:limit]
        return SearchResponse(
            query=normalized_query,
            results=filtered,
            provider=self._provider.name,
            truncated=output.truncated or len(output.results) > limit,
            notice=output.notice,
            metadata=dict(output.metadata),
        )

    async def fetch_html(
        self,
        url: str,
        *,
        allowed_domains: Sequence[str] = (),
        blocked_domains: Sequence[str] = (),
    ) -> WebPage:
        self._ensure_open()
        requested_url = normalize_http_url(url)
        allowed, blocked = _normalize_domain_filters(
            allowed_domains,
            blocked_domains,
        )
        _enforce_domain_policy(
            requested_url,
            allowed=allowed,
            blocked=blocked,
        )

        cached = await self._get_cached(requested_url)
        if cached is not None:
            return replace(cached, cached=True)

        response = await self.fetch_page(
            WebFetchRequest(url=requested_url),
            allowed_domains=allowed,
            blocked_domains=blocked,
        )
        if not 200 <= response.status_code < 300:
            raise WebFetchError(
                f"web fetch returned HTTP {response.status_code}",
                code=f"HTTP_{response.status_code}",
                retryable=response.status_code == 429
                or 500 <= response.status_code <= 599,
                status_code=response.status_code,
            )
        html = _decode_content(
            response.content,
            response.headers.get("content-type"),
        )
        page = WebPage(
            requested_url=response.requested_url,
            url=response.final_url,
            status_code=response.status_code,
            content_type=response.content_type or "text/html",
            html=html,
            content_bytes=len(response.content),
        )
        await self._store_cached(requested_url, page)
        return page

    async def fetch_page(
        self,
        request: WebFetchRequest,
        *,
        allowed_domains: Sequence[str] = (),
        blocked_domains: Sequence[str] = (),
    ) -> WebFetchResponse:
        """Fetch one uncached page while retaining source-observable metadata."""

        self._ensure_open()
        allowed, blocked = _normalize_domain_filters(
            allowed_domains,
            blocked_domains,
        )
        normalized = normalize_http_url(request.url)

        def validate_destination(url: str) -> None:
            _enforce_domain_policy(url, allowed=allowed, blocked=blocked)

        async with self._fetch_semaphore:
            return await self._page_fetcher.fetch(
                replace(request, url=normalized),
                validate_destination=validate_destination,
            )

    async def crawl_page(
        self,
        request: WebCrawlRequest,
        *,
        allowed_domains: Sequence[str] = (),
        blocked_domains: Sequence[str] = (),
    ) -> WebFetchResponse:
        """Render one bounded page through Crawl4AI behind this safe facade."""

        self._ensure_open()
        allowed, blocked = _normalize_domain_filters(
            allowed_domains,
            blocked_domains,
        )
        normalized = normalize_http_url(request.url, preserve_fragment=True)
        _enforce_domain_policy(normalized, allowed=allowed, blocked=blocked)
        if self._browser_crawler is None:
            raise WebFetchError(
                "Crawl4AI browser crawler is not configured",
                code="CRAWL4AI_NOT_CONFIGURED",
            )
        async with self._fetch_semaphore:
            async with self._page_fetcher.reserve_domain(normalized):
                try:
                    response = await self._browser_crawler.fetch(
                        replace(request, url=normalized),
                        allowed_domains=allowed,
                        blocked_domains=blocked,
                    )
                except WebFetchError as error:
                    if error.status_code == 429:
                        self._page_fetcher.cool_down_domain(
                            normalized,
                            error.retry_after,
                        )
                    raise
                if response.status_code == 429:
                    self._page_fetcher.cool_down_domain(
                        normalized,
                        response.headers.get("retry-after"),
                    )
                return response

    async def fetch_and_clean(
        self,
        url: str,
        *,
        allowed_domains: Sequence[str] = (),
        blocked_domains: Sequence[str] = (),
    ) -> CleanedWebPage:
        page = await self.fetch_html(
            url,
            allowed_domains=allowed_domains,
            blocked_domains=blocked_domains,
        )
        title = _extract_title(page.html) or (urlsplit(page.url).hostname or page.url)
        try:
            cleaned = await asyncio.to_thread(
                self._cleaner.clean,
                raw_text=page.html,
                title=title,
                content_type=page.content_type,
            )
        except (EmptyJobPostingError, ValueError, RuntimeError) as error:
            raise WebPageCleaningError(
                f"page content cannot be cleaned: {page.url}"
            ) from error
        return CleanedWebPage(page=page, cleaned=cleaned)

    def _ensure_open(self) -> None:
        if self._closed:
            raise RuntimeError("WebSearchService is closed")

    async def _get_cached(self, url: str) -> WebPage | None:
        if self._config.cache_ttl_seconds <= 0:
            return None
        now = monotonic()
        async with self._cache_lock:
            entry = self._cache.get(url)
            if entry is None:
                return None
            if entry.expires_at <= now:
                self._cache.pop(url, None)
                self._cache_bytes -= entry.size_bytes
                return None
            self._cache.move_to_end(url)
            return entry.page

    async def _store_cached(self, url: str, page: WebPage) -> None:
        if (
            self._config.cache_ttl_seconds <= 0
            or page.content_bytes > self._config.cache_max_bytes
        ):
            return
        entry = _CacheEntry(
            page=page,
            expires_at=monotonic() + self._config.cache_ttl_seconds,
            size_bytes=page.content_bytes,
        )
        async with self._cache_lock:
            previous = self._cache.pop(url, None)
            if previous is not None:
                self._cache_bytes -= previous.size_bytes
            self._cache[url] = entry
            self._cache_bytes += entry.size_bytes
            while self._cache and self._cache_bytes > self._config.cache_max_bytes:
                _, evicted = self._cache.popitem(last=False)
                self._cache_bytes -= evicted.size_bytes


def build_web_search_service(
    settings: Settings,
    *,
    cleaner: JobPostingCleaner | None = None,
) -> WebSearchService:
    """Build the one shared search/fetch service used by Agent and workers."""

    timeout = float(settings.agent_websearch_timeout_seconds)
    config = WebSearchServiceConfig(
        search_timeout_seconds=timeout,
        connect_timeout_seconds=float(
            getattr(settings, "status_fetch_connect_timeout_seconds", 5.0)
        ),
        read_timeout_seconds=float(
            getattr(settings, "status_fetch_read_timeout_seconds", 20.0)
        ),
        fetch_timeout_seconds=float(
            getattr(settings, "agent_websearch_fetch_timeout_seconds", 20.0)
        ),
        max_response_bytes=int(
            getattr(settings, "agent_websearch_max_response_bytes", 10 * 1024 * 1024)
        ),
        max_redirects=int(getattr(settings, "agent_websearch_max_redirects", 5)),
        cache_ttl_seconds=float(
            getattr(settings, "agent_websearch_cache_ttl_seconds", 15 * 60)
        ),
        cache_max_bytes=int(
            getattr(settings, "agent_websearch_cache_max_bytes", 50 * 1024 * 1024)
        ),
        max_concurrent_fetches=int(
            getattr(settings, "agent_websearch_max_concurrent_fetches", 8)
        ),
        domain_concurrency=int(getattr(settings, "status_fetch_domain_concurrency", 2)),
        domain_minimum_interval_seconds=float(
            getattr(settings, "status_fetch_domain_minimum_interval_seconds", 0.0)
        ),
        allow_fake_ip_proxy=bool(
            getattr(settings, "agent_websearch_allow_fake_ip_proxy", False)
        ),
        fake_ip_cidrs=_settings_fake_ip_cidrs(settings),
    )
    provider_name = (
        settings.agent_websearch_provider
        if settings.agent_websearch_enabled
        else "offline"
    )
    proxy_secret = getattr(settings, "status_fetch_proxy_url", None)
    proxy_url = proxy_secret.get_secret_value() if proxy_secret is not None else None
    tls_context: ssl.SSLContext | bool = True
    if bool(getattr(settings, "status_fetch_allow_legacy_tls", False)):
        tls_context = ssl.create_default_context()
        tls_context.options |= ssl.OP_LEGACY_SERVER_CONNECT
    client = httpx2.AsyncClient(
        timeout=config.fetch_timeout_seconds,
        follow_redirects=False,
        max_redirects=0,
        trust_env=False,
        proxy=proxy_url,
        verify=tls_context,
        limits=httpx2.Limits(
            max_connections=max(20, config.max_concurrent_fetches),
            max_keepalive_connections=min(10, config.max_concurrent_fetches),
        ),
        headers=_FETCH_HEADERS,
    )
    page_resolver: AddressResolver | None = (
        DnsOverHttpsResolver(client) if proxy_url else None
    )
    if provider_name == "duckduckgo":
        provider: WebSearchProvider = DuckDuckGoSearchProvider(
            base_url=settings.agent_websearch_duckduckgo_base_url,
            timeout_seconds=timeout,
            max_response_bytes=min(config.max_response_bytes, 1_000_000),
            client=client,
            resolver=_search_resolver(config, page_resolver),
        )
    else:
        provider = OfflineSearchProvider()
    from artifex.websearch.crawl4ai_adapter import Crawl4AIPageCrawler

    browser_crawler = Crawl4AIPageCrawler(
        default_timeout_seconds=config.fetch_timeout_seconds,
        default_max_response_bytes=config.max_response_bytes,
        allow_fake_ip_proxy=config.allow_fake_ip_proxy,
        fake_ip_cidrs=config.fake_ip_cidrs,
        proxy_url=proxy_url,
    )
    return WebSearchService(
        provider,
        cleaner=cleaner,
        config=config,
        client=client,
        owns_client=True,
        resolver=page_resolver,
        browser_crawler=browser_crawler,
    )


def _settings_fake_ip_cidrs(settings: Settings) -> tuple[str, ...]:
    value = getattr(settings, "agent_websearch_fake_ip_cidrs", None)
    if value is None:
        return DEFAULT_FAKE_IP_CIDRS
    if isinstance(value, str):
        cidrs = tuple(item.strip() for item in value.split(",") if item.strip())
    else:
        cidrs = tuple(str(item).strip() for item in value if str(item).strip())
    return cidrs or DEFAULT_FAKE_IP_CIDRS


def _validate_fake_ip_cidrs(cidrs: Iterable[str]) -> None:
    parse_fake_ip_cidrs(cidrs)


def _search_resolver(
    config: WebSearchServiceConfig,
    page_resolver: AddressResolver | None,
):
    async def _resolver(host: str) -> None:
        if page_resolver is not None:
            addresses = await page_resolver(host, 443)
            if not addresses:
                raise WebFetchError(
                    "search host resolved to no address",
                    code="DNS_NO_ADDRESS",
                    retryable=True,
                )
            return
        await validate_public_host(
            host,
            allow_fake_ip_proxy=config.allow_fake_ip_proxy,
            fake_ip_cidrs=config.fake_ip_cidrs,
        )

    return _resolver


def _validate_query(value: str) -> str:
    if not isinstance(value, str):
        raise ValueError("search query must be a string")
    query = " ".join(value.strip().split())
    if not 2 <= len(query) <= 300:
        raise ValueError("search query must contain 2-300 characters")
    return query


def _validate_result_limit(value: int, maximum: int) -> int:
    if (
        not isinstance(value, int)
        or isinstance(value, bool)
        or not 1 <= value <= maximum
    ):
        raise ValueError(f"max_results must be between 1 and {maximum}")
    return value


def _normalize_domain_filters(
    allowed_domains: Sequence[str],
    blocked_domains: Sequence[str],
) -> tuple[tuple[str, ...], tuple[str, ...]]:
    allowed = _normalize_domains(allowed_domains)
    blocked = _normalize_domains(blocked_domains)
    if allowed and blocked:
        raise ValueError("allowed_domains and blocked_domains are mutually exclusive")
    return allowed, blocked


def _normalize_domains(domains: Iterable[str]) -> tuple[str, ...]:
    normalized: list[str] = []
    for domain in domains:
        value = domain.strip().casefold().rstrip(".")
        if value.startswith(".") or "/" in value or ":" in value or not value:
            raise ValueError(f"invalid domain filter: {domain!r}")
        if value not in normalized:
            normalized.append(value)
    return tuple(normalized)


def _domain_allowed(
    hostname: str,
    *,
    allowed: tuple[str, ...],
    blocked: tuple[str, ...],
) -> bool:
    host = hostname.casefold().rstrip(".")
    if any(host == domain or host.endswith(f".{domain}") for domain in blocked):
        return False
    return not allowed or any(
        host == domain or host.endswith(f".{domain}") for domain in allowed
    )


def _enforce_domain_policy(
    url: str,
    *,
    allowed: tuple[str, ...],
    blocked: tuple[str, ...],
) -> None:
    host = urlsplit(url).hostname or ""
    if not _domain_allowed(host, allowed=allowed, blocked=blocked):
        raise WebFetchError(f"domain policy rejected host: {host}")


def _decode_content(content: bytes, content_type: str | None) -> str:
    charset_match = _CHARSET_RE.search(content_type or "")
    encoding = charset_match.group(1) if charset_match else "utf-8"
    try:
        return content.decode(encoding, errors="replace")
    except LookupError:
        return content.decode("utf-8", errors="replace")


def _extract_title(value: str) -> str:
    match = _TITLE_RE.search(value[:100_000])
    if match is None:
        return ""
    return html_module.unescape(
        " ".join(_TAG_RE.sub("", match.group("title")).split())
    )[:300]


__all__ = [
    "BrowserPageCrawler",
    "WebSearchService",
    "WebSearchServiceConfig",
    "build_web_search_service",
]
