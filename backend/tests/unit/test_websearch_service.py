"""Focused tests for the code-callable web search service."""

from __future__ import annotations

import asyncio
from datetime import UTC, datetime
import json
from types import SimpleNamespace
from unittest.mock import AsyncMock
from urllib.parse import parse_qs, urlsplit

import httpx2
import pytest

from artifex.websearch import (
    BrowserJsonPageRewrite,
    DEFAULT_FAKE_IP_CIDRS,
    DuckDuckGoSearchProvider,
    OfflineSearchProvider,
    SSRFBlockedError,
    WebCrawlRequest,
    WebFetchError,
    WebFetchRequest,
    WebFetchResponse,
    WebSearchService,
    WebSearchServiceConfig,
    resolve_all_public_ips,
)
from artifex.websearch.crawl4ai_adapter import (
    Crawl4AIPageCrawler,
    _BrowserPaginationReplay,
    _bounded_browser_document_content,
    _browser_document_content,
    _browser_pagination_session_id,
    _wait_condition,
)


class _FakeBrowserCrawler:
    def __init__(self) -> None:
        self.calls: list[tuple[WebCrawlRequest, tuple[str, ...], tuple[str, ...]]] = []
        self.closed = False

    async def fetch(
        self,
        request: WebCrawlRequest,
        *,
        allowed_domains: tuple[str, ...],
        blocked_domains: tuple[str, ...],
    ) -> WebFetchResponse:
        self.calls.append((request, allowed_domains, blocked_domains))
        content = b"<html><body>rendered</body></html>"
        return WebFetchResponse(
            requested_url=request.url,
            final_url=request.url,
            fetched_at=datetime.now(UTC),
            status_code=200,
            content_type="text/html",
            headers={"content-type": "text/html"},
            content=content,
            content_digest="sha256:test",
            etag=None,
            last_modified=None,
            redirect_chain=(),
            outcome="success",
        )

    async def close(self) -> None:
        self.closed = True


def test_fetch_and_clean_reuses_job_cleaning_result_and_cache() -> None:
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


def test_fetch_rejects_cross_origin_redirect_and_enforces_size_limit() -> None:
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


def test_fetch_page_requires_explicit_json_content_kind() -> None:
    async def handler(request: httpx2.Request) -> httpx2.Response:
        return httpx2.Response(
            200,
            headers={"content-type": "application/json; charset=utf-8"},
            content=b'{"jobs":[{"id":"J-1"}]}',
            request=request,
        )

    async def run() -> None:
        service = _service(handler)
        with pytest.raises(WebFetchError) as error:
            await service.fetch_page(
                WebFetchRequest(url="https://example.com/api/jobs"),
                allowed_domains=("example.com",),
            )
        assert error.value.code == "CONTENT_TYPE_NOT_ALLOWED"
        response = await service.fetch_page(
            WebFetchRequest(
                url="https://example.com/api/jobs",
                accepted_content_kinds=frozenset({"json"}),
            ),
            allowed_domains=("example.com",),
        )
        assert response.content_type == "application/json"
        assert response.content == b'{"jobs":[{"id":"J-1"}]}'
        await service.close()

    asyncio.run(run())


def test_fetch_page_supports_safe_form_post_and_same_origin_referer() -> None:
    async def handler(request: httpx2.Request) -> httpx2.Response:
        assert request.method == "POST"
        assert request.headers["referer"] == "https://example.com/jobs"
        assert request.headers["content-type"].startswith(
            "application/x-www-form-urlencoded"
        )
        assert parse_qs(request.content.decode()) == {
            "curPage": ["2"],
            "pageSize": ["20"],
        }
        assert "cookie" not in request.headers
        assert "authorization" not in request.headers
        return httpx2.Response(
            200,
            headers={"content-type": "application/json"},
            content=b'{"jobs":[{"jobId":"J-21"}]}',
            request=request,
        )

    async def run() -> None:
        service = _service(handler)
        response = await service.fetch_page(
            WebFetchRequest(
                url="https://example.com/api/jobs",
                method="POST",
                body={"curPage": 2, "pageSize": 20},
                body_encoding="form",
                referer="https://example.com/jobs",
                accepted_content_kinds=frozenset({"json"}),
            ),
            allowed_domains=("example.com",),
        )
        assert response.status_code == 200
        await service.close()

    asyncio.run(run())
    with pytest.raises(ValueError, match="same-origin"):
        WebFetchRequest(
            url="https://example.com/api/jobs",
            method="POST",
            body={"curPage": 2},
            referer="https://other.example/jobs",
        )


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


