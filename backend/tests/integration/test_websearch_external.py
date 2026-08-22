"""Opt-in live-network tests for the code-callable WebSearchService.

Run explicitly with::

    ARTIFEX_RUN_EXTERNAL_WEBSEARCH_TESTS=1 uv run pytest \\
        tests/integration/test_websearch_external.py -q

The ordinary test suite skips this module so third-party availability does not
make local or CI runs flaky.
"""

from __future__ import annotations

import asyncio
import os
from urllib.parse import urlsplit

import pytest

from artifex.websearch import (
    DEFAULT_FAKE_IP_CIDRS,
    DuckDuckGoSearchProvider,
    WebFetchError,
    WebPage,
    WebPageCleaningError,
    SSRFBlockedError,
    WebSearchService,
    WebSearchServiceConfig,
    resolve_all_public_ips,
    validate_public_host,
)


pytestmark = pytest.mark.skipif(
    os.getenv("ARTIFEX_RUN_EXTERNAL_WEBSEARCH_TESTS") != "1",
    reason="set ARTIFEX_RUN_EXTERNAL_WEBSEARCH_TESTS=1 to enable live web tests",
)


@pytest.fixture(scope="module", autouse=True)
def require_public_egress() -> None:
    """Skip when the host's transparent test network has no public DNS view."""

    try:
        resolve_all_public_ips(
            "example.com",
            allow_fake_ip_proxy=True,
            fake_ip_cidrs=DEFAULT_FAKE_IP_CIDRS,
        )
    except SSRFBlockedError as error:
        pytest.skip(f"public egress DNS is unavailable in this environment: {error}")


_KNOWN_URL = "https://example.com/"
_BILIBILI_URL = (
    "https://www.bilibili.com/video/BV1V23q6dEet?"
    "spm_id_from=333.788.player.player_end_recommend_autoplay&"
    "vd_source=590774f08c97f6cc39eaf25f55726557&"
    "trackid=web_related_0.router-related-2479604-s7xkd.1787404641676.556"
)
_LIVE_QUERY = "Python 3.13 official documentation"


def test_known_site_returns_raw_html_and_existing_clean_result() -> None:
    async def run() -> None:
        service = _live_service()
        try:
            raw = await service.fetch_html(
                _KNOWN_URL,
                allowed_domains=("example.com",),
            )
            cleaned = await service.fetch_and_clean(
                _KNOWN_URL,
                allowed_domains=("example.com",),
            )

            assert raw.url == _KNOWN_URL
            assert raw.status_code == 200
            assert raw.content_type == "text/html"
            assert "Example Domain" in raw.html
            assert raw.content_bytes > 0

            assert cleaned.page.cached is True
            assert "example" in cleaned.cleaned.normalized_title.casefold()
            assert cleaned.cleaned.normalized_text
            assert cleaned.cleaned.content_hash
            assert cleaned.cleaned.segments
            assert "html_markup_removed" in cleaned.cleaned.warnings

            with pytest.raises(WebFetchError, match="domain policy"):
                await service.fetch_html(
                    _KNOWN_URL,
                    blocked_domains=("example.com",),
                )
        finally:
            await service.close()

    asyncio.run(run())


def test_bilibili_video_returns_raw_html_and_cleaned_result() -> None:
    async def run() -> None:
        service = _live_service()
        try:
            raw = await service.fetch_html(
                _BILIBILI_URL,
                allowed_domains=("bilibili.com",),
            )
            cleaned = await service.fetch_and_clean(
                _BILIBILI_URL,
                allowed_domains=("bilibili.com",),
            )

            assert raw.requested_url == _BILIBILI_URL
            assert raw.status_code == 200
            assert raw.content_type == "text/html"
            assert raw.content_bytes > 1_000
            assert "<html" in raw.html.casefold()
            assert any(
                marker in raw.html.casefold()
                for marker in ("bilibili", "哔哩哔哩")
            )

            assert cleaned.page.cached is True
            assert cleaned.cleaned.normalized_title
            assert cleaned.cleaned.normalized_text
            assert cleaned.cleaned.content_hash
            assert len(cleaned.cleaned.segments) >= 2
            assert "html_markup_removed" in cleaned.cleaned.warnings
        finally:
            await service.close()

    asyncio.run(run())


def test_live_search_fetches_and_cleans_at_least_one_returned_page() -> None:
    async def run() -> None:
        service = _live_service()
        try:
            response = await service.search(_LIVE_QUERY, max_results=5)
            assert response.provider == "duckduckgo"
            assert response.results, response.notice

            first_host = urlsplit(response.results[0].url).hostname
            assert first_host
            filtered = await service.search(
                _LIVE_QUERY,
                max_results=5,
                allowed_domains=(first_host,),
            )
            assert filtered.results
            assert all(
                (urlsplit(hit.url).hostname or "").casefold() == first_host.casefold()
                or (urlsplit(hit.url).hostname or "").casefold().endswith(
                    f".{first_host.casefold()}"
                )
                for hit in filtered.results
            )

            pages = await asyncio.gather(
                *(service.fetch_html(hit.url) for hit in response.results),
                return_exceptions=True,
            )
            accessible_pages = [
                page for page in pages if isinstance(page, WebPage)
            ]
            assert accessible_pages, [str(page) for page in pages]

            cleaned_page = None
            for page in accessible_pages:
                try:
                    cleaned_page = await service.fetch_and_clean(page.url)
                    break
                except WebPageCleaningError:
                    continue
            assert cleaned_page is not None
            assert cleaned_page.cleaned.normalized_text

            cached = await service.fetch_html(cleaned_page.page.url)
            assert cached.cached is True
        finally:
            await service.close()

    asyncio.run(run())


def _live_service() -> WebSearchService:
    return WebSearchService(
        DuckDuckGoSearchProvider(
            base_url="https://html.duckduckgo.com/",
            timeout_seconds=10.0,
            max_response_bytes=1_000_000,
            resolver=_allow_fake_ip_resolver,
        ),
        config=WebSearchServiceConfig(
            fetch_timeout_seconds=10.0,
            max_response_bytes=5 * 1024 * 1024,
            max_redirects=3,
            cache_ttl_seconds=60.0,
            cache_max_bytes=20 * 1024 * 1024,
            max_concurrent_fetches=4,
            allow_fake_ip_proxy=True,
            fake_ip_cidrs=DEFAULT_FAKE_IP_CIDRS,
        ),
    )


async def _allow_fake_ip_resolver(host: str) -> None:
    await validate_public_host(
        host,
        allow_fake_ip_proxy=True,
        fake_ip_cidrs=DEFAULT_FAKE_IP_CIDRS,
    )
