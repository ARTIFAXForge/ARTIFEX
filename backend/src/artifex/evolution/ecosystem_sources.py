"""Bounded public-source adapters for global ecosystem trend discovery."""

from __future__ import annotations

import asyncio
from collections.abc import Iterable
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from email.utils import parsedate_to_datetime
import json
import re
from time import perf_counter
from typing import Protocol
from urllib.parse import quote, urlencode, urlsplit
from xml.etree import ElementTree

from bs4 import BeautifulSoup

from artifex.evolution.ecosystem_schema import (
    EcosystemEvidence,
    EcosystemSourceType,
    SourceCollectionResult,
)
from artifex.websearch import WebSearchService
from artifex.websearch.models import WebFetchRequest


_USER_AGENT = "ARTIFEX-EcosystemTrend/1.0"
_NUMBER_RE = re.compile(r"([0-9][0-9,.]*)([kKmM]?)")
_GITHUB_REPOSITORY_RE = re.compile(r"^/([^/]+)/([^/]+?)/?$")
_GITEE_CAPTCHA_MARKERS = ("BIOC_OPTIONS", "安全验证码", "sec-captcha-waf")
_CSDN_ARTICLE_ID_RE = re.compile(r"/article/details/([0-9]+)")
_ATOM_NAMESPACE = "{http://www.w3.org/2005/Atom}"

DEFAULT_HOMEBREW_API_BASE_URL = (
    "https://mirrors.tuna.tsinghua.edu.cn/homebrew-bottles/api"
)
DEFAULT_HOMEBREW_FALLBACK_API_BASE_URLS = (
    "https://mirrors.nju.edu.cn/homebrew-bottles/api",
    "https://mirrors.aliyun.com/homebrew/homebrew-bottles/api",
    "https://mirrors.cloud.tencent.com/homebrew-bottles/api",
)


@dataclass(frozen=True, slots=True)
class SourceHttpResponse:
    url: str
    status_code: int
    content_type: str
    body: bytes
    fetched_at: datetime
    from_cache: bool = False

    @property
    def text(self) -> str:
        return self.body.decode("utf-8", errors="replace")


class EcosystemSourceFetcher(Protocol):
    async def get(
        self,
        url: str,
        *,
        source_type: EcosystemSourceType,
        cache_ttl_seconds: float,
    ) -> SourceHttpResponse: ...


class EcosystemSourceAdapter(Protocol):
    source_type: EcosystemSourceType

    async def collect(
        self,
        fetcher: EcosystemSourceFetcher,
        *,
        now: datetime,
        max_items: int,
    ) -> SourceCollectionResult: ...


class WebSearchEcosystemFetcher:
    """Reuse ARTIFEX's SSRF-safe fetch layer for fixed public endpoints."""

    def __init__(self, service: WebSearchService) -> None:
        self._service = service

    async def get(
        self,
        url: str,
        *,
        source_type: EcosystemSourceType,
        cache_ttl_seconds: float,
    ) -> SourceHttpResponse:
        del source_type, cache_ttl_seconds
        response = await self._service.fetch_page(
            WebFetchRequest(
                url=url,
                accepted_content_kinds=frozenset({"html", "json", "xml", "text"}),
                max_response_bytes=2_000_000,
                total_timeout_seconds=20,
            )
        )
        if not 200 <= response.status_code < 300:
            raise RuntimeError(f"source request returned HTTP {response.status_code}")
        return SourceHttpResponse(
            url=response.final_url,
            status_code=response.status_code,
            content_type=response.content_type or "application/octet-stream",
            body=response.content,
            fetched_at=response.fetched_at,
        )


class JuejinTrendingSource:
    """Fetch Juejin's public, category-specific developer article rankings."""

    source_type: EcosystemSourceType = "juejin"
    _CATEGORIES = (
        ("ai", "6809637773935378440"),
        ("backend", "6809637769959178254"),
        ("frontend", "6809637767543259144"),
    )

    async def collect(
        self,
        fetcher: EcosystemSourceFetcher,
        *,
        now: datetime,
        max_items: int,
    ) -> SourceCollectionResult:
        async def one(
            category: str,
            category_id: str,
        ) -> tuple[SourceHttpResponse, tuple[EcosystemEvidence, ...]]:
            response = await fetcher.get(
                "https://api.juejin.cn/content_api/v1/content/article_rank?"
                + urlencode({"category_id": category_id, "type": "hot"}),
                source_type=self.source_type,
                cache_ttl_seconds=1800,
            )
            return response, _parse_juejin(
                response.text,
                now=now,
                category=category,
                max_items=max_items,
            )

        return await _collect_parallel(
            self.source_type,
            (one(category, category_id) for category, category_id in self._CATEGORIES),
        )


class CsdnCommunitySource:
    """Read rendered CSDN article cards without depending on its WAF-gated API."""

    source_type: EcosystemSourceType = "csdn"
    _CATEGORIES = ("ai", "cloud-native")

    async def collect(
        self,
        fetcher: EcosystemSourceFetcher,
        *,
        now: datetime,
        max_items: int,
    ) -> SourceCollectionResult:
        async def one(
            category: str,
        ) -> tuple[SourceHttpResponse, tuple[EcosystemEvidence, ...]]:
            response = await fetcher.get(
                f"https://blog.csdn.net/nav/{category}",
                source_type=self.source_type,
                cache_ttl_seconds=1800,
            )
            return response, _parse_csdn(
                response.text,
                now=now,
                category=category,
                max_items=max_items,
            )

        return await _collect_parallel(
            self.source_type,
            (one(category) for category in self._CATEGORIES),
        )


class CnblogsCommunitySource:
    """Use the official CNBlogs home-page Atom feed, despite its RSS URL."""

    source_type: EcosystemSourceType = "cnblogs"

    async def collect(
        self,
        fetcher: EcosystemSourceFetcher,
        *,
        now: datetime,
        max_items: int,
    ) -> SourceCollectionResult:
        started = perf_counter()
        try:
            response = await fetcher.get(
                "https://feed.cnblogs.com/blog/sitehome/rss",
                source_type=self.source_type,
                cache_ttl_seconds=900,
            )
            values = _parse_cnblogs(response.text, now=now, max_items=max_items)
            return SourceCollectionResult(
                source_type=self.source_type,
                status="succeeded" if values else "degraded",
                evidence=values,
                request_count=1,
                cache_hit_count=int(response.from_cache),
                duration_ms=(perf_counter() - started) * 1000,
                notice=None if values else "CNBlogs returned no usable Atom entries",
            )
        except Exception as error:
            return _failed_result(self.source_type, started, error, request_count=1)


class V2exCommunitySource:
    """Fetch only technical nodes so general lifestyle hot topics stay excluded."""

    source_type: EcosystemSourceType = "v2ex"
    _NODES = ("programmer", "openai", "python", "cloud")

    async def collect(
        self,
        fetcher: EcosystemSourceFetcher,
        *,
        now: datetime,
        max_items: int,
    ) -> SourceCollectionResult:
        async def one(
            node: str,
        ) -> tuple[SourceHttpResponse, tuple[EcosystemEvidence, ...]]:
            response = await fetcher.get(
                "https://www.v2ex.com/api/topics/show.json?"
                + urlencode({"node_name": node}),
                source_type=self.source_type,
                cache_ttl_seconds=900,
            )
            return response, _parse_v2ex(
                response.text,
                now=now,
                node=node,
                max_items=max_items,
            )

        return await _collect_parallel(
            self.source_type,
            (one(node) for node in self._NODES),
        )