def test_crawl_page_is_wrapped_by_web_search_service() -> None:
    crawler = _FakeBrowserCrawler()
    service = WebSearchService(browser_crawler=crawler)

    async def run() -> None:
        response = await service.crawl_page(
            WebCrawlRequest(
                url="HTTPS://Jobs.Example.com/openings/1#details",
                render_javascript=True,
            ),
            allowed_domains=("EXAMPLE.COM",),
        )
        assert response.status_code == 200
        assert len(crawler.calls) == 1
        request, allowed, blocked = crawler.calls[0]
        assert request.url == "https://jobs.example.com/openings/1#details"
        assert request.render_javascript is True
        assert allowed == ("example.com",)
        assert blocked == ()
        await service.close()
        assert crawler.closed is True

    asyncio.run(run())


def test_crawl_page_fails_when_crawl4ai_adapter_is_not_configured() -> None:
    service = WebSearchService()

    async def run() -> None:
        with pytest.raises(WebFetchError) as error:
            await service.crawl_page(
                WebCrawlRequest(url="https://example.com/jobs"),
                allowed_domains=("example.com",),
            )
        assert error.value.code == "CRAWL4AI_NOT_CONFIGURED"
        await service.close()

    asyncio.run(run())


def test_crawl_page_429_starts_shared_domain_cooldown() -> None:
    class _RateLimitedBrowserCrawler(_FakeBrowserCrawler):
        async def fetch(self, request, **kwargs):
            self.calls.append(
                (
                    request,
                    kwargs["allowed_domains"],
                    kwargs["blocked_domains"],
                )
            )
            raise WebFetchError(
                "browser source returned HTTP 429",
                code="HTTP_429",
                retryable=True,
                status_code=429,
                retry_after="120",
            )

    crawler = _RateLimitedBrowserCrawler()
    service = WebSearchService(browser_crawler=crawler)

    async def run() -> None:
        request = WebCrawlRequest(url="https://jobs.example.com/openings")
        with pytest.raises(WebFetchError) as first:
            await service.crawl_page(request, allowed_domains=("example.com",))
        assert first.value.code == "HTTP_429"

        with pytest.raises(WebFetchError) as second:
            await service.crawl_page(request, allowed_domains=("example.com",))
        assert second.value.code == "SOURCE_COOLDOWN"
        assert len(crawler.calls) == 1
        await service.close()

    asyncio.run(run())


def test_crawl4ai_readiness_and_json_document_normalization() -> None:
    request = WebCrawlRequest(
        url="https://example.com/jobs",
        render_javascript=True,
        wait_for_min_text_chars=500,
    )

    assert _wait_condition(request) == (
        "js:() => document.body && (document.body.innerText || '').trim().length >= 500"
    )
    assert (
        _browser_document_content(
            '<html><body><pre>{"value":"&lt;job&gt;"}</pre></body></html>',
            "application/json",
        )
        == '{"value":"<job>"}'
    )
    with pytest.raises(ValueError, match="wait_for_min_text_chars"):
        WebCrawlRequest(
            url="https://example.com/jobs",
            wait_for_min_text_chars=0,
        )


def test_browser_document_compacts_non_importable_payload_before_size_limit() -> None:
    html = (
        "<html><body><script>"
        + "x" * 10_000
        + "</script><article class='job-card' data-id='J-1'>Engineer</article>"
        + "</body></html>"
    )

    compact = _bounded_browser_document_content(
        html,
        "text/html",
        max_response_bytes=500,
        captured_json_available=False,
    )
    captured_only = _bounded_browser_document_content(
        "<html><body>" + "visible" * 1_000 + "</body></html>",
        "text/html",
        max_response_bytes=200,
        captured_json_available=True,
    )

    assert compact is not None
    assert len(compact) <= 500
    assert b"job-card" in compact
    assert b"<script" not in compact
    assert captured_only is not None
    assert len(captured_only) <= 200
    assert b"captured-json-only" in captured_only


