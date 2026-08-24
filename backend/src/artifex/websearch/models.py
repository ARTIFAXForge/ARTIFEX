"""Public, persistence-neutral models for the web search service."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
import ipaddress
import re
from typing import Literal, Protocol
from urllib.parse import urlsplit

from artifex.cleaning.job_posting import JobCleaningResult


_JSON_OBJECT_PATH_RE = re.compile(
    r"^\$\.[A-Za-z0-9_:-]+(?:\.[A-Za-z0-9_:-]+)*$"
)


class WebSearchError(RuntimeError):
    """Base class for bounded web-search and web-fetch failures."""


class WebSearchUnavailableError(WebSearchError):
    """Raised when a configured provider cannot serve a request."""


class InvalidWebUrlError(ValueError):
    """Raised when a URL is outside the service's HTTP(S) contract."""


class SSRFBlockedError(WebSearchError):
    """Raised when a hostname resolves to a non-public address."""


class WebFetchError(WebSearchError):
    """Raised when a page cannot be fetched safely."""

    def __init__(
        self,
        message: str,
        *,
        code: str = "WEB_FETCH_FAILED",
        retryable: bool = False,
        status_code: int | None = None,
        redirect_url: str | None = None,
    ) -> None:
        super().__init__(message)
        self.code = code
        self.retryable = retryable
        self.status_code = status_code
        self.redirect_url = redirect_url


class WebPageCleaningError(WebSearchError):
    """Raised when fetched page content has no usable cleaned representation."""


@dataclass(frozen=True, slots=True)
class SearchHit:
    """A bounded search result projection without page contents."""

    title: str
    url: str
    snippet: str
    source: str
    rank: int

    def __post_init__(self) -> None:
        if not 1 <= len(self.title) <= 300:
            raise ValueError("search result title must contain 1-300 characters")
        if not 1 <= len(self.snippet) <= 500:
            raise ValueError("search result snippet must contain 1-500 characters")
        if not 1 <= len(self.source) <= 100:
            raise ValueError("search result source must contain 1-100 characters")
        if not 1 <= self.rank:
            raise ValueError("search result rank must be positive")
        _validate_result_url(self.url)


@dataclass(frozen=True, slots=True)
class ProviderSearchOutput:
    """Provider output before service-level domain filtering and re-ranking."""

    results: tuple[SearchHit, ...]
    truncated: bool = False
    notice: str | None = None
    metadata: dict[str, object] = field(default_factory=dict)


@dataclass(frozen=True, slots=True)
class SearchResponse:
    """Bounded result of a service search operation."""

    query: str
    results: tuple[SearchHit, ...]
    provider: str
    truncated: bool = False
    notice: str | None = None
    metadata: dict[str, object] = field(default_factory=dict)


@dataclass(frozen=True, slots=True)
class WebFetchRequest:
    """Options for one uncached, source-observable page request."""

    url: str
    etag: str | None = None
    last_modified: str | None = None
    allow_cross_origin_redirects: bool = False
    allowed_ports: frozenset[int] | None = None
    max_redirects: int | None = None
    max_response_bytes: int | None = None
    total_timeout_seconds: float | None = None
    accepted_content_kinds: frozenset[Literal["html", "json", "xml", "text"]] = (
        frozenset({"html"})
    )

    def __post_init__(self) -> None:
        if self.max_redirects is not None and self.max_redirects < 0:
            raise ValueError("max_redirects must not be negative")
        if self.max_response_bytes is not None and self.max_response_bytes < 1:
            raise ValueError("max_response_bytes must be positive")
        if self.total_timeout_seconds is not None and self.total_timeout_seconds <= 0:
            raise ValueError("total_timeout_seconds must be positive")
        if self.allowed_ports is not None and not self.allowed_ports:
            raise ValueError("allowed_ports must not be empty")
        if not self.accepted_content_kinds:
            raise ValueError("accepted_content_kinds must not be empty")
        if not self.accepted_content_kinds <= {"html", "json", "xml", "text"}:
            raise ValueError("accepted_content_kinds contains an unsupported kind")


@dataclass(frozen=True, slots=True)
class BrowserJsonPageRewrite:
    """Rewrite one page-number field in a public page's JSON POST request."""

    request_path: str
    request_query: tuple[tuple[str, str], ...]
    body_page_path: str
    page_number: int

    def __post_init__(self) -> None:
        if (
            not self.request_path.startswith("/")
            or "?" in self.request_path
            or "#" in self.request_path
            or len(self.request_path) > 500
        ):
            raise ValueError("request_path must be an absolute path without query")
        if len(self.request_query) > 20 or any(
            not key.strip()
            or len(key) > 100
            or len(value) > 500
            for key, value in self.request_query
        ):
            raise ValueError("request_query contains an invalid key or value")
        if _JSON_OBJECT_PATH_RE.fullmatch(self.body_page_path) is None:
            raise ValueError("body_page_path must be a simple JSON object path")
        if self.page_number < 0:
            raise ValueError("page_number must not be negative")


