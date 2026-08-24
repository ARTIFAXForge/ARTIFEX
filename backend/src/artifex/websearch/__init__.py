"""Public web search service for code-level integrations."""

from artifex.websearch.fetcher import DnsOverHttpsResolver, WebPageFetcher
from artifex.websearch.models import (
    BrowserJsonPageRewrite,
    CleanedWebPage,
    InvalidWebUrlError,
    ObservedJsonResponse,
    ProviderSearchOutput,
    SSRFBlockedError,
    SearchHit,
    SearchResponse,
    WebCrawlRequest,
    WebFetchError,
    WebFetchRequest,
    WebFetchResponse,
    WebPage,
    WebPageCleaningError,
    WebSearchError,
    WebSearchProvider,
    WebSearchUnavailableError,
)
from artifex.websearch.providers import (
    DuckDuckGoSearchProvider,
    OfflineSearchProvider,
    OpenRouterWebSearchProvider,
)
from artifex.websearch.security import (
    DEFAULT_FAKE_IP_CIDRS,
    normalize_http_url,
    parse_fake_ip_cidrs,
    resolve_all_public_ips,
    validate_public_host,
)
from artifex.websearch.service import (
    WebSearchService,
    WebSearchServiceConfig,
    build_web_search_service,
)

__all__ = [
    "BrowserJsonPageRewrite",
    "CleanedWebPage",
    "DEFAULT_FAKE_IP_CIDRS",
    "DnsOverHttpsResolver",
    "DuckDuckGoSearchProvider",
    "InvalidWebUrlError",
    "OfflineSearchProvider",
    "ObservedJsonResponse",
    "OpenRouterWebSearchProvider",
    "ProviderSearchOutput",
    "SSRFBlockedError",
    "SearchHit",
    "SearchResponse",
    "WebFetchError",
    "WebCrawlRequest",
    "WebFetchRequest",
    "WebFetchResponse",
    "WebPage",
    "WebPageFetcher",
    "WebPageCleaningError",
    "WebSearchError",
    "WebSearchProvider",
    "WebSearchService",
    "WebSearchServiceConfig",
    "WebSearchUnavailableError",
    "build_web_search_service",
    "normalize_http_url",
    "parse_fake_ip_cidrs",
    "resolve_all_public_ips",
    "validate_public_host",
]
