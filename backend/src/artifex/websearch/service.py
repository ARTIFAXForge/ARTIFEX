"""Code-callable web search, page fetch, and deterministic cleaning service."""

from __future__ import annotations

import asyncio
from collections import OrderedDict
from collections.abc import Iterable, Sequence
from dataclasses import dataclass, replace
import html as html_module
import re
from time import monotonic
from urllib.parse import SplitResult, urljoin, urlsplit

import httpx2

from artifex.cleaning.job_posting import EmptyJobPostingError, JobPostingCleaner
from artifex.core.settings import Settings
from artifex.websearch.models import (
    CleanedWebPage,
    InvalidWebUrlError,
    SearchResponse,
    WebFetchError,
    WebPage,
    WebPageCleaningError,
    WebSearchProvider,
)
from artifex.websearch.providers import DuckDuckGoSearchProvider, OfflineSearchProvider
from artifex.websearch.security import (
    DEFAULT_FAKE_IP_CIDRS,
    normalize_http_url,
    parse_fake_ip_cidrs,
    resolve_all_public_ips,
    validate_public_host,
)


_HTML_MEDIA_TYPES = {"text/html", "application/xhtml+xml"}
_REDIRECT_STATUS_CODES = {301, 302, 303, 307, 308}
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
    fetch_timeout_seconds: float = 20.0
    max_response_bytes: int = 10 * 1024 * 1024
    max_redirects: int = 5
    cache_ttl_seconds: float = 15 * 60
    cache_max_bytes: int = 50 * 1024 * 1024
    max_concurrent_fetches: int = 8
    max_results: int = 10
    allow_fake_ip_proxy: bool = False
    fake_ip_cidrs: tuple[str, ...] = DEFAULT_FAKE_IP_CIDRS

    def __post_init__(self) -> None:
        if self.search_timeout_seconds <= 0 or self.fetch_timeout_seconds <= 0:
            raise ValueError("web search timeouts must be positive")
        if self.max_response_bytes < 1 or self.max_redirects < 0:
            raise ValueError("web fetch limits are invalid")
        if self.cache_ttl_seconds < 0 or self.cache_max_bytes < 0:
            raise ValueError("web cache limits are invalid")
        if self.max_concurrent_fetches < 1 or not 1 <= self.max_results <= 10:
            raise ValueError("web search concurrency/results limits are invalid")
        _validate_fake_ip_cidrs(self.fake_ip_cidrs)


@dataclass(frozen=True, slots=True)
class _CacheEntry:
    page: WebPage
    expires_at: float
    size_bytes: int