class HomebrewAnalyticsSource:
    """Read public 30-day Homebrew install counts through a configurable mirror."""

    source_type: EcosystemSourceType = "homebrew"

    def __init__(
        self,
        *,
        api_base_url: str = DEFAULT_HOMEBREW_API_BASE_URL,
        fallback_api_base_urls: Iterable[str] = DEFAULT_HOMEBREW_FALLBACK_API_BASE_URLS,
    ) -> None:
        self.api_base_url = api_base_url.rstrip("/")
        self.fallback_api_base_urls = tuple(
            value
            for value in dict.fromkeys(
                item.strip().rstrip("/")
                for item in fallback_api_base_urls
                if item.strip()
            )
            if value != self.api_base_url
        )

    async def collect(
        self,
        fetcher: EcosystemSourceFetcher,
        *,
        now: datetime,
        max_items: int,
    ) -> SourceCollectionResult:
        started = perf_counter()
        request_count = 0
        cache_hits = 0
        last_error: Exception | None = None
        for base_url in (self.api_base_url, *self.fallback_api_base_urls):
            request_count += 1
            try:
                response = await fetcher.get(
                    f"{base_url}/analytics/install/30d.json",
                    source_type=self.source_type,
                    cache_ttl_seconds=21_600,
                )
                cache_hits += int(response.from_cache)
                values = _parse_homebrew(
                    response.text,
                    now=now,
                    api_base_url=base_url,
                    max_items=max_items,
                )
                if not values:
                    last_error = ValueError(
                        "Homebrew analytics returned no usable formula install counts"
                    )
                    continue
                return SourceCollectionResult(
                    source_type=self.source_type,
                    status="succeeded",
                    evidence=values,
                    request_count=request_count,
                    cache_hit_count=cache_hits,
                    duration_ms=(perf_counter() - started) * 1000,
                    notice=(
                        f"Primary Homebrew mirror unavailable; used {base_url}"
                        if base_url != self.api_base_url
                        else None
                    ),
                )
            except Exception as error:
                last_error = error
        return _failed_result(
            self.source_type,
            started,
            last_error or RuntimeError("no Homebrew mirrors configured"),
            request_count=request_count,
            cache_hit_count=cache_hits,
        )


class GitHubTrendingSource:
    source_type: EcosystemSourceType = "github"

    async def collect(
        self,
        fetcher: EcosystemSourceFetcher,
        *,
        now: datetime,
        max_items: int,
    ) -> SourceCollectionResult:
        async def one(
            window: str,
        ) -> tuple[SourceHttpResponse, tuple[EcosystemEvidence, ...]]:
            response = await fetcher.get(
                f"https://github.com/trending?since={window}",
                source_type=self.source_type,
                cache_ttl_seconds=3600,
            )
            return response, _parse_github_trending(
                response.text,
                now=now,
                window=window,
                max_items=max_items,
            )

        return await _collect_parallel(
            self.source_type, (one(value) for value in ("daily", "weekly", "monthly"))
        )


class GiteeTrendingSource:
    """Best-effort regional signal; WAF challenges are reported, never parsed."""

    source_type: EcosystemSourceType = "gitee"

    async def collect(
        self,
        fetcher: EcosystemSourceFetcher,
        *,
        now: datetime,
        max_items: int,
    ) -> SourceCollectionResult:
        started = perf_counter()
        try:
            response = await fetcher.get(
                "https://gitee.com/explore/all",
                source_type=self.source_type,
                cache_ttl_seconds=3600,
            )
            if any(marker in response.text for marker in _GITEE_CAPTCHA_MARKERS):
                return SourceCollectionResult(
                    source_type=self.source_type,
                    status="degraded",
                    request_count=1,
                    cache_hit_count=int(response.from_cache),
                    duration_ms=(perf_counter() - started) * 1000,
                    notice="Gitee WAF challenge returned instead of a public trend page",
                )
            values = _parse_gitee_trending(response.text, now=now, max_items=max_items)
            return SourceCollectionResult(
                source_type=self.source_type,
                status="succeeded" if values else "degraded",
                evidence=values,
                request_count=1,
                cache_hit_count=int(response.from_cache),
                duration_ms=(perf_counter() - started) * 1000,
                notice=None
                if values
                else "Gitee trend page contained no parseable repositories",
            )
        except Exception as error:
            return _failed_result(self.source_type, started, error, request_count=1)


class HuggingFaceTrendingSource:
    source_type: EcosystemSourceType = "huggingface"

    async def collect(
        self,
        fetcher: EcosystemSourceFetcher,
        *,
        now: datetime,
        max_items: int,
    ) -> SourceCollectionResult:
        async def one(
            kind: str,
        ) -> tuple[SourceHttpResponse, tuple[EcosystemEvidence, ...]]:
            response = await fetcher.get(
                f"https://huggingface.co/api/{kind}?sort=trendingScore&limit={max_items}",
                source_type=self.source_type,
                cache_ttl_seconds=1800,
            )
            return response, _parse_huggingface(
                response.text,
                now=now,
                kind=kind,
                max_items=max_items,
            )

        return await _collect_parallel(self.source_type, (one("models"), one("spaces")))


class HackerNewsSource:
    source_type: EcosystemSourceType = "hackernews"

    async def collect(
        self,
        fetcher: EcosystemSourceFetcher,
        *,
        now: datetime,
        max_items: int,
    ) -> SourceCollectionResult:
        started = perf_counter()
        request_count = 0
        cache_hits = 0
        try:
            feed_responses = await asyncio.gather(
                *(
                    fetcher.get(
                        f"https://hacker-news.firebaseio.com/v0/{feed}.json",
                        source_type=self.source_type,
                        cache_ttl_seconds=900,
                    )
                    for feed in ("showstories", "topstories")
                )
            )
            request_count += len(feed_responses)
            cache_hits += sum(item.from_cache for item in feed_responses)
            feeds = tuple(_json_list(response.text) for response in feed_responses)
            item_ids: list[int] = []
            # ``max_items`` is a source-wide bound, not a per-feed multiplier.
            # Interleave Show HN and top stories so one feed cannot monopolize
            # the budget.  This cuts Top-30 cold calls from ~60 to at most 32.
            for index in range(max_items):
                for feed in feeds:
                    if len(item_ids) >= max_items:
                        break
                    if index >= len(feed):
                        continue
                    value = feed[index]
                    if isinstance(value, int) and value not in item_ids:
                        item_ids.append(value)
            item_responses = await asyncio.gather(
                *(
                    fetcher.get(
                        f"https://hacker-news.firebaseio.com/v0/item/{item_id}.json",
                        source_type=self.source_type,
                        cache_ttl_seconds=900,
                    )
                    for item_id in item_ids
                )
            )
            request_count += len(item_responses)
            cache_hits += sum(item.from_cache for item in item_responses)
            values = tuple(
                item
                for rank, response in enumerate(item_responses, start=1)
                if (
                    item := _parse_hackernews_item(
                        response.text,
                        now=now,
                        rank=rank,
                    )
                )
                is not None
            )
            return SourceCollectionResult(
                source_type=self.source_type,
                status="succeeded" if values else "degraded",
                evidence=values,
                request_count=request_count,
                cache_hit_count=cache_hits,
                duration_ms=(perf_counter() - started) * 1000,
                notice=None if values else "Hacker News returned no usable stories",
            )
        except Exception as error:
            return _failed_result(
                self.source_type,
                started,
                error,
                request_count=max(1, request_count),
                cache_hit_count=cache_hits,
            )


