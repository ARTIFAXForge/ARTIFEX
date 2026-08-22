"""Public, persistence-neutral models for the web search service."""

from __future__ import annotations

from dataclasses import dataclass
import ipaddress
from typing import Protocol
from urllib.parse import urlsplit

from artifex.cleaning.job_posting import JobCleaningResult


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
        status_code: int | None = None,
        redirect_url: str | None = None,
    ) -> None:
        super().__init__(message)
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


@dataclass(frozen=True, slots=True)
class SearchResponse:
    """Bounded result of a service search operation."""

    query: str
    results: tuple[SearchHit, ...]
    provider: str
    truncated: bool = False
    notice: str | None = None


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
    "CleanedWebPage",
    "InvalidWebUrlError",
    "ProviderSearchOutput",
    "SSRFBlockedError",
    "SearchHit",
    "SearchResponse",
    "WebFetchError",
    "WebPage",
    "WebPageCleaningError",
    "WebSearchError",
    "WebSearchProvider",
    "WebSearchUnavailableError",
]