@dataclass(frozen=True, slots=True)
class _ResponseSnapshot:
    status_code: int
    headers: dict[str, str]
    content: bytes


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
    ) -> None:
        self._config = config or WebSearchServiceConfig()
        self._provider = provider or OfflineSearchProvider()
        self._cleaner = cleaner or JobPostingCleaner()
        self._client = client
        self._owns_client = owns_client
        self._client_lock = asyncio.Lock()
        self._fetch_semaphore = asyncio.Semaphore(
            self._config.max_concurrent_fetches
        )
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

        async with self._fetch_semaphore:
            page = await self._fetch_uncached(
                requested_url,
                allowed=allowed,
                blocked=blocked,
            )
        await self._store_cached(requested_url, page)
        return page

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

    async def _fetch_uncached(
        self,
        requested_url: str,
        *,
        allowed: tuple[str, ...],
        blocked: tuple[str, ...],
    ) -> WebPage:
        current_url = requested_url
        visited: set[str] = set()
        redirects = 0

        while True:
            if current_url in visited:
                raise WebFetchError("web fetch redirect loop detected")
            visited.add(current_url)
            parsed = urlsplit(current_url)
            host = parsed.hostname
            if not host:  # pragma: no cover - normalize_http_url invariant
                raise InvalidWebUrlError("URL hostname must not be empty")
            _enforce_domain_policy(current_url, allowed=allowed, blocked=blocked)
            await validate_public_host(
                host,
                allow_fake_ip_proxy=self._config.allow_fake_ip_proxy,
                fake_ip_cidrs=self._config.fake_ip_cidrs,
            )

            response = await self._request(current_url)
            if response.status_code in _REDIRECT_STATUS_CODES:
                location = response.headers.get("location")
                if not location:
                    raise WebFetchError(
                        "web fetch redirect has no Location header",
                        status_code=response.status_code,
                    )
                redirect_url = normalize_http_url(
                    urljoin(current_url, location)
                )
                if not _same_safe_origin(current_url, redirect_url):
                    raise WebFetchError(
                        "cross-origin redirect requires an explicit caller request",
                        status_code=response.status_code,
                        redirect_url=redirect_url,
                    )
                redirects += 1
                if redirects > self._config.max_redirects:
                    raise WebFetchError(
                        "web fetch exceeded the redirect limit",
                        status_code=response.status_code,
                        redirect_url=redirect_url,
                    )
                current_url = redirect_url
                continue

            if not 200 <= response.status_code < 300:
                raise WebFetchError(
                    f"web fetch returned HTTP {response.status_code}",
                    status_code=response.status_code,
                )
            content_type = _media_type(response.headers.get("content-type"))
            html = _decode_content(
                response.content,
                response.headers.get("content-type"),
            )
            if content_type not in _HTML_MEDIA_TYPES and not _looks_like_html(html):
                raise WebFetchError(
                    f"web fetch content is not HTML: {content_type or 'unknown'}",
                    status_code=response.status_code,
                )
            return WebPage(
                requested_url=requested_url,
                url=current_url,
                status_code=response.status_code,
                content_type=content_type or "text/html",
                html=html,
                content_bytes=len(response.content),
            )

    async def _request(self, url: str) -> _ResponseSnapshot:
        client = await self._get_client()
        try:
            async with client.stream(
                "GET",
                url,
                timeout=self._config.fetch_timeout_seconds,
                follow_redirects=False,
            ) as response:
                headers = dict(response.headers)
                if response.status_code in _REDIRECT_STATUS_CODES or not (
                    200 <= response.status_code < 300
                ):
                    return _ResponseSnapshot(response.status_code, headers, b"")
                content = await _read_bounded_stream(
                    response,
                    max_bytes=self._config.max_response_bytes,
                )
                return _ResponseSnapshot(response.status_code, headers, content)
        except httpx2.HTTPError as error:
            raise WebFetchError(f"web fetch request failed: {url}") from error

    async def _get_client(self) -> httpx2.AsyncClient:
        async with self._client_lock:
            if self._client is None:
                self._client = httpx2.AsyncClient(
                    timeout=self._config.fetch_timeout_seconds,
                    follow_redirects=False,
                    max_redirects=0,
                    headers=_FETCH_HEADERS,
                )
                self._owns_client = True
            return self._client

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
    """Build the shared application service from existing Agent settings."""

    timeout = float(settings.agent_websearch_timeout_seconds)
    config = WebSearchServiceConfig(
        search_timeout_seconds=timeout,
        fetch_timeout_seconds=float(
            getattr(settings, "agent_websearch_fetch_timeout_seconds", 20.0)
        ),
        max_response_bytes=int(
            getattr(settings, "agent_websearch_max_response_bytes", 10 * 1024 * 1024)
        ),
        max_redirects=int(
            getattr(settings, "agent_websearch_max_redirects", 5)
        ),
        cache_ttl_seconds=float(
            getattr(settings, "agent_websearch_cache_ttl_seconds", 15 * 60)
        ),
        cache_max_bytes=int(
            getattr(settings, "agent_websearch_cache_max_bytes", 50 * 1024 * 1024)
        ),
        max_concurrent_fetches=int(
            getattr(settings, "agent_websearch_max_concurrent_fetches", 8)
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
    client: httpx2.AsyncClient | None = None
    if provider_name == "duckduckgo":
        client = httpx2.AsyncClient(
            timeout=timeout,
            follow_redirects=False,
            max_redirects=0,
            headers=_FETCH_HEADERS,
        )
        provider: WebSearchProvider = DuckDuckGoSearchProvider(
            base_url=settings.agent_websearch_duckduckgo_base_url,
            timeout_seconds=timeout,
            max_response_bytes=min(config.max_response_bytes, 1_000_000),
            client=client,
            resolver=_resolver_for_config(config),
        )
    else:
        provider = OfflineSearchProvider()
    return WebSearchService(
        provider,
        cleaner=cleaner,
        config=config,
        client=client,
        owns_client=client is not None,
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


def _resolver_for_config(
    config: WebSearchServiceConfig,
):
    async def _resolver(host: str) -> None:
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
    if not isinstance(value, int) or isinstance(value, bool) or not 1 <= value <= maximum:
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


def _same_safe_origin(left: str, right: str) -> bool:
    left_parts = urlsplit(left)
    right_parts = urlsplit(right)
    if left_parts.scheme not in {"http", "https"} or right_parts.scheme not in {
        "http",
        "https",
    }:
        return False
    if left_parts.scheme == "https" and right_parts.scheme == "http":
        return False
    if _effective_port(left_parts) != _effective_port(right_parts):
        return False
    left_host = (left_parts.hostname or "").casefold().removeprefix("www.")
    right_host = (right_parts.hostname or "").casefold().removeprefix("www.")
    return left_host == right_host


def _effective_port(value: SplitResult) -> int:
    if value.port is not None:
        return value.port
    return 443 if value.scheme == "https" else 80


async def _read_bounded_stream(
    response: httpx2.Response,
    *,
    max_bytes: int,
) -> bytes:
    header = response.headers.get("content-length")
    if header is not None:
        try:
            if int(header) > max_bytes:
                raise WebFetchError("web response exceeds the size limit")
        except ValueError:
            pass
    chunks: list[bytes] = []
    total = 0
    async for chunk in response.aiter_bytes():
        total += len(chunk)
        if total > max_bytes:
            raise WebFetchError("web response exceeds the size limit")
        chunks.append(chunk)
    return b"".join(chunks)


def _media_type(content_type: str | None) -> str:
    return (content_type or "").split(";", maxsplit=1)[0].strip().casefold()


def _decode_content(content: bytes, content_type: str | None) -> str:
    charset_match = _CHARSET_RE.search(content_type or "")
    encoding = charset_match.group(1) if charset_match else "utf-8"
    try:
        return content.decode(encoding, errors="replace")
    except LookupError:
        return content.decode("utf-8", errors="replace")


def _looks_like_html(value: str) -> bool:
    return bool(_TAG_RE.search(value[:8_192]))


def _extract_title(value: str) -> str:
    match = _TITLE_RE.search(value[:100_000])
    if match is None:
        return ""
    return html_module.unescape(
        " ".join(_TAG_RE.sub("", match.group("title")).split())
    )[:300]


__all__ = [
    "WebSearchService",
    "WebSearchServiceConfig",
    "build_web_search_service",
    "resolve_all_public_ips",
]