class StackOverflowSource:
    source_type: EcosystemSourceType = "stackoverflow"

    async def collect(
        self,
        fetcher: EcosystemSourceFetcher,
        *,
        now: datetime,
        max_items: int,
    ) -> SourceCollectionResult:
        started = perf_counter()
        try:
            # Stack Exchange can return a mandatory ``backoff`` after a call.
            # One quarterly request is sufficient because every question has
            # its own publication time and the trend engine applies the 7/30/90
            # day windows itself.  Three parallel calls caused a real 502
            # throttle response during evaluation.
            days = 90
            boundary = _hour_boundary(now)
            query = urlencode(
                {
                    "site": "stackoverflow",
                    "sort": "votes",
                    "order": "desc",
                    "pagesize": min(100, max_items),
                    "fromdate": int((boundary - timedelta(days=days)).timestamp()),
                    "todate": int(boundary.timestamp()),
                }
            )
            response = await fetcher.get(
                f"https://api.stackexchange.com/2.3/questions?{query}",
                source_type=self.source_type,
                cache_ttl_seconds=1800,
            )
            values = _parse_stackoverflow(
                response.text,
                now=now,
                window=_window_for_days(days),
                max_items=max_items,
            )
            return SourceCollectionResult(
                source_type=self.source_type,
                status="succeeded" if values else "degraded",
                evidence=values,
                request_count=1,
                cache_hit_count=int(response.from_cache),
                duration_ms=(perf_counter() - started) * 1000,
                notice=None
                if values
                else "Stack Overflow returned no usable questions",
            )
        except Exception as error:
            return _failed_result(self.source_type, started, error, request_count=1)


class DevToSource:
    source_type: EcosystemSourceType = "devto"

    async def collect(
        self,
        fetcher: EcosystemSourceFetcher,
        *,
        now: datetime,
        max_items: int,
    ) -> SourceCollectionResult:
        async def one(
            days: int,
        ) -> tuple[SourceHttpResponse, tuple[EcosystemEvidence, ...]]:
            response = await fetcher.get(
                f"https://dev.to/api/articles?top={days}&per_page={min(100, max_items)}",
                source_type=self.source_type,
                cache_ttl_seconds=1800,
            )
            return response, _parse_devto(
                response.text,
                now=now,
                window=_window_for_days(days),
                max_items=max_items,
            )

        return await _collect_parallel(
            self.source_type,
            (one(value) for value in (7, 30, 90)),
        )


class GitLabProjectsSource:
    source_type: EcosystemSourceType = "gitlab"

    async def collect(
        self,
        fetcher: EcosystemSourceFetcher,
        *,
        now: datetime,
        max_items: int,
    ) -> SourceCollectionResult:
        boundary = _hour_boundary(now)

        async def one(
            days: int,
        ) -> tuple[SourceHttpResponse, tuple[EcosystemEvidence, ...]]:
            query = urlencode(
                {
                    "order_by": "star_count",
                    "sort": "desc",
                    "simple": "true",
                    "per_page": min(100, max_items),
                    "last_activity_after": (boundary - timedelta(days=days))
                    .astimezone(UTC)
                    .isoformat()
                    .replace("+00:00", "Z"),
                }
            )
            response = await fetcher.get(
                f"https://gitlab.com/api/v4/projects?{query}",
                source_type=self.source_type,
                cache_ttl_seconds=1800,
            )
            return response, _parse_gitlab(
                response.text,
                now=now,
                window=_window_for_days(days),
                max_items=max_items,
            )

        return await _collect_parallel(
            self.source_type,
            (one(value) for value in (7, 30, 90)),
        )


class LobstersSource:
    source_type: EcosystemSourceType = "lobsters"

    async def collect(
        self,
        fetcher: EcosystemSourceFetcher,
        *,
        now: datetime,
        max_items: int,
    ) -> SourceCollectionResult:
        async def one(
            feed: str,
        ) -> tuple[SourceHttpResponse, tuple[EcosystemEvidence, ...]]:
            response = await fetcher.get(
                f"https://lobste.rs/{feed}.json",
                source_type=self.source_type,
                cache_ttl_seconds=900,
            )
            return response, _parse_lobsters(
                response.text,
                now=now,
                max_items=max_items,
            )

        return await _collect_parallel(
            self.source_type, (one("hottest"), one("newest"))
        )


class NpmSource:
    source_type: EcosystemSourceType = "npm"
    _QUERIES = (
        "keywords:ai",
        "keywords:devtools",
        "keywords:database",
        "keywords:infrastructure",
        "keywords:security",
    )

    async def collect(
        self,
        fetcher: EcosystemSourceFetcher,
        *,
        now: datetime,
        max_items: int,
    ) -> SourceCollectionResult:
        async def one(
            query: str,
        ) -> tuple[SourceHttpResponse, tuple[EcosystemEvidence, ...]]:
            response = await fetcher.get(
                "https://registry.npmjs.org/-/v1/search?"
                + urlencode({"text": query, "size": min(50, max_items)}),
                source_type=self.source_type,
                cache_ttl_seconds=3600,
            )
            return response, _parse_npm(
                response.text,
                now=now,
                query=query,
                max_items=max_items,
            )

        return await _collect_parallel(
            self.source_type,
            (one(value) for value in self._QUERIES),
        )


class CratesSource:
    source_type: EcosystemSourceType = "crates"

    async def collect(
        self,
        fetcher: EcosystemSourceFetcher,
        *,
        now: datetime,
        max_items: int,
    ) -> SourceCollectionResult:
        started = perf_counter()
        try:
            response = await fetcher.get(
                "https://crates.io/api/v1/crates?"
                + urlencode(
                    {
                        "page": 1,
                        "per_page": min(100, max_items),
                        "sort": "recent-downloads",
                    }
                ),
                source_type=self.source_type,
                cache_ttl_seconds=3600,
            )
            values = _parse_crates(response.text, now=now, max_items=max_items)
            return SourceCollectionResult(
                source_type=self.source_type,
                status="succeeded" if values else "degraded",
                evidence=values,
                request_count=1,
                cache_hit_count=int(response.from_cache),
                duration_ms=(perf_counter() - started) * 1000,
                notice=None if values else "crates.io returned no usable packages",
            )
        except Exception as error:
            return _failed_result(self.source_type, started, error, request_count=1)


