"""Public web search service for code-level integrations."""

from artifex.websearch.models import (
    CleanedWebPage,
    InvalidWebUrlError,
    ProviderSearchOutput,
    SSRFBlockedError,
    SearchHit,
    SearchResponse,
    WebFetchError,
    WebPage,
    WebPageCleaningError,
    WebSearchError,
    WebSearchProvider,
    WebSearchUnavailableError,
)
from artifex.websearch.providers import DuckDuckGoSearchProvider, OfflineSearchProvider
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
    "CleanedWebPage",
    "DEFAULT_FAKE_IP_CIDRS",
    "DuckDuckGoSearchProvider",
    "InvalidWebUrlError",
    "OfflineSearchProvider",
    "ProviderSearchOutput",
    "SSRFBlockedError",
    "SearchHit",
    "SearchResponse",
    "WebFetchError",
    "WebPage",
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