def test_crawl4ai_observes_only_allowlisted_get_json_endpoints() -> None:
    class _Context:
        async def route(self, _pattern, handler) -> None:
            self.handler = handler

        async def unroute(self, _pattern, _handler) -> None:
            return None

    class _Page:
        def __init__(self) -> None:
            self.listeners = {}

        async def add_init_script(self, _script) -> None:
            return None

        def on(self, event, handler) -> None:
            self.listeners[event] = handler

        def remove_listener(self, event, handler) -> None:
            assert self.listeners[event] is handler
            self.listeners.pop(event)

    crawler = Crawl4AIPageCrawler(
        default_timeout_seconds=1,
        default_max_response_bytes=1024,
    )
    page = _Page()
    context = _Context()
    config = SimpleNamespace(
        shared_data={
            "allowed_domains": ("example.com",),
            "blocked_domains": (),
            "allowed_ports": (80, 443),
            "discover_json_endpoints": True,
            "capture_json_responses": True,
        }
    )

    async def run() -> None:
        def response(
            url: str,
            *,
            method: str,
            body: bytes,
            request_json: dict[str, object] | None = None,
        ):
            async def read_body() -> bytes:
                return body

            return SimpleNamespace(
                url=url,
                status=200,
                headers={"content-type": "application/json"},
                request=SimpleNamespace(
                    method=method,
                    post_data=(
                        json.dumps(request_json, ensure_ascii=False)
                        if request_json is not None
                        else None
                    ),
                    post_data_json=request_json,
                ),
                body=read_body,
            )

        await crawler._install_request_guard(page, context=context, config=config)
        observer = page.listeners["response"]
        observer(
            response(
                (
                    "https://jobs.example.com/api/jobs?page=1&"
                    "access_token=do-not-persist&X-Amz-Signature=signed&state=open"
                ),
                method="GET",
                body=b'{"jobs":[{"id":"J-1"}]}',
            )
        )
        observer(
            response(
                "https://analytics.example.net/api/events",
                method="GET",
                body=b'{"event":"view"}',
            )
        )
        observer(
            response(
                "https://jobs.example.com/api/search",
                method="POST",
                body=b'{"positions":[{"id":"P-1"}]}',
                request_json={
                    "pageNum": 1,
                    "filters": {"department": "engineering"},
                    "sessionToken": "do-not-retain",
                    "ajSessionId": "also-do-not-retain",
                },
            )
        )
        observed, captured = await crawler._remove_request_guard()
        assert observed == ("https://jobs.example.com/api/jobs?page=1&state=open",)
        assert [item.request_method for item in captured] == ["GET", "POST"]
        assert [item.url for item in captured] == [
            "https://jobs.example.com/api/jobs?page=1&state=open",
            "https://jobs.example.com/api/search",
        ]
        assert captured[0].content == b'{"jobs":[{"id":"J-1"}]}'
        assert captured[1].request_json == {
            "pageNum": 1,
            "filters": {"department": "engineering"},
        }
        assert page.listeners == {}

    asyncio.run(run())


def test_crawl4ai_rewrites_only_matching_json_post_page_number() -> None:
    class _Context:
        async def route(self, _pattern, handler) -> None:
            self.handler = handler

        async def unroute(self, _pattern, _handler) -> None:
            return None

    class _Page:
        async def add_init_script(self, _script) -> None:
            return None

    class _Request:
        resource_type = "fetch"

        def __init__(self, *, url: str, payload: dict[str, object]) -> None:
            self.url = url
            self.method = "POST"
            self.post_data_json = payload
            self.post_data = json.dumps(payload, ensure_ascii=False)

        def is_navigation_request(self) -> bool:
            return False

    class _Route:
        def __init__(self, request: _Request) -> None:
            self.request = request
            self.aborted = False
            self.post_data: str | None = None

        async def abort(self) -> None:
            self.aborted = True

        async def continue_(self, *, post_data: str | None = None) -> None:
            self.post_data = post_data

    crawler = Crawl4AIPageCrawler(
        default_timeout_seconds=1,
        default_max_response_bytes=1024,
    )
    crawler._validate_public_destination = AsyncMock()
    page = _Page()
    context = _Context()
    config = SimpleNamespace(
        shared_data={
            "allowed_domains": ("jobs.example.com",),
            "blocked_domains": (),
            "allowed_ports": (80, 443),
            "browser_json_page_rewrite": BrowserJsonPageRewrite(
                request_path="/api/positions",
                request_query=(("recruitType", "campus"),),
                body_page_path="$.pageNum",
                page_number=2,
            ),
        }
    )

    async def run() -> None:
        await crawler._install_request_guard(page, context=context, config=config)
        matching = _Route(
            _Request(
                url=("https://jobs.example.com/api/positions?recruitType=campus"),
                payload={
                    "pageNum": 1,
                    "pageSize": 10,
                    "filters": {"department": "engineering"},
                },
            )
        )
        await context.handler(matching)
        assert matching.aborted is False
        assert json.loads(matching.post_data or "{}") == {
            "pageNum": 2,
            "pageSize": 10,
            "filters": {"department": "engineering"},
        }

        unrelated = _Route(
            _Request(
                url="https://jobs.example.com/api/filters",
                payload={"pageNum": 1},
            )
        )
        await context.handler(unrelated)
        assert unrelated.aborted is False
        assert unrelated.post_data is None
        await crawler._remove_request_guard()

    asyncio.run(run())