class PyPiSource:
    """Experimental novelty feed; releases alone are weak adoption evidence."""

    source_type: EcosystemSourceType = "pypi"

    async def collect(
        self,
        fetcher: EcosystemSourceFetcher,
        *,
        now: datetime,
        max_items: int,
    ) -> SourceCollectionResult:
        started = perf_counter()
        try:
            response = await fetcher.get(
                "https://pypi.org/rss/updates.xml",
                source_type=self.source_type,
                cache_ttl_seconds=900,
            )
            values = _parse_pypi(response.text, now=now, max_items=max_items)
            return SourceCollectionResult(
                source_type=self.source_type,
                status="succeeded" if values else "degraded",
                evidence=values,
                request_count=1,
                cache_hit_count=int(response.from_cache),
                duration_ms=(perf_counter() - started) * 1000,
                notice="Release novelty only; down-weighted until independent adoption evidence exists",
            )
        except Exception as error:
            return _failed_result(self.source_type, started, error, request_count=1)


class RedditSource:
    source_type: EcosystemSourceType = "reddit"
    _SUBREDDITS = ("programming", "devops", "MachineLearning", "dataengineering")

    async def collect(
        self,
        fetcher: EcosystemSourceFetcher,
        *,
        now: datetime,
        max_items: int,
    ) -> SourceCollectionResult:
        async def one(
            name: str,
        ) -> tuple[SourceHttpResponse, tuple[EcosystemEvidence, ...]]:
            response = await fetcher.get(
                f"https://www.reddit.com/r/{name}/top.json?t=month&limit={min(100, max_items)}",
                source_type=self.source_type,
                cache_ttl_seconds=1800,
            )
            return response, _parse_reddit(
                response.text,
                now=now,
                subreddit=name,
                max_items=max_items,
            )

        return await _collect_parallel(
            self.source_type,
            (one(value) for value in self._SUBREDDITS),
        )


DEFAULT_SOURCE_ADAPTERS: tuple[EcosystemSourceAdapter, ...] = (
    JuejinTrendingSource(),
    CsdnCommunitySource(),
    CnblogsCommunitySource(),
    V2exCommunitySource(),
    HomebrewAnalyticsSource(),
)

# The original overseas sources remain fully supported, but China deployments
# must opt into them explicitly rather than waiting for unreachable networks.
INTERNATIONAL_SOURCE_ADAPTERS: tuple[EcosystemSourceAdapter, ...] = (
    GitHubTrendingSource(),
    HuggingFaceTrendingSource(),
    HackerNewsSource(),
    StackOverflowSource(),
    DevToSource(),
    GitLabProjectsSource(),
    LobstersSource(),
    NpmSource(),
    CratesSource(),
)

# Evaluated but excluded from the default production scan: Gitee can return a
# WAF challenge, Reddit often blocks anonymous JSON access, and PyPI's update
# feed measures release novelty rather than adoption.  Keeping these adapters
# runnable makes the source decision reproducible without weakening defaults.
EXPERIMENTAL_SOURCE_ADAPTERS: tuple[EcosystemSourceAdapter, ...] = (
    GiteeTrendingSource(),
    RedditSource(),
    PyPiSource(),
)
ALL_SOURCE_ADAPTERS: tuple[EcosystemSourceAdapter, ...] = (
    *DEFAULT_SOURCE_ADAPTERS,
    *INTERNATIONAL_SOURCE_ADAPTERS,
    *EXPERIMENTAL_SOURCE_ADAPTERS,
)
SOURCE_ADAPTERS_BY_TYPE: dict[EcosystemSourceType, EcosystemSourceAdapter] = {
    item.source_type: item for item in ALL_SOURCE_ADAPTERS
}
SUPPORTED_SOURCE_TYPES: tuple[EcosystemSourceType, ...] = tuple(
    sorted(SOURCE_ADAPTERS_BY_TYPE)
)


def resolve_source_adapters(
    source_types: str | Iterable[str],
    *,
    homebrew_api_base_url: str | None = None,
    homebrew_fallback_api_base_urls: Iterable[str] | None = None,
) -> tuple[EcosystemSourceAdapter, ...]:
    """Resolve a CSV/env value to one bounded adapter per configured source."""
    raw_values = (
        source_types.split(",") if isinstance(source_types, str) else source_types
    )
    requested = tuple(
        dict.fromkeys(value.strip().casefold() for value in raw_values if value.strip())
    )
    if not requested:
        raise ValueError("ecosystem trend sources must not be empty")
    unknown = sorted(set(requested) - set(SOURCE_ADAPTERS_BY_TYPE))
    if unknown:
        supported = ", ".join(SUPPORTED_SOURCE_TYPES)
        raise ValueError(
            f"unsupported ecosystem trend sources: {', '.join(unknown)}; "
            f"supported: {supported}"
        )
    return tuple(
        (
            HomebrewAnalyticsSource(
                api_base_url=homebrew_api_base_url,
                fallback_api_base_urls=(
                    homebrew_fallback_api_base_urls
                    if homebrew_fallback_api_base_urls is not None
                    else DEFAULT_HOMEBREW_FALLBACK_API_BASE_URLS
                ),
            )
            if value == "homebrew" and homebrew_api_base_url is not None
            else SOURCE_ADAPTERS_BY_TYPE[value]  # type: ignore[index]
        )
        for value in requested
    )


async def collect_ecosystem_sources(
    fetcher: EcosystemSourceFetcher,
    *,
    now: datetime,
    adapters: Iterable[EcosystemSourceAdapter] = DEFAULT_SOURCE_ADAPTERS,
    max_items_per_request: int = 30,
    source_concurrency: int = 4,
) -> tuple[SourceCollectionResult, ...]:
    if now.tzinfo is None:
        raise ValueError("ecosystem collection time must be timezone-aware")
    if max_items_per_request < 1 or source_concurrency < 1:
        raise ValueError("ecosystem collection bounds must be positive")
    semaphore = asyncio.Semaphore(source_concurrency)

    async def collect(adapter: EcosystemSourceAdapter) -> SourceCollectionResult:
        async with semaphore:
            return await adapter.collect(
                fetcher,
                now=now,
                max_items=max_items_per_request,
            )

    values = await asyncio.gather(*(collect(item) for item in adapters))
    return tuple(sorted(values, key=lambda item: item.source_type))


async def _collect_parallel(
    source_type: EcosystemSourceType,
    awaitables: Iterable[object],
) -> SourceCollectionResult:
    started = perf_counter()
    requests = tuple(awaitables)
    try:
        responses = await asyncio.gather(*requests)  # type: ignore[arg-type]
        evidence = tuple(
            _unique_evidence(item for _, values in responses for item in values)
        )
        return SourceCollectionResult(
            source_type=source_type,
            status="succeeded" if evidence else "degraded",
            evidence=evidence,
            request_count=len(responses),
            cache_hit_count=sum(response.from_cache for response, _ in responses),
            duration_ms=(perf_counter() - started) * 1000,
            notice=None if evidence else "source returned no usable evidence",
        )
    except Exception as error:
        return _failed_result(
            source_type,
            started,
            error,
            request_count=max(1, len(requests)),
        )