@dataclass(frozen=True, slots=True)
class WebCrawlRequest:
    """Options for a Crawl4AI-backed, browser-rendered page crawl.

    Callers provide only declarative timing and rendering hints. Arbitrary
    JavaScript, cookies, credentials, proxies, and persistent browser profiles
    are intentionally outside this contract.
    """

    url: str
    render_javascript: bool = False
    wait_for_selector: str | None = None
    wait_for_min_text_chars: int | None = None
    discover_json_endpoints: bool = False
    capture_json_responses: bool = False
    browser_json_page_rewrite: BrowserJsonPageRewrite | None = None
    check_robots_txt: bool = True
    allowed_ports: frozenset[int] = frozenset({80, 443})
    max_response_bytes: int | None = None
    total_timeout_seconds: float | None = None

    def __post_init__(self) -> None:
        if self.wait_for_selector is not None and not self.wait_for_selector.strip():
            raise ValueError("wait_for_selector must not be blank")
        if self.wait_for_min_text_chars is not None and not (
            1 <= self.wait_for_min_text_chars <= 100_000
        ):
            raise ValueError("wait_for_min_text_chars must be between 1 and 100000")
        if not self.allowed_ports:
            raise ValueError("allowed_ports must not be empty")
        if self.max_response_bytes is not None and self.max_response_bytes < 1:
            raise ValueError("max_response_bytes must be positive")
        if self.total_timeout_seconds is not None and self.total_timeout_seconds <= 0:
            raise ValueError("total_timeout_seconds must be positive")


@dataclass(frozen=True, slots=True)
class WebFetchResponse:
    """Bounded raw response shared by WebSearch and source-status checks."""

    requested_url: str
    final_url: str
    fetched_at: datetime
    status_code: int
    content_type: str | None
    headers: dict[str, str]
    content: bytes
    content_digest: str
    etag: str | None
    last_modified: str | None
    redirect_chain: tuple[str, ...]
    outcome: Literal["success", "not_modified", "http_state"]
    observed_json_endpoints: tuple[str, ...] = ()
    observed_json_responses: tuple[ObservedJsonResponse, ...] = ()


@dataclass(frozen=True, slots=True)
class ObservedJsonResponse:
    """Bounded public JSON captured while a browser renders a page.

    Request headers, cookies, and signed query parameters are deliberately not
    retained. A bounded, sanitized JSON request body may be kept in memory so a
    caller can infer a public endpoint's page-number field without persisting
    credentials. The response body also exists only on the in-memory result.
    """

    url: str
    request_method: Literal["GET", "POST"]
    status_code: int
    content_type: str
    content: bytes
    content_digest: str
    request_json: dict[str, object] | None = None


@dataclass(frozen=True, slots=True)
class WebPage:
    """A bounded HTML response returned by :meth:`WebSearchService.fetch_html`."""

    requested_url: str
    url: str
    status_code: int
    content_type: str
    html: str
    content_bytes: int
    cached: bool = False


@dataclass(frozen=True, slots=True)
class CleanedWebPage:
    """Fetched page together with the repository's deterministic clean result."""

    page: WebPage
    cleaned: JobCleaningResult


class WebSearchProvider(Protocol):
    """Pluggable metadata search source used by :class:`WebSearchService`."""

    name: str

    async def search(
        self,
        *,
        query: str,
        max_results: int,
    ) -> ProviderSearchOutput:
        """Return bounded metadata without fetching result pages."""
        ...


def _validate_result_url(value: str) -> None:
    if len(value) > 2_048:
        raise InvalidWebUrlError("result URL exceeds 2048 characters")
    parsed = urlsplit(value.strip())
    if parsed.scheme not in ("http", "https") or not parsed.hostname:
        raise InvalidWebUrlError("result URL must be an absolute HTTP(S) URL")
    if parsed.username is not None or parsed.password is not None:
        raise InvalidWebUrlError("result URL must not embed credentials")
    try:
        address = ipaddress.ip_address(parsed.hostname)
    except ValueError:
        return
    if (
        address.is_loopback
        or address.is_private
        or address.is_link_local
        or address.is_multicast
        or address.is_reserved
        or address.is_unspecified
    ):
        raise InvalidWebUrlError("result URL must not target a non-public address")


__all__ = [
    "BrowserJsonPageRewrite",
    "CleanedWebPage",
    "InvalidWebUrlError",
    "ObservedJsonResponse",
    "ProviderSearchOutput",
    "SSRFBlockedError",
    "SearchHit",
    "SearchResponse",
    "WebFetchRequest",
    "WebFetchResponse",
    "WebFetchError",
    "WebCrawlRequest",
    "WebPage",
    "WebPageCleaningError",
    "WebSearchError",
    "WebSearchProvider",
    "WebSearchUnavailableError",
]