def test_crawl4ai_captures_large_job_pages_without_exceeding_total_budget() -> None:
    class _Context:
        async def route(self, _pattern, _handler) -> None:
            return None

        async def unroute(self, _pattern, _handler) -> None:
            return None

    class _Page:
        def __init__(self) -> None:
            self.listeners = {}

        async def add_init_script(self, _script) -> None:
            return None

        def on(self, event, handler) -> None:
            self.listeners[event] = handler

        def remove_listener(self, event, handler) -> None:
            assert self.listeners[event] is handler
            self.listeners.pop(event)

    def response(url: str, body: bytes):
        async def read_body() -> bytes:
            return body

        return SimpleNamespace(
            url=url,
            status=200,
            headers={"content-type": "application/json"},
            request=SimpleNamespace(method="GET", post_data=None),
            body=read_body,
        )

    crawler = Crawl4AIPageCrawler(
        default_timeout_seconds=1,
        default_max_response_bytes=2 * 1024 * 1024,
    )
    page = _Page()
    config = SimpleNamespace(
        shared_data={
            "allowed_domains": ("jobs.example.com",),
            "blocked_domains": (),
            "allowed_ports": (80, 443),
            "capture_json_responses": True,
            "max_json_capture_bytes": 2 * 1024 * 1024,
        }
    )
    accepted = b'{"jobs":"' + b"x" * (900 * 1024) + b'"}'
    oversized = b'{"jobs":"' + b"x" * (3 * 1024 * 1024) + b'"}'

    async def run() -> None:
        await crawler._install_request_guard(page, context=_Context(), config=config)
        observer = page.listeners["response"]
        observer(response("https://jobs.example.com/api/large", accepted))
        observer(response("https://jobs.example.com/api/too-large", oversized))
        _, captured = await crawler._remove_request_guard()
        assert len(captured) == 1
        assert captured[0].url == "https://jobs.example.com/api/large"
        assert captured[0].content == accepted

    asyncio.run(run())


def test_browser_pagination_sessions_are_scoped_to_target_and_domain_policy() -> None:
    first_page = BrowserJsonPageRewrite(
        request_path="/api/jobs",
        request_query=(("portal", "social"),),
        body_page_path="$.offset",
        page_number=0,
    )
    next_page = BrowserJsonPageRewrite(
        request_path="/api/jobs",
        request_query=(("portal", "social"),),
        body_page_path="$.offset",
        page_number=200,
    )

    def session_id(
        rewrite: BrowserJsonPageRewrite,
        *,
        allowed: tuple[str, ...] = ("jobs.example.com",),
        blocked: tuple[str, ...] = (),
        listing: str = "https://jobs.example.com/openings",
    ) -> str:
        return _browser_pagination_session_id(
            listing,
            rewrite,
            allowed_domains=allowed,
            blocked_domains=blocked,
            allowed_ports=frozenset({80, 443}),
        )

    assert session_id(first_page) == session_id(next_page)
    assert session_id(first_page) != session_id(
        first_page,
        allowed=("example.com",),
    )
    assert session_id(first_page) != session_id(
        first_page,
        blocked=("blocked.example.com",),
    )
    assert session_id(first_page) != session_id(
        first_page,
        listing="https://jobs.example.com/campus",
    )