def _parse_juejin(
    body: str,
    *,
    now: datetime,
    category: str,
    max_items: int,
) -> tuple[EcosystemEvidence, ...]:
    root = _json_object(body)
    if root.get("err_no") != 0:
        raise ValueError(
            f"Juejin trend endpoint rejected the request: {root.get('err_msg')}"
        )
    items = root.get("data")
    if not isinstance(items, list):
        raise ValueError("Juejin trend response must contain an article array")
    values: list[EcosystemEvidence] = []
    for rank, item in enumerate(items[:max_items], start=1):
        if not isinstance(item, dict):
            continue
        content = item.get("content")
        if not isinstance(content, dict):
            continue
        article_id = str(content.get("content_id") or "").strip()
        title = str(content.get("title") or "").strip()
        if not article_id or not title:
            continue
        counters = item.get("content_counter")
        if not isinstance(counters, dict):
            counters = {}
        summary = str(content.get("brief") or "").strip()
        values.append(
            EcosystemEvidence(
                source_type="juejin",
                source_role="practitioner_adoption",
                source_item_id=article_id,
                url=f"https://juejin.cn/post/{quote(article_id)}",
                title=title,
                raw_text="; ".join(value for value in (title, summary) if value),
                published_at=_epoch_datetime(content.get("ctime"))
                if content.get("ctime")
                else None,
                collected_at=now,
                time_window="weekly",
                rank=rank,
                metrics={
                    "views": _number(counters.get("view")),
                    "likes": _number(counters.get("like")),
                    "collections": _number(counters.get("collect")),
                    "comments": _number(counters.get("comment_count")),
                    "hot_rank_score": _number(counters.get("hot_rank")),
                },
                canonical_entity=f"juejin-article-{article_id}",
                entity_type="article",
                tags=(category,),
                language="zh",
                source_weight=0.78,
            )
        )
    return tuple(values)


def _parse_csdn(
    body: str,
    *,
    now: datetime,
    category: str,
    max_items: int,
) -> tuple[EcosystemEvidence, ...]:
    soup = BeautifulSoup(body, "html.parser")
    values: list[EcosystemEvidence] = []
    seen: set[str] = set()
    for anchor in soup.select('a.article-title[href*="/article/details/"]'):
        url = str(anchor.get("href", "")).strip()
        parsed = urlsplit(url)
        match = _CSDN_ARTICLE_ID_RE.search(parsed.path)
        title = _text(anchor)
        if (
            parsed.scheme not in {"http", "https"}
            or parsed.hostname != "blog.csdn.net"
            or match is None
            or not title
            or match.group(1) in seen
        ):
            continue
        article_id = match.group(1)
        seen.add(article_id)
        card = anchor.find_parent("div", class_="artivle-item-left")
        summary = _text(card.select_one("a.article-desc")) if card else ""
        values.append(
            EcosystemEvidence(
                source_type="csdn",
                source_role="practitioner_adoption",
                source_item_id=article_id,
                url=url,
                title=title,
                raw_text="; ".join(value for value in (title, summary[:1200]) if value),
                published_at=None,
                collected_at=now,
                time_window="weekly",
                rank=len(values) + 1,
                metrics={},
                canonical_entity=f"csdn-article-{article_id}",
                entity_type="article",
                tags=(category,),
                language="zh",
                source_weight=0.70,
            )
        )
        if len(values) >= max_items:
            break
    return tuple(values)


def _parse_cnblogs(
    body: str,
    *,
    now: datetime,
    max_items: int,
) -> tuple[EcosystemEvidence, ...]:
    root = ElementTree.fromstring(body.lstrip("\ufeff"))
    values: list[EcosystemEvidence] = []
    for rank, item in enumerate(
        root.findall(f"./{_ATOM_NAMESPACE}entry")[:max_items],
        start=1,
    ):
        title = (item.findtext(f"{_ATOM_NAMESPACE}title") or "").strip()
        summary = (item.findtext(f"{_ATOM_NAMESPACE}summary") or "").strip()
        entry_id = (item.findtext(f"{_ATOM_NAMESPACE}id") or "").strip()
        url = next(
            (
                str(link.get("href", "")).strip()
                for link in item.findall(f"{_ATOM_NAMESPACE}link")
                if str(link.get("href", "")).startswith(("http://", "https://"))
            ),
            entry_id,
        )
        if not title or not entry_id or not url.startswith(("http://", "https://")):
            continue
        values.append(
            EcosystemEvidence(
                source_type="cnblogs",
                source_role="practitioner_adoption",
                source_item_id=entry_id,
                url=url,
                title=title,
                raw_text="; ".join(value for value in (title, summary[:1200]) if value),
                published_at=_datetime(
                    item.findtext(f"{_ATOM_NAMESPACE}published")
                    or item.findtext(f"{_ATOM_NAMESPACE}updated")
                ),
                collected_at=now,
                time_window="weekly",
                rank=rank,
                metrics={},
                canonical_entity=f"cnblogs-article-{entry_id.rsplit('/', 1)[-1]}",
                entity_type="article",
                tags=("chinese-developer-community",),
                language="zh",
                source_weight=0.74,
            )
        )
    return tuple(values)


def _parse_v2ex(
    body: str,
    *,
    now: datetime,
    node: str,
    max_items: int,
) -> tuple[EcosystemEvidence, ...]:
    values: list[EcosystemEvidence] = []
    for rank, item in enumerate(_json_list(body)[:max_items], start=1):
        if not isinstance(item, dict):
            continue
        item_id = str(item.get("id") or "").strip()
        title = str(item.get("title") or "").strip()
        url = str(item.get("url") or "").strip()
        if not item_id or not title or not url.startswith(("http://", "https://")):
            continue
        content = str(item.get("content") or "").strip()
        values.append(
            EcosystemEvidence(
                source_type="v2ex",
                source_role="community_discussion",
                source_item_id=item_id,
                url=url,
                title=title,
                raw_text="; ".join(value for value in (title, content[:1200]) if value),
                published_at=_epoch_datetime(item.get("created")),
                collected_at=now,
                time_window="weekly",
                rank=rank,
                metrics={"comments": _number(item.get("replies"))},
                canonical_entity=f"v2ex-topic-{item_id}",
                entity_type="discussion",
                tags=(node,),
                language="zh",
                source_weight=0.66,
            )
        )
    return tuple(values)


