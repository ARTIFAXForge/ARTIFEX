"""Focused tests for the code-callable web search service."""

from __future__ import annotations

import asyncio

import httpx2
import pytest

from artifex.websearch import (
    DEFAULT_FAKE_IP_CIDRS,
    DuckDuckGoSearchProvider,
    OfflineSearchProvider,
    SSRFBlockedError,
    WebFetchError,
    WebSearchService,
    WebSearchServiceConfig,
    resolve_all_public_ips,
)


def test_fetch_and_clean_reuses_job_cleaning_result_and_cache(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    calls = 0

    async def handler(request: httpx2.Request) -> httpx2.Response:
        nonlocal calls
        calls += 1
        assert request.url == httpx2.URL("https://example.com/jobs/1")
        return httpx2.Response(
            200,
            headers={"content-type": "text/html; charset=utf-8"},
            content=(
                "<html><head><title>Python 工程师</title></head>"
                "<body><h1>Python 工程师</h1><p>熟悉 Python</p>"
                "<p>熟悉 Python</p></body></html>"
            ).encode(),
            request=request,
        )

    monkeypatch.setattr(
        "artifex.websearch.service.validate_public_host",
        _noop_resolver,
    )
    service = _service(handler)

    async def run() -> None:
        first = await service.fetch_and_clean("https://example.com/jobs/1")
        second = await service.fetch_html("https://example.com/jobs/1#section")
        assert first.page.content_bytes > 0
        assert first.page.cached is False
        assert first.cleaned.normalized_title == "Python 工程师"
        assert "熟悉 Python" in first.cleaned.normalized_text
        assert first.cleaned.removed_duplicate_count >= 1
        assert "html_markup_removed" in first.cleaned.warnings
        assert second.cached is True
        assert second.url == first.page.url
        assert calls == 1
        await service.close()

    asyncio.run(run())


def test_fetch_rejects_cross_origin_redirect_and_enforces_size_limit(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    async def handler(request: httpx2.Request) -> httpx2.Response:
        if request.url.path == "/cross":
            return httpx2.Response(
                302,
                headers={"location": "https://other.example/page"},
                request=request,
            )
        return httpx2.Response(
            200,
            headers={"content-type": "text/html"},
            content=b"<html><body>" + b"x" * 100 + b"</body></html>",
            request=request,
        )

    monkeypatch.setattr(
        "artifex.websearch.service.validate_public_host",
        _noop_resolver,
    )

    async def run() -> None:
        service = _service(
            handler,
            config=WebSearchServiceConfig(
                max_response_bytes=64,
                cache_max_bytes=0,
            ),
        )
        with pytest.raises(WebFetchError, match="cross-origin") as error:
            await service.fetch_html("https://example.com/cross")
        assert error.value.redirect_url == "https://other.example/page"
        with pytest.raises(WebFetchError, match="size limit"):
            await service.fetch_html("https://example.com/large")
        await service.close()

    asyncio.run(run())


def test_search_supports_domain_filters_and_rejects_conflicting_filters() -> None:
    service = WebSearchService(
        OfflineSearchProvider(
            {
                "python": (
                    _hit("https://docs.example.com/python", rank=1),
                    _hit("https://news.example.net/python", rank=2),
                )
            }
        )
    )

    async def run() -> None:
        response = await service.search(
            "python",
            allowed_domains=("example.com",),
        )
        assert [hit.url for hit in response.results] == [
            "https://docs.example.com/python"
        ]
        assert response.results[0].rank == 1
        with pytest.raises(ValueError, match="mutually exclusive"):
            await service.search(
                "python",
                allowed_domains=("example.com",),
                blocked_domains=("example.net",),
            )
        await service.close()

    asyncio.run(run())


def test_duckduckgo_redirect_result_is_url_decoded_once() -> None:
    async def fetch(_url: str, *, timeout: float) -> httpx2.Response:
        del timeout
        return httpx2.Response(
            200,
            text=(
                '<a class="result__a" href="https://duckduckgo.com/l/?'
                'uddg=https%3A%2F%2Fexample.org%2Fdocs%3Fq%3Da%2526b">Docs</a>'
                '<a class="result__snippet">A result</a>'
            ),
        )

    async def run() -> None:
        provider = DuckDuckGoSearchProvider(
            base_url="https://html.duckduckgo.com/",
            fetch=fetch,
            resolver=_noop_resolver,
        )
        output = await provider.search(query="docs", max_results=1)
        assert output.results[0].url == "https://example.org/docs?q=a%26b"

    asyncio.run(run())


def test_fake_ip_proxy_requires_explicit_opt_in(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def fake_getaddrinfo(_host, *args, **kwargs):
        del args, kwargs
        return [
            (2, 1, 6, "", ("198.18.0.47", 0)),
            (30, 1, 6, "", ("fdfe:dcba:9876::2d", 0, 0, 0)),
        ]

    monkeypatch.setattr(
        "artifex.websearch.security.socket.getaddrinfo",
        fake_getaddrinfo,
    )
    with pytest.raises(SSRFBlockedError):
        resolve_all_public_ips("example.com")
    addresses = resolve_all_public_ips(
        "example.com",
        allow_fake_ip_proxy=True,
        fake_ip_cidrs=DEFAULT_FAKE_IP_CIDRS,
    )
    assert {str(address) for address in addresses} == {
        "198.18.0.47",
        "fdfe:dcba:9876::2d",
    }


def _service(
    handler,
    *,
    config: WebSearchServiceConfig | None = None,
) -> WebSearchService:
    client = httpx2.AsyncClient(
        transport=httpx2.MockTransport(handler),
        follow_redirects=False,
        max_redirects=0,
    )
    return WebSearchService(
        OfflineSearchProvider(),
        config=config
        or WebSearchServiceConfig(
            cache_ttl_seconds=900,
            cache_max_bytes=10_000,
        ),
        client=client,
        owns_client=True,
    )


def _hit(url: str, *, rank: int):
    from artifex.websearch import SearchHit

    return SearchHit(
        title="Python",
        url=url,
        snippet="Python documentation",
        source="test",
        rank=rank,
    )


async def _noop_resolver(_host: str, **_kwargs: object) -> None:
    return None