def test_browser_pagination_replay_restores_validated_public_filter_template() -> None:
    class _Context:
        async def route(self, _pattern, handler) -> None:
            self.handler = handler

        async def unroute(self, _pattern, _handler) -> None:
            return None

    class _Page:
        async def add_init_script(self, _script) -> None:
            return None

    class _Request:
        resource_type = "fetch"
        method = "POST"

        def __init__(self, *, portal: str = "social") -> None:
            self.url = (
                "https://jobs.example.com/api/jobs?categories=engineering"
                f"&portal={portal}&offset=10&limit=10"
            )
            self.post_data = json.dumps(
                {"offset": 10, "limit": 10, "categories": ["engineering"]}
            )

        def is_navigation_request(self) -> bool:
            return False

    class _Route:
        def __init__(self, request: _Request) -> None:
            self.request = request
            self.options: dict[str, str] = {}

        async def abort(self) -> None:
            raise AssertionError("a safe same-domain request must not be aborted")

        async def continue_(self, **options: str) -> None:
            self.options = options

    crawler = Crawl4AIPageCrawler(
        default_timeout_seconds=1,
        default_max_response_bytes=1024,
    )
    crawler._validate_public_destination = AsyncMock()
    context = _Context()
    config = SimpleNamespace(
        shared_data={
            "allowed_domains": ("jobs.example.com",),
            "blocked_domains": (),
            "allowed_ports": (80, 443),
            "browser_json_page_rewrite": BrowserJsonPageRewrite(
                request_path="/api/jobs",
                request_query=(("categories", ""), ("portal", "social")),
                body_page_path="$.offset",
                body_page_size_path="$.limit",
                page_number=200,
                query_page_param="offset",
                query_page_size_param="limit",
                page_size=200,
            ),
            "browser_json_replay": _BrowserPaginationReplay(
                request_template={"offset": 0, "limit": 10, "categories": []},
            ),
        }
    )

    async def run() -> None:
        await crawler._install_request_guard(_Page(), context=context, config=config)
        compatible = _Route(_Request())
        await context.handler(compatible)
        assert parse_qs(
            urlsplit(compatible.options["url"]).query,
            keep_blank_values=True,
        ) == {
            "categories": [""],
            "portal": ["social"],
            "offset": ["200"],
            "limit": ["200"],
        }
        assert json.loads(compatible.options["post_data"]) == {
            "offset": 200,
            "limit": 200,
            "categories": [],
        }

        other_portal = _Route(_Request(portal="campus"))
        await context.handler(other_portal)
        assert other_portal.options == {}
        await crawler._remove_request_guard()

    asyncio.run(run())


@pytest.mark.parametrize("method", ["GET", "POST"])
def test_crawl4ai_rewrites_query_and_nested_pagination(method: str) -> None:
    class _Context:
        async def route(self, _pattern, handler) -> None:
            self.handler = handler

        async def unroute(self, _pattern, _handler) -> None:
            return None

    class _Page:
        async def add_init_script(self, _script) -> None:
            return None

    class _Request:
        resource_type = "fetch"

        def __init__(self) -> None:
            self.url = (
                "https://jobs.example.com/api/positions?offset=0&limit=10&portal_type=2"
            )
            self.method = method
            self.post_data = (
                json.dumps({"pagination": {"offset": 0, "limit": 10}})
                if method == "POST"
                else None
            )

        def is_navigation_request(self) -> bool:
            return False

    class _Route:
        def __init__(self) -> None:
            self.request = _Request()
            self.aborted = False
            self.options: dict[str, str] = {}

        async def abort(self) -> None:
            self.aborted = True

        async def continue_(self, **options: str) -> None:
            self.options = options

    crawler = Crawl4AIPageCrawler(
        default_timeout_seconds=1,
        default_max_response_bytes=1024,
    )
    crawler._validate_public_destination = AsyncMock()
    context = _Context()
    config = SimpleNamespace(
        shared_data={
            "allowed_domains": ("jobs.example.com",),
            "blocked_domains": (),
            "allowed_ports": (80, 443),
            "browser_json_page_rewrite": BrowserJsonPageRewrite(
                request_path="/api/positions",
                request_query=(("portal_type", "2"),),
                request_method=method,
                body_page_path="$.pagination.offset" if method == "POST" else None,
                page_number=100,
                query_page_param="offset",
                query_page_size_param="limit",
                body_page_size_path=(
                    "$.pagination.limit" if method == "POST" else None
                ),
                page_size=100,
            ),
        }
    )

    async def run() -> None:
        await crawler._install_request_guard(_Page(), context=context, config=config)
        route = _Route()
        await context.handler(route)
        assert route.aborted is False
        assert parse_qs(urlsplit(route.options["url"]).query) == {
            "offset": ["100"],
            "limit": ["100"],
            "portal_type": ["2"],
        }
        if method == "POST":
            assert json.loads(route.options["post_data"]) == {
                "pagination": {"offset": 100, "limit": 100}
            }
        else:
            assert "post_data" not in route.options
        await crawler._remove_request_guard()

    asyncio.run(run())


def test_crawl4ai_guard_cleanup_failure_fails_closed() -> None:
    class _FailingContext:
        async def unroute(self, _pattern, _handler) -> None:
            raise RuntimeError("route cleanup failed")

    async def guard(_route) -> None:
        return None

    crawler = Crawl4AIPageCrawler(
        default_timeout_seconds=1,
        default_max_response_bytes=1024,
    )
    active = (_FailingContext(), guard)
    crawler._active_request_guard = active

    async def run() -> None:
        with pytest.raises(RuntimeError, match="route cleanup failed"):
            await crawler._remove_request_guard()
        assert crawler._active_request_guard is active

    asyncio.run(run())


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
        resolver=_public_address_resolver,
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


async def _public_address_resolver(
    _host: str,
    _port: int,
) -> tuple[str, ...]:
    return ("93.184.216.34",)