def _parse_homebrew(
    body: str,
    *,
    now: datetime,
    api_base_url: str,
    max_items: int,
) -> tuple[EcosystemEvidence, ...]:
    root = _json_object(body)
    items = root.get("items")
    if not isinstance(items, list):
        raise ValueError("Homebrew analytics response must contain a formula array")
    values: list[EcosystemEvidence] = []
    for position, item in enumerate(items[:max_items], start=1):
        if not isinstance(item, dict):
            continue
        formula = str(item.get("formula") or "").strip()
        if not formula:
            continue
        rank = _number(item.get("number"))
        values.append(
            EcosystemEvidence(
                source_type="homebrew",
                source_role="package_adoption",
                source_item_id=f"30d:{formula}",
                url=f"{api_base_url}/formula/{quote(formula, safe='@+.-')}.json",
                title=formula,
                raw_text=(
                    f"{formula}; Homebrew formula; "
                    f"30-day install count {item.get('count', 0)}"
                ),
                published_at=None,
                collected_at=now,
                time_window="monthly",
                rank=int(rank) if rank > 0 else position,
                metrics={
                    "install_count": _number(item.get("count")),
                    "install_percentage": _number(item.get("percent")),
                    "total_install_count": _number(root.get("total_count")),
                },
                canonical_entity=formula,
                entity_type="package",
                tags=("homebrew",),
                source_weight=0.90,
            )
        )
    return tuple(values)


def _parse_github_trending(
    body: str,
    *,
    now: datetime,
    window: str,
    max_items: int,
) -> tuple[EcosystemEvidence, ...]:
    soup = BeautifulSoup(body, "html.parser")
    values: list[EcosystemEvidence] = []
    for rank, article in enumerate(soup.select("article.Box-row"), start=1):
        anchor = article.select_one("h2 a[href]")
        href = str(anchor.get("href", "")) if anchor else ""
        match = _GITHUB_REPOSITORY_RE.fullmatch(href)
        if match is None:
            continue
        entity = f"{match.group(1)}/{match.group(2)}"
        description = _text(article.select_one("p")) or "No repository description"
        language = _text(article.select_one('[itemprop="programmingLanguage"]')) or None
        stars = _text(article.select_one('a[href$="/stargazers"]'))
        forks = _text(article.select_one('a[href$="/forks"]'))
        period_text = next(
            (
                _text(value)
                for value in article.select("span")
                if "stars" in _text(value).casefold()
            ),
            "",
        )
        values.append(
            EcosystemEvidence(
                source_type="github",
                source_role="project_discovery",
                source_item_id=f"{window}:{entity}",
                url=f"https://github.com/{entity}",
                title=entity,
                raw_text="; ".join(
                    value
                    for value in (entity, description, period_text, language or "")
                    if value
                ),
                published_at=None,
                collected_at=now,
                time_window=window,  # type: ignore[arg-type]
                rank=rank,
                metrics={
                    "stars": _number(stars),
                    "forks": _number(forks),
                    "period_stars": _number(period_text),
                },
                canonical_entity=entity,
                entity_type="repository",
                tags=tuple(value for value in (language,) if value),
                language=language,
                source_weight=0.90,
            )
        )
        if len(values) >= max_items:
            break
    return tuple(values)


def _parse_gitee_trending(
    body: str,
    *,
    now: datetime,
    max_items: int,
) -> tuple[EcosystemEvidence, ...]:
    soup = BeautifulSoup(body, "html.parser")
    values: list[EcosystemEvidence] = []
    seen: set[str] = set()
    for anchor in soup.select('a[href^="/"]'):
        href = str(anchor.get("href", ""))
        match = _GITHUB_REPOSITORY_RE.fullmatch(href)
        if match is None:
            continue
        entity = f"{match.group(1)}/{match.group(2)}"
        if entity in seen or entity.startswith(("explore/", "login/", "signup/")):
            continue
        title = _text(anchor)
        if not title:
            continue
        seen.add(entity)
        container = anchor.find_parent(["div", "li", "article"])
        raw = _text(container)[:1000] if container is not None else title
        values.append(
            EcosystemEvidence(
                source_type="gitee",
                source_role="regional_discovery",
                source_item_id=entity,
                url=f"https://gitee.com/{entity}",
                title=title,
                raw_text=raw or title,
                published_at=None,
                collected_at=now,
                time_window="weekly",
                rank=len(values) + 1,
                metrics={},
                canonical_entity=entity,
                entity_type="repository",
                source_weight=0.72,
            )
        )
        if len(values) >= max_items:
            break
    return tuple(values)


def _parse_huggingface(
    body: str,
    *,
    now: datetime,
    kind: str,
    max_items: int,
) -> tuple[EcosystemEvidence, ...]:
    values: list[EcosystemEvidence] = []
    for rank, item in enumerate(_json_list(body)[:max_items], start=1):
        if not isinstance(item, dict):
            continue
        entity = str(item.get("id") or item.get("modelId") or "").strip()
        if not entity:
            continue
        tags = tuple(str(value)[:100] for value in item.get("tags", [])[:30])
        description = str(item.get("description") or "")
        values.append(
            EcosystemEvidence(
                source_type="huggingface",
                source_role="ai_ecosystem",
                source_item_id=f"{kind}:{entity}",
                url=f"https://huggingface.co/{'spaces/' if kind == 'spaces' else ''}{entity}",
                title=entity,
                raw_text="; ".join(
                    value for value in (entity, description, " ".join(tags)) if value
                ),
                published_at=_datetime(item.get("createdAt")),
                collected_at=now,
                time_window="weekly",
                rank=rank,
                metrics={
                    "trending_score": _number(item.get("trendingScore")),
                    "downloads": _number(item.get("downloads")),
                    "likes": _number(item.get("likes")),
                },
                canonical_entity=entity,
                entity_type=kind.rstrip("s"),
                tags=tags,
                source_weight=0.88,
            )
        )
    return tuple(values)


def _parse_hackernews_item(
    body: str,
    *,
    now: datetime,
    rank: int,
) -> EcosystemEvidence | None:
    item = _json_object(body)
    if not item or item.get("type") != "story" or item.get("deleted"):
        return None
    item_id = str(item.get("id") or "")
    title = str(item.get("title") or "").strip()
    if not item_id or not title:
        return None
    url = str(item.get("url") or f"https://news.ycombinator.com/item?id={item_id}")
    return EcosystemEvidence(
        source_type="hackernews",
        source_role="early_discussion",
        source_item_id=item_id,
        url=url,
        title=title,
        raw_text=f"{title}; score={item.get('score', 0)}; comments={item.get('descendants', 0)}",
        published_at=_epoch_datetime(item.get("time")),
        collected_at=now,
        time_window="weekly",
        rank=rank,
        metrics={
            "score": _number(item.get("score")),
            "comments": _number(item.get("descendants")),
        },
        canonical_entity=_repository_entity(url),
        entity_type="discussion",
        source_weight=0.70,
    )


def _parse_stackoverflow(
    body: str,
    *,
    now: datetime,
    window: str,
    max_items: int,
) -> tuple[EcosystemEvidence, ...]:
    root = _json_object(body)
    values: list[EcosystemEvidence] = []
    for rank, item in enumerate(root.get("items", [])[:max_items], start=1):
        if not isinstance(item, dict):
            continue
        item_id = str(item.get("question_id") or "")
        title = str(item.get("title") or "").strip()
        url = str(item.get("link") or "")
        if not item_id or not title or not url:
            continue
        tags = tuple(str(value) for value in item.get("tags", [])[:10])
        values.append(
            EcosystemEvidence(
                source_type="stackoverflow",
                source_role="usage_confirmation",
                source_item_id=f"{window}:{item_id}",
                url=url,
                title=title,
                raw_text=f"{title}; tags={' '.join(tags)}",
                published_at=_epoch_datetime(item.get("creation_date")),
                collected_at=now,
                time_window=window,  # type: ignore[arg-type]
                rank=rank,
                metrics={
                    "score": _number(item.get("score")),
                    "views": _number(item.get("view_count")),
                    "answers": _number(item.get("answer_count")),
                },
                canonical_entity=f"stackoverflow-question-{item_id}",
                entity_type="question",
                tags=tags,
                source_weight=0.90,
            )
        )
    return tuple(values)


def _parse_devto(
    body: str,
    *,
    now: datetime,
    window: str,
    max_items: int,
) -> tuple[EcosystemEvidence, ...]:
    values: list[EcosystemEvidence] = []
    for rank, item in enumerate(_json_list(body)[:max_items], start=1):
        if not isinstance(item, dict):
            continue
        item_id = str(item.get("id") or "")
        title = str(item.get("title") or "").strip()
        url = str(item.get("url") or "")
        if not item_id or not title or not url:
            continue
        tags = tuple(str(value) for value in item.get("tag_list", [])[:10])
        description = str(item.get("description") or "")
        values.append(
            EcosystemEvidence(
                source_type="devto",
                source_role="practitioner_adoption",
                source_item_id=f"{window}:{item_id}",
                url=url,
                title=title,
                raw_text="; ".join(
                    value for value in (title, description, " ".join(tags)) if value
                ),
                published_at=_datetime(item.get("published_timestamp")),
                collected_at=now,
                time_window=window,  # type: ignore[arg-type]
                rank=rank,
                metrics={
                    "reactions": _number(item.get("public_reactions_count")),
                    "comments": _number(item.get("comments_count")),
                },
                canonical_entity=_repository_entity(url),
                entity_type="article",
                tags=tags,
                language=str(item.get("language") or "") or None,
                source_weight=0.68,
            )
        )
    return tuple(values)


def _parse_gitlab(
    body: str,
    *,
    now: datetime,
    window: str,
    max_items: int,
) -> tuple[EcosystemEvidence, ...]:
    values: list[EcosystemEvidence] = []
    for rank, item in enumerate(_json_list(body)[:max_items], start=1):
        if not isinstance(item, dict):
            continue
        entity = str(item.get("path_with_namespace") or "").strip()
        url = str(item.get("web_url") or "")
        if not entity or not url:
            continue
        topics = tuple(str(value) for value in item.get("topics", [])[:20])
        description = str(item.get("description") or "")
        values.append(
            EcosystemEvidence(
                source_type="gitlab",
                source_role="project_discovery",
                source_item_id=f"{window}:{item.get('id', entity)}",
                url=url,
                title=entity,
                raw_text="; ".join(
                    value for value in (entity, description, " ".join(topics)) if value
                ),
                published_at=_datetime(item.get("created_at")),
                collected_at=now,
                time_window=window,  # type: ignore[arg-type]
                rank=rank,
                metrics={
                    "stars": _number(item.get("star_count")),
                    "forks": _number(item.get("forks_count")),
                },
                canonical_entity=entity,
                entity_type="repository",
                tags=topics,
                source_weight=0.74,
            )
        )
    return tuple(values)


def _parse_lobsters(
    body: str,
    *,
    now: datetime,
    max_items: int,
) -> tuple[EcosystemEvidence, ...]:
    values: list[EcosystemEvidence] = []
    for rank, item in enumerate(_json_list(body)[:max_items], start=1):
        if not isinstance(item, dict):
            continue
        item_id = str(item.get("short_id") or "")
        title = str(item.get("title") or "").strip()
        url = str(item.get("url") or item.get("short_id_url") or "")
        if not item_id or not title or not url:
            continue
        tags = tuple(str(value) for value in item.get("tags", [])[:10])
        description = str(item.get("description_plain") or "")
        values.append(
            EcosystemEvidence(
                source_type="lobsters",
                source_role="early_discussion",
                source_item_id=item_id,
                url=url,
                title=title,
                raw_text="; ".join(
                    value for value in (title, description, " ".join(tags)) if value
                ),
                published_at=_datetime(item.get("created_at")),
                collected_at=now,
                time_window="weekly",
                rank=rank,
                metrics={
                    "score": _number(item.get("score")),
                    "comments": _number(item.get("comment_count")),
                },
                canonical_entity=_repository_entity(url),
                entity_type="discussion",
                tags=tags,
                source_weight=0.76,
            )
        )
    return tuple(values)


def _parse_npm(
    body: str,
    *,
    now: datetime,
    query: str,
    max_items: int,
) -> tuple[EcosystemEvidence, ...]:
    root = _json_object(body)
    values: list[EcosystemEvidence] = []
    for rank, item in enumerate(root.get("objects", [])[:max_items], start=1):
        if not isinstance(item, dict):
            continue
        package = item.get("package") or {}
        if not isinstance(package, dict):
            continue
        entity = str(package.get("name") or "").strip()
        if not entity:
            continue
        links = package.get("links") or {}
        url = str(
            links.get("npm")
            or f"https://www.npmjs.com/package/{quote(entity, safe='@/')}"
        )
        keywords = tuple(str(value) for value in package.get("keywords", [])[:20])
        description = str(package.get("description") or "")
        downloads = item.get("downloads") or {}
        score = item.get("score") or {}
        values.append(
            EcosystemEvidence(
                source_type="npm",
                source_role="package_adoption",
                source_item_id=f"{query}:{entity}",
                url=url,
                title=entity,
                raw_text="; ".join(
                    value
                    for value in (entity, description, " ".join(keywords))
                    if value
                ),
                published_at=_datetime(package.get("date")),
                collected_at=now,
                time_window="monthly",
                rank=rank,
                metrics={
                    "weekly_downloads": _number(downloads.get("weekly")),
                    "monthly_downloads": _number(downloads.get("monthly")),
                    "search_score": _number(item.get("searchScore")),
                    "quality": _number((score.get("detail") or {}).get("quality")),
                },
                canonical_entity=entity,
                entity_type="package",
                tags=keywords,
                source_weight=0.92,
            )
        )
    return tuple(values)


def _parse_crates(
    body: str,
    *,
    now: datetime,
    max_items: int,
) -> tuple[EcosystemEvidence, ...]:
    root = _json_object(body)
    values: list[EcosystemEvidence] = []
    for rank, item in enumerate(root.get("crates", [])[:max_items], start=1):
        if not isinstance(item, dict):
            continue
        entity = str(item.get("name") or item.get("id") or "").strip()
        if not entity:
            continue
        description = str(item.get("description") or "")
        values.append(
            EcosystemEvidence(
                source_type="crates",
                source_role="package_adoption",
                source_item_id=entity,
                url=f"https://crates.io/crates/{quote(entity)}",
                title=entity,
                raw_text=f"{entity}; Rust crate; {description}",
                published_at=_datetime(item.get("updated_at")),
                collected_at=now,
                time_window="monthly",
                rank=rank,
                metrics={
                    "downloads": _number(item.get("downloads")),
                    "recent_downloads": _number(item.get("recent_downloads")),
                    "versions": _number(item.get("num_versions")),
                },
                canonical_entity=entity,
                entity_type="package",
                tags=("rust",),
                language="Rust",
                source_weight=0.90,
            )
        )
    return tuple(values)


def _parse_pypi(
    body: str,
    *,
    now: datetime,
    max_items: int,
) -> tuple[EcosystemEvidence, ...]:
    root = ElementTree.fromstring(body)
    values: list[EcosystemEvidence] = []
    for rank, item in enumerate(root.findall("./channel/item")[:max_items], start=1):
        title = (item.findtext("title") or "").strip()
        url = (item.findtext("link") or "").strip()
        description = (item.findtext("description") or "").strip()
        if not title or not url:
            continue
        entity = title.rsplit(" ", 1)[0]
        published = _rfc2822_datetime(item.findtext("pubDate"))
        values.append(
            EcosystemEvidence(
                source_type="pypi",
                source_role="project_discovery",
                source_item_id=f"{entity}:{published.isoformat() if published else rank}",
                url=url,
                title=title,
                raw_text=f"{title}; {description}",
                published_at=published,
                collected_at=now,
                time_window="daily",
                rank=rank,
                metrics={},
                canonical_entity=entity,
                entity_type="package_release",
                tags=("python",),
                language="Python",
                source_weight=0.45,
            )
        )
    return tuple(values)


def _parse_reddit(
    body: str,
    *,
    now: datetime,
    subreddit: str,
    max_items: int,
) -> tuple[EcosystemEvidence, ...]:
    root = _json_object(body)
    children = (root.get("data") or {}).get("children") or []
    values: list[EcosystemEvidence] = []
    for rank, child in enumerate(children[:max_items], start=1):
        item = child.get("data") if isinstance(child, dict) else None
        if not isinstance(item, dict):
            continue
        item_id = str(item.get("id") or "")
        title = str(item.get("title") or "").strip()
        target_url = str(item.get("url") or "")
        if not item_id or not title or not target_url:
            continue
        values.append(
            EcosystemEvidence(
                source_type="reddit",
                source_role="community_discussion",
                source_item_id=f"{subreddit}:{item_id}",
                url=target_url,
                title=title,
                raw_text=f"{title}; subreddit={subreddit}; {str(item.get('selftext') or '')[:800]}",
                published_at=_epoch_datetime(item.get("created_utc")),
                collected_at=now,
                time_window="monthly",
                rank=rank,
                metrics={
                    "score": _number(item.get("score")),
                    "comments": _number(item.get("num_comments")),
                    "upvote_ratio": _number(item.get("upvote_ratio")),
                },
                canonical_entity=_repository_entity(target_url),
                entity_type="discussion",
                tags=(subreddit,),
                source_weight=0.52,
            )
        )
    return tuple(values)


def _failed_result(
    source_type: EcosystemSourceType,
    started: float,
    error: Exception,
    *,
    request_count: int,
    cache_hit_count: int = 0,
) -> SourceCollectionResult:
    return SourceCollectionResult(
        source_type=source_type,
        status="failed",
        request_count=request_count,
        cache_hit_count=cache_hit_count,
        duration_ms=(perf_counter() - started) * 1000,
        notice=f"{type(error).__name__}: {str(error)[:300]}",
    )


def _hour_boundary(value: datetime) -> datetime:
    return value.astimezone(UTC).replace(minute=0, second=0, microsecond=0)


def _unique_evidence(
    values: Iterable[EcosystemEvidence],
) -> tuple[EcosystemEvidence, ...]:
    by_id = {item.evidence_id: item for item in values}
    return tuple(by_id[key] for key in sorted(by_id))


def _json_list(value: str) -> list[object]:
    parsed = json.loads(value)
    if not isinstance(parsed, list):
        raise ValueError("source response must be a JSON array")
    return parsed


def _json_object(value: str) -> dict[str, object]:
    parsed = json.loads(value)
    if not isinstance(parsed, dict):
        raise ValueError("source response must be a JSON object")
    return parsed


def _number(value: object) -> int | float:
    if isinstance(value, bool) or value is None:
        return 0
    if isinstance(value, (int, float)):
        return value
    match = _NUMBER_RE.search(str(value).replace(" ", ""))
    if match is None:
        return 0
    number = float(match.group(1).replace(",", ""))
    suffix = match.group(2).casefold()
    if suffix == "k":
        number *= 1_000
    elif suffix == "m":
        number *= 1_000_000
    return int(number) if number.is_integer() else number


def _datetime(value: object) -> datetime | None:
    if not value:
        return None
    try:
        parsed = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    except ValueError:
        return None
    return (
        parsed.replace(tzinfo=UTC) if parsed.tzinfo is None else parsed.astimezone(UTC)
    )


def _epoch_datetime(value: object) -> datetime | None:
    try:
        return datetime.fromtimestamp(float(value), tz=UTC)
    except (TypeError, ValueError, OverflowError):
        return None


def _rfc2822_datetime(value: str | None) -> datetime | None:
    if not value:
        return None
    try:
        parsed = parsedate_to_datetime(value)
    except (TypeError, ValueError):
        return None
    return (
        parsed.replace(tzinfo=UTC) if parsed.tzinfo is None else parsed.astimezone(UTC)
    )


def _repository_entity(url: str) -> str | None:
    parsed = urlsplit(url)
    if parsed.hostname not in {"github.com", "gitlab.com", "gitee.com"}:
        return None
    parts = tuple(value for value in parsed.path.split("/") if value)
    return "/".join(parts[:2]) if len(parts) >= 2 else None


def _window_for_days(days: int) -> str:
    if days <= 7:
        return "weekly"
    if days <= 30:
        return "monthly"
    return "quarterly"


def _text(node) -> str:
    return " ".join(node.get_text(" ", strip=True).split()) if node is not None else ""


__all__ = [
    "ALL_SOURCE_ADAPTERS",
    "CnblogsCommunitySource",
    "CratesSource",
    "CsdnCommunitySource",
    "DEFAULT_HOMEBREW_API_BASE_URL",
    "DEFAULT_HOMEBREW_FALLBACK_API_BASE_URLS",
    "DEFAULT_SOURCE_ADAPTERS",
    "DevToSource",
    "EcosystemSourceAdapter",
    "EcosystemSourceFetcher",
    "EXPERIMENTAL_SOURCE_ADAPTERS",
    "GiteeTrendingSource",
    "GitHubTrendingSource",
    "GitLabProjectsSource",
    "HackerNewsSource",
    "HomebrewAnalyticsSource",
    "HuggingFaceTrendingSource",
    "INTERNATIONAL_SOURCE_ADAPTERS",
    "JuejinTrendingSource",
    "LobstersSource",
    "NpmSource",
    "PyPiSource",
    "RedditSource",
    "SourceHttpResponse",
    "SOURCE_ADAPTERS_BY_TYPE",
    "StackOverflowSource",
    "SUPPORTED_SOURCE_TYPES",
    "V2exCommunitySource",
    "WebSearchEcosystemFetcher",
    "collect_ecosystem_sources",
    "resolve_source_adapters",
]
