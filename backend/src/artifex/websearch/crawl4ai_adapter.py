"""Crawl4AI adapter kept behind the shared :mod:`artifex.websearch` facade."""

from __future__ import annotations

import asyncio
from collections.abc import Awaitable, Callable
from contextlib import suppress
from copy import deepcopy
from dataclasses import dataclass
from datetime import UTC, datetime
from hashlib import sha256
import json
import re
from time import monotonic
from typing import Any
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

from crawl4ai import (
    AsyncWebCrawler,
    BrowserConfig,
    CacheMode,
    CrawlerRunConfig,
    ProxyConfig,
)
from bs4 import BeautifulSoup, Comment, Tag
from playwright.async_api import (
    BrowserContext,
    Error as PlaywrightError,
    Page,
    Request,
    Response,
    Route,
)

from artifex.websearch.models import (
    BrowserJsonPageRewrite,
    ObservedJsonResponse,
    WebCrawlRequest,
    WebFetchError,
    WebFetchResponse,
)
from artifex.websearch.security import (
    DEFAULT_FAKE_IP_CIDRS,
    normalize_http_url,
    validate_public_host,
)


_USER_AGENT = "ARTIFEX-WebSearch/1.0"
_BLOCKED_RESOURCE_TYPES = frozenset({"image", "media", "font"})
_MAX_OBSERVED_JSON_RESPONSES = 20
_MAX_OBSERVED_JSON_RESPONSE_BYTES = 2 * 1024 * 1024
_MAX_OBSERVED_JSON_REQUEST_BYTES = 64 * 1024
_MAX_BROWSER_PAGINATION_SESSIONS = 8
_BROWSER_PAGINATION_SESSION_TTL_SECONDS = 300
_NEXT_PAGINATION_CONTROL = (
    '[aria-label="下一页"], [aria-label="Next" i], '
    '[aria-label="Next page" i], [title="下一页"], '
    '[title="Next" i], [title="Next page" i], [rel="next"], '
    '[class*="pagination-next"]:not([class*="jump"]), '
    '[class*="pagination__next"], [class*="pager-next"], '
    '[class*="pager__next"]'
)
_SENSITIVE_QUERY_KEY_RE = re.compile(
    r"cookie|authorization|token|secret|password|api[_-]?key|signature|credential|session",
    re.IGNORECASE,
)


@dataclass(slots=True)
class _BrowserPaginationSession:
    session_id: str
    page: Page
    context: BrowserContext
    request_template: dict[str, object] | None
    last_page_number: int
    updated_at: float


@dataclass(frozen=True, slots=True)
class _BrowserPaginationReplay:
    request_template: dict[str, object] | None


class _BrowserPaginationReplayUnavailable(RuntimeError):
    """The original page has no safe reusable next-page interaction."""


class Crawl4AIPageCrawler:
    """Own one reusable Crawl4AI browser with fail-closed request routing.

    The adapter accepts no caller-provided JavaScript or browser credentials.
    Every browser request is checked for a public destination; top-level
    navigation is additionally constrained to the caller's domain allowlist.
    """

    def __init__(
        self,
        *,
        default_timeout_seconds: float,
        default_max_response_bytes: int,
        allow_fake_ip_proxy: bool = False,
        fake_ip_cidrs: tuple[str, ...] = DEFAULT_FAKE_IP_CIDRS,
        proxy_url: str | None = None,
    ) -> None:
        self._default_timeout_seconds = default_timeout_seconds
        self._default_max_response_bytes = default_max_response_bytes
        self._allow_fake_ip_proxy = allow_fake_ip_proxy
        self._fake_ip_cidrs = fake_ip_cidrs
        self._proxy_url = proxy_url
        self._crawler: AsyncWebCrawler | None = None
        self._start_lock = asyncio.Lock()
        # Crawl4AI reuses browser contexts. Serializing crawls lets us install a
        # request-specific context route without one source's allowlist leaking
        # into another concurrent crawl.
        self._crawl_lock = asyncio.Lock()
        self._active_request_guard: (
            tuple[
                BrowserContext,
                Callable[[Route], Awaitable[None]],
            ]
            | None
        ) = None
        self._active_response_observer: (
            tuple[
                Page,
                Callable[[Response], None],
                set[asyncio.Task[None]],
            ]
            | None
        ) = None
        self._active_observed_json_endpoints: list[str] | None = None
        self._active_observed_json_responses: list[ObservedJsonResponse] | None = None
        self._pagination_sessions: dict[str, _BrowserPaginationSession] = {}
        self._closed = False

    async def fetch(
        self,
        request: WebCrawlRequest,
        *,
        allowed_domains: tuple[str, ...],
        blocked_domains: tuple[str, ...],
    ) -> WebFetchResponse:
        if self._closed:
            raise RuntimeError("Crawl4AIPageCrawler is closed")
        requested_url = normalize_http_url(request.url, preserve_fragment=True)
        timeout_seconds = (
            request.total_timeout_seconds
            if request.total_timeout_seconds is not None
            else self._default_timeout_seconds
        )
        max_response_bytes = (
            request.max_response_bytes
            if request.max_response_bytes is not None
            else self._default_max_response_bytes
        )
        _enforce_domain_policy(
            requested_url,
            allowed=allowed_domains,
            blocked=blocked_domains,
        )
        await self._validate_public_destination(
            requested_url,
            allowed_ports=request.allowed_ports,
        )
        crawler = await self._ensure_started()
        page_rewrite = request.browser_json_page_rewrite
        session_id = (
            _browser_pagination_session_id(
                requested_url,
                page_rewrite,
                allowed_domains=allowed_domains,
                blocked_domains=blocked_domains,
                allowed_ports=request.allowed_ports,
            )
            if page_rewrite is not None and request.capture_json_responses
            else None
        )
        config = CrawlerRunConfig(
            cache_mode=CacheMode.BYPASS,
            session_id=session_id,
            shared_data={
                "allowed_domains": allowed_domains,
                "blocked_domains": blocked_domains,
                "allowed_ports": tuple(sorted(request.allowed_ports)),
                "discover_json_endpoints": request.discover_json_endpoints,
                "capture_json_responses": request.capture_json_responses,
                "browser_json_page_rewrite": request.browser_json_page_rewrite,
                "max_json_capture_bytes": min(max_response_bytes, 2 * 1024 * 1024),
            },
            wait_until="domcontentloaded",
            page_timeout=max(1, int(timeout_seconds * 1000)),
            wait_for=_wait_condition(request),
            wait_for_timeout=max(1, int(timeout_seconds * 1000)),
            delay_before_return_html=0.5 if request.render_javascript else 0.05,
            scan_full_page=(
                request.render_javascript and not request.capture_json_responses
            ),
            max_scroll_steps=(
                10
                if request.render_javascript and not request.capture_json_responses
                else None
            ),
            flatten_shadow_dom=request.render_javascript,
            remove_overlay_elements=True,
            remove_consent_popups=True,
            exclude_external_links=True,
            exclude_social_media_links=True,
            exclude_external_images=True,
            exclude_all_images=True,
            check_robots_txt=request.check_robots_txt,
            user_agent=_USER_AGENT,
            max_retries=0,
            verbose=False,
        )
        observed_json_endpoints: tuple[str, ...] = ()
        observed_json_responses: tuple[ObservedJsonResponse, ...] = ()
        try:
            async with asyncio.timeout(timeout_seconds):
                async with self._crawl_lock:
                    existing = (
                        self._pagination_sessions.get(session_id)
                        if session_id is not None
                        else None
                    )
                    if existing is not None and page_rewrite is not None:
                        if (
                            page_rewrite.page_number > existing.last_page_number
                            and monotonic() - existing.updated_at
                            < _BROWSER_PAGINATION_SESSION_TTL_SECONDS
                            and not existing.page.is_closed()
                        ):
                            try:
                                replay = await self._replay_pagination_session(
                                    existing,
                                    requested_url=requested_url,
                                    config=config,
                                    rewrite=page_rewrite,
                                    timeout_seconds=timeout_seconds,
                                    allowed_domains=allowed_domains,
                                    blocked_domains=blocked_domains,
                                    allowed_ports=request.allowed_ports,
                                )
                            except _BrowserPaginationReplayUnavailable:
                                await self._discard_pagination_session(
                                    crawler,
                                    existing,
                                )
                            else:
                                return replay
                        else:
                            await self._discard_pagination_session(crawler, existing)
                    try:
                        result = await crawler.arun(url=requested_url, config=config)
                    finally:
                        session_page = (
                            _crawler_session_page(crawler, session_id)
                            if session_id is not None
                            else None
                        )
                        if session_page is not None:
                            await session_page.route(
                                "**/*",
                                _abort_suspended_pagination_request,
                            )
                        (
                            observed_json_endpoints,
                            observed_json_responses,
                        ) = await self._remove_request_guard()
                    if session_id is not None and page_rewrite is not None:
                        await self._remember_pagination_session(
                            crawler,
                            session_id=session_id,
                            page_rewrite=page_rewrite,
                            responses=observed_json_responses,
                            result_succeeded=bool(result.success),
                        )
        except TimeoutError as error:
            raise WebFetchError(
                "Crawl4AI crawl exceeded its total timeout",
                code="CRAWL4AI_TOTAL_TIMEOUT",
                retryable=True,
            ) from error
        except WebFetchError:
            raise
        except Exception as error:
            raise WebFetchError(
                f"Crawl4AI crawl failed: {type(error).__name__}",
                code="CRAWL4AI_FAILED",
                retryable=True,
            ) from error

        headers = {
            str(key).casefold(): str(value)
            for key, value in (result.response_headers or {}).items()
            if str(key).casefold()
            in {
                "content-length",
                "content-type",
                "etag",
                "last-modified",
                "retry-after",
            }
        }
        if not result.success:
            status_code = _optional_int(result.redirected_status_code) or _optional_int(
                result.status_code
            )
            raise WebFetchError(
                f"Crawl4AI crawl failed: {result.error_message or 'unknown error'}",
                code=(
                    f"HTTP_{status_code}"
                    if status_code is not None
                    else "CRAWL4AI_FAILED"
                ),
                retryable=(
                    status_code == 429
                    or (status_code is not None and 500 <= status_code <= 599)
                ),
                status_code=status_code,
                retry_after=_bounded_header(headers.get("retry-after")),
            )

        final_url = normalize_http_url(
            str(result.redirected_url or result.url or requested_url),
            preserve_fragment=True,
        )
        _enforce_domain_policy(
            final_url,
            allowed=allowed_domains,
            blocked=blocked_domains,
        )
        await self._validate_public_destination(
            final_url,
            allowed_ports=request.allowed_ports,
        )
        status_code = _optional_int(result.redirected_status_code) or _optional_int(
            result.status_code
        )
        if status_code is None:
            status_code = 200
        content_type = _media_type(headers.get("content-type")) or "text/html"
        html = str(result.html or "")
        content = _bounded_browser_document_content(
            html,
            content_type,
            max_response_bytes=max_response_bytes,
            captured_json_available=bool(observed_json_responses),
        )
        if content is None:
            raise WebFetchError(
                "Crawl4AI response exceeds the size limit",
                code="RESPONSE_TOO_LARGE",
                status_code=status_code,
            )
        return WebFetchResponse(
            requested_url=requested_url,
            final_url=final_url,
            fetched_at=datetime.now(UTC),
            status_code=status_code,
            content_type=content_type,
            headers=headers,
            content=content,
            content_digest=f"sha256:{sha256(content).hexdigest()}",
            etag=_bounded_header(headers.get("etag")),
            last_modified=_bounded_header(headers.get("last-modified")),
            redirect_chain=((requested_url,) if final_url != requested_url else ()),
            outcome=("success" if 200 <= status_code <= 299 else "http_state"),
            observed_json_endpoints=observed_json_endpoints,
            observed_json_responses=observed_json_responses,
        )

    async def _remember_pagination_session(
        self,
        crawler: AsyncWebCrawler,
        *,
        session_id: str,
        page_rewrite: BrowserJsonPageRewrite,
        responses: tuple[ObservedJsonResponse, ...],
        result_succeeded: bool,
    ) -> None:
        page = _crawler_session_page(crawler, session_id)
        if page is None:
            return
        matches = tuple(
            response
            for response in responses
            if _observed_response_matches_rewrite(response, page_rewrite)
        )
        response = max(matches, key=lambda item: len(item.content), default=None)
        if (
            not result_succeeded
            or response is None
            or (page_rewrite.request_method == "POST" and response.request_json is None)
        ):
            await crawler.crawler_strategy.browser_manager.kill_session(session_id)
            return
        self._pagination_sessions[session_id] = _BrowserPaginationSession(
            session_id=session_id,
            page=page,
            context=page.context,
            request_template=(
                deepcopy(response.request_json)
                if response.request_json is not None
                else None
            ),
            last_page_number=page_rewrite.page_number,
            updated_at=monotonic(),
        )
        while len(self._pagination_sessions) > _MAX_BROWSER_PAGINATION_SESSIONS:
            oldest = min(
                self._pagination_sessions.values(),
                key=lambda item: item.updated_at,
            )
            await self._discard_pagination_session(crawler, oldest)

    async def _discard_pagination_session(
        self,
        crawler: AsyncWebCrawler,
        session: _BrowserPaginationSession,
    ) -> None:
        self._pagination_sessions.pop(session.session_id, None)
        await crawler.crawler_strategy.browser_manager.kill_session(session.session_id)

    async def _replay_pagination_session(
        self,
        session: _BrowserPaginationSession,
        *,
        requested_url: str,
        config: CrawlerRunConfig,
        rewrite: BrowserJsonPageRewrite,
        timeout_seconds: float,
        allowed_domains: tuple[str, ...],
        blocked_domains: tuple[str, ...],
        allowed_ports: frozenset[int],
    ) -> WebFetchResponse:
        page = session.page
        config.shared_data["browser_json_replay"] = _BrowserPaginationReplay(
            request_template=session.request_template,
        )
        observed_json_endpoints: tuple[str, ...] = ()
        observed_json_responses: tuple[ObservedJsonResponse, ...] = ()
        await self._install_request_guard(page, context=session.context, config=config)
        try:
            await page.unroute("**/*", _abort_suspended_pagination_request)
            control = page.locator(_NEXT_PAGINATION_CONTROL).first
            if await control.count() == 0:
                raise _BrowserPaginationReplayUnavailable(
                    "the public listing has no reusable next-page control"
                )
            try:
                async with page.expect_response(
                    lambda response: _playwright_response_matches_rewrite(
                        response,
                        rewrite,
                    ),
                    timeout=max(1, int(timeout_seconds * 1000)),
                ) as pending:
                    await control.click(timeout=min(3500, int(timeout_seconds * 1000)))
                response = await pending.value
                await response.body()
            except PlaywrightError as error:
                raise _BrowserPaginationReplayUnavailable(
                    "the public listing cannot replay its native pagination control"
                ) from error
        finally:
            try:
                await page.route("**/*", _abort_suspended_pagination_request)
            finally:
                (
                    observed_json_endpoints,
                    observed_json_responses,
                ) = await self._remove_request_guard()

        matches = tuple(
            response
            for response in observed_json_responses
            if _observed_response_matches_rewrite(response, rewrite)
        )
        if not matches:
            raise _BrowserPaginationReplayUnavailable(
                "the public listing did not return its expected next-page response"
            )
        final_url = normalize_http_url(page.url, preserve_fragment=True)
        _enforce_domain_policy(
            final_url,
            allowed=allowed_domains,
            blocked=blocked_domains,
        )
        await self._validate_public_destination(final_url, allowed_ports=allowed_ports)
        session.last_page_number = rewrite.page_number
        session.updated_at = monotonic()
        content = b'<html><body data-artifex="captured-json-only"></body></html>'
        return WebFetchResponse(
            requested_url=requested_url,
            final_url=final_url,
            fetched_at=datetime.now(UTC),
            status_code=200,
            content_type="text/html",
            headers={"content-type": "text/html"},
            content=content,
            content_digest=f"sha256:{sha256(content).hexdigest()}",
            etag=None,
            last_modified=None,
            redirect_chain=((requested_url,) if final_url != requested_url else ()),
            outcome="success",
            observed_json_endpoints=observed_json_endpoints,
            observed_json_responses=matches,
        )

    async def close(self) -> None:
        if self._closed:
            return
        self._closed = True
        self._pagination_sessions.clear()
        async with self._start_lock:
            crawler = self._crawler
            self._crawler = None
        if crawler is not None:
            await crawler.close()

    async def _ensure_started(self) -> AsyncWebCrawler:
        if self._crawler is not None:
            return self._crawler
        async with self._start_lock:
            if self._crawler is not None:
                return self._crawler
            browser_config = BrowserConfig(
                browser_type="chromium",
                headless=True,
                browser_mode="dedicated",
                use_persistent_context=False,
                accept_downloads=False,
                storage_state=None,
                ignore_https_errors=False,
                java_script_enabled=True,
                verbose=False,
                cookies=[],
                headers={"User-Agent": _USER_AGENT},
                # text_mode disables JavaScript in Crawl4AI 0.9.x, so resource
                # blocking is handled by our route guard instead.
                text_mode=False,
                light_mode=True,
                proxy_config=(
                    ProxyConfig.from_string(self._proxy_url)
                    if self._proxy_url is not None
                    else None
                ),
                enable_stealth=False,
                avoid_ads=True,
                memory_saving_mode=True,
                max_pages_before_recycle=500,
            )
            crawler = AsyncWebCrawler(config=browser_config)
            crawler.crawler_strategy.set_hook(
                "on_page_context_created",
                self._install_request_guard,
            )
            try:
                await crawler.start()
            except Exception as error:
                with suppress(Exception):
                    await crawler.close()
                raise WebFetchError(
                    "Crawl4AI browser is not ready; run crawl4ai-setup",
                    code="CRAWL4AI_NOT_READY",
                ) from error
            self._crawler = crawler
            return crawler

    async def _install_request_guard(
        self,
        page: Page,
        *,
        context: BrowserContext,
        config: CrawlerRunConfig,
        **_kwargs: object,
    ) -> Page:
        shared = config.shared_data if isinstance(config.shared_data, dict) else {}
        allowed_domains = tuple(str(item) for item in shared.get("allowed_domains", ()))
        blocked_domains = tuple(str(item) for item in shared.get("blocked_domains", ()))
        allowed_ports = frozenset(
            int(item) for item in shared.get("allowed_ports", (80, 443))
        )
        page_rewrite = shared.get("browser_json_page_rewrite")
        if not isinstance(page_rewrite, BrowserJsonPageRewrite):
            page_rewrite = None
        page_replay = shared.get("browser_json_replay")
        if not isinstance(page_replay, _BrowserPaginationReplay):
            page_replay = None

        async def guard(route: Route) -> None:
            browser_request = route.request
            if browser_request.resource_type in _BLOCKED_RESOURCE_TYPES:
                await route.abort()
                return
            try:
                candidate = normalize_http_url(browser_request.url)
                if browser_request.is_navigation_request():
                    _enforce_domain_policy(
                        candidate,
                        allowed=allowed_domains,
                        blocked=blocked_domains,
                    )
                await self._validate_public_destination(
                    candidate,
                    allowed_ports=allowed_ports,
                )
            except Exception:
                await route.abort()
                return
            if page_rewrite is not None and (
                _matches_page_rewrite(
                    browser_request,
                    candidate,
                    page_rewrite,
                )
                or (
                    page_replay is not None
                    and _matches_replay_with_expanded_empty_filters(
                        browser_request,
                        candidate,
                        page_rewrite,
                    )
                )
            ):
                try:
                    options: dict[str, str] = {}
                    if (
                        page_rewrite.query_page_param is not None
                        or page_rewrite.query_page_size_param is not None
                        or page_replay is not None
                    ):
                        options["url"] = _rewrite_pagination_query(
                            candidate,
                            page_rewrite,
                            restore_static_query=page_replay is not None,
                        )
                    if (
                        page_rewrite.body_page_path is not None
                        or page_rewrite.body_page_size_path is not None
                    ):
                        post_data_raw = browser_request.post_data
                        if (
                            post_data_raw is None
                            or len(post_data_raw.encode("utf-8"))
                            > _MAX_OBSERVED_JSON_REQUEST_BYTES
                        ):
                            raise ValueError(
                                "matching browser request body is unavailable"
                            )
                        payload = (
                            page_replay.request_template
                            if page_replay is not None
                            and page_replay.request_template is not None
                            else json.loads(post_data_raw)
                        )
                        options["post_data"] = _rewrite_json_page_number(
                            payload,
                            page_rewrite,
                        )
                except (json.JSONDecodeError, TypeError, ValueError):
                    await route.abort()
                    return
                await route.continue_(**options)
                return
            await route.continue_()

        if self._active_request_guard is not None:
            raise RuntimeError("Crawl4AI request guard is already active")
        # Prevent a page from registering a service worker whose own fetches
        # could bypass Playwright routing. The crawler uses an ephemeral,
        # credential-free browser context.
        await page.add_init_script(
            """
            Object.defineProperty(Navigator.prototype, "serviceWorker", {
              configurable: false,
              get: () => undefined
            });
            """
        )
        await context.route("**/*", guard)
        self._active_request_guard = (context, guard)
        discover_json_endpoints = bool(shared.get("discover_json_endpoints"))
        capture_json_responses = bool(shared.get("capture_json_responses"))
        if discover_json_endpoints or capture_json_responses:
            observed: list[str] = []
            captured: list[ObservedJsonResponse] = []
            capture_bytes = 0
            max_capture_bytes = max(
                1,
                int(shared.get("max_json_capture_bytes", 2 * 1024 * 1024)),
            )

            async def observe_json_response(response: Response) -> None:
                nonlocal capture_bytes
                try:
                    method = response.request.method.upper()
                    if method not in {"GET", "POST"}:
                        return
                    if not 200 <= response.status < 300:
                        return
                    content_type = str(response.headers.get("content-type") or "")
                    if "json" not in content_type.casefold():
                        return
                    candidate = normalize_http_url(response.url)
                    _enforce_domain_policy(
                        candidate,
                        allowed=allowed_domains,
                        blocked=blocked_domains,
                    )
                    candidate = _sanitize_observed_endpoint_url(candidate)
                except Exception:
                    return
                if (
                    discover_json_endpoints
                    and method == "GET"
                    and len(observed) < _MAX_OBSERVED_JSON_RESPONSES
                    and candidate not in observed
                ):
                    observed.append(candidate)
                if (
                    not capture_json_responses
                    or len(captured) >= _MAX_OBSERVED_JSON_RESPONSES
                    or capture_bytes >= max_capture_bytes
                ):
                    return
                try:
                    async with asyncio.timeout(2):
                        body = await response.body()
                except Exception:
                    return
                if (
                    not body
                    or len(body) > _MAX_OBSERVED_JSON_RESPONSE_BYTES
                    or capture_bytes + len(body) > max_capture_bytes
                ):
                    return
                capture_bytes += len(body)
                captured.append(
                    ObservedJsonResponse(
                        url=candidate,
                        request_method=method,
                        status_code=response.status,
                        content_type=_media_type(content_type),
                        content=body,
                        content_digest=f"sha256:{sha256(body).hexdigest()}",
                        request_json=_bounded_request_json(response.request),
                    )
                )

            tasks: set[asyncio.Task[None]] = set()

            def schedule_json_response_observation(response: Response) -> None:
                task = asyncio.create_task(observe_json_response(response))
                tasks.add(task)
                task.add_done_callback(tasks.discard)

            page.on("response", schedule_json_response_observation)
            self._active_response_observer = (
                page,
                schedule_json_response_observation,
                tasks,
            )
            self._active_observed_json_endpoints = observed
            self._active_observed_json_responses = captured
        return page

    async def _remove_request_guard(
        self,
    ) -> tuple[tuple[str, ...], tuple[ObservedJsonResponse, ...]]:
        active = self._active_request_guard
        if active is None:
            return (), ()
        context, guard = active
        cleanup = asyncio.create_task(context.unroute("**/*", guard))
        try:
            await asyncio.shield(cleanup)
        except asyncio.CancelledError:
            # Finish removing the shared-context route before releasing the
            # serialization lock. A stale route must never govern the next
            # source crawl.
            with suppress(Exception):
                await cleanup
            raise
        except Exception:
            # Keep the guard marked active so the next crawl fails closed, and
            # fail this crawl too: returning content while cleanup is uncertain
            # could let a later request inherit the wrong domain policy.
            raise
        response_observer = self._active_response_observer
        if response_observer is not None:
            page, observer, tasks = response_observer
            page.remove_listener("response", observer)
            if tasks:
                await asyncio.gather(*tuple(tasks), return_exceptions=True)
        observed = tuple(self._active_observed_json_endpoints or ())
        captured = tuple(self._active_observed_json_responses or ())
        self._active_request_guard = None
        self._active_response_observer = None
        self._active_observed_json_endpoints = None
        self._active_observed_json_responses = None
        return observed, captured

    async def _validate_public_destination(
        self,
        url: str,
        *,
        allowed_ports: frozenset[int],
    ) -> None:
        parsed = urlsplit(url)
        host = parsed.hostname
        if host is None:
            raise WebFetchError("web URL has no host", code="URL_HOST_MISSING")
        port = parsed.port or (443 if parsed.scheme == "https" else 80)
        if port not in allowed_ports:
            raise WebFetchError(
                "web URL uses a disallowed port",
                code="URL_PORT_NOT_ALLOWED",
            )
        await validate_public_host(
            host,
            allow_fake_ip_proxy=self._allow_fake_ip_proxy,
            fake_ip_cidrs=self._fake_ip_cidrs,
        )


def _browser_pagination_session_id(
    requested_url: str,
    rewrite: BrowserJsonPageRewrite,
    *,
    allowed_domains: tuple[str, ...],
    blocked_domains: tuple[str, ...],
    allowed_ports: frozenset[int],
) -> str:
    policy = json.dumps(
        {
            "requested_url": requested_url,
            "request_path": rewrite.request_path,
            "request_query": rewrite.request_query,
            "request_method": rewrite.request_method,
            "allowed_domains": allowed_domains,
            "blocked_domains": blocked_domains,
            "allowed_ports": sorted(allowed_ports),
        },
        ensure_ascii=True,
        separators=(",", ":"),
        sort_keys=True,
    )
    return f"artifex-pagination-{sha256(policy.encode()).hexdigest()}"


def _crawler_session_page(
    crawler: AsyncWebCrawler,
    session_id: str,
) -> Page | None:
    active = crawler.crawler_strategy.browser_manager.sessions.get(session_id)
    return active[1] if active is not None else None


async def _abort_suspended_pagination_request(route: Route) -> None:
    await route.abort()


def _observed_response_matches_rewrite(
    response: ObservedJsonResponse,
    rewrite: BrowserJsonPageRewrite,
) -> bool:
    if response.request_method != rewrite.request_method:
        return False
    parsed = urlsplit(response.url)
    if parsed.path != rewrite.request_path:
        return False
    query = dict(parse_qsl(parsed.query, keep_blank_values=True))
    if any(query.get(key) != value for key, value in rewrite.request_query):
        return False
    if rewrite.query_page_param is not None and query.get(
        rewrite.query_page_param
    ) != str(rewrite.page_number):
        return False
    return True


def _playwright_response_matches_rewrite(
    response: Response,
    rewrite: BrowserJsonPageRewrite,
) -> bool:
    try:
        url = normalize_http_url(response.url)
        if not _matches_page_rewrite(response.request, url, rewrite):
            return False
        query = dict(parse_qsl(urlsplit(url).query, keep_blank_values=True))
        if rewrite.query_page_param is not None and query.get(
            rewrite.query_page_param
        ) != str(rewrite.page_number):
            return False
        if rewrite.body_page_path is not None:
            payload = _bounded_request_json(response.request)
            if payload is None:
                return False
            current: object = payload
            for token in rewrite.body_page_path.removeprefix("$.").split("."):
                if not isinstance(current, dict):
                    return False
                current = current.get(token)
            if str(current) != str(rewrite.page_number):
                return False
    except (TypeError, ValueError):
        return False
    return 200 <= response.status < 300


def _matches_page_rewrite(
    request: Request,
    url: str,
    rewrite: BrowserJsonPageRewrite,
) -> bool:
    if request.method.upper() != rewrite.request_method:
        return False
    parsed = urlsplit(url)
    if parsed.path != rewrite.request_path:
        return False
    query = dict(parse_qsl(parsed.query, keep_blank_values=True))
    return all(query.get(key) == value for key, value in rewrite.request_query)


def _matches_replay_with_expanded_empty_filters(
    request: Request,
    url: str,
    rewrite: BrowserJsonPageRewrite,
) -> bool:
    if request.method.upper() != rewrite.request_method:
        return False
    parsed = urlsplit(url)
    if parsed.path != rewrite.request_path:
        return False
    query = dict(parse_qsl(parsed.query, keep_blank_values=True))
    return all(
        key in query and (query[key] == value or not value)
        for key, value in rewrite.request_query
    )


def _rewrite_pagination_query(
    url: str,
    rewrite: BrowserJsonPageRewrite,
    *,
    restore_static_query: bool = False,
) -> str:
    parsed = urlsplit(url)
    query = dict(parse_qsl(parsed.query, keep_blank_values=True))
    if restore_static_query:
        query.update(rewrite.request_query)
    if rewrite.query_page_param is not None:
        query[rewrite.query_page_param] = str(rewrite.page_number)
    if rewrite.query_page_size_param is not None and rewrite.page_size is not None:
        query[rewrite.query_page_size_param] = str(rewrite.page_size)
    return urlunsplit((parsed.scheme, parsed.netloc, parsed.path, urlencode(query), ""))


def _rewrite_json_page_number(
    payload: object,
    rewrite: BrowserJsonPageRewrite,
) -> str:
    if not isinstance(payload, dict):
        raise ValueError("matching browser request has no JSON object body")
    updated = deepcopy(payload)
    assignments = (
        (rewrite.body_page_path, rewrite.page_number),
        (rewrite.body_page_size_path, rewrite.page_size),
    )
    for path, value in assignments:
        if path is None or value is None:
            continue
        current: dict[str, object] = updated
        tokens = path.removeprefix("$.").split(".")
        for token in tokens[:-1]:
            nested = current.get(token)
            if not isinstance(nested, dict):
                raise ValueError("pagination body path does not resolve to an object")
            current = nested
        leaf = tokens[-1]
        if leaf not in current:
            raise ValueError("pagination body path is missing from the request")
        current[leaf] = value
    return json.dumps(updated, ensure_ascii=False, separators=(",", ":"))


_DROP_JSON_VALUE = object()


def _bounded_request_json(request: Request) -> dict[str, object] | None:
    if request.method.upper() != "POST":
        return None
    try:
        post_data = request.post_data
        if post_data is None or len(post_data.encode("utf-8")) > (
            _MAX_OBSERVED_JSON_REQUEST_BYTES
        ):
            return None
        payload = json.loads(post_data)
    except (json.JSONDecodeError, TypeError, ValueError):
        return None
    sanitized = _sanitize_request_json_value(payload)
    return sanitized if isinstance(sanitized, dict) else None


def _sanitize_request_json_value(value: object, *, depth: int = 0) -> object:
    if depth > 8:
        return _DROP_JSON_VALUE
    if value is None or isinstance(value, str | int | float | bool):
        return value
    if isinstance(value, list):
        sanitized_items = [
            _sanitize_request_json_value(item, depth=depth + 1) for item in value[:100]
        ]
        return [item for item in sanitized_items if item is not _DROP_JSON_VALUE]
    if isinstance(value, dict):
        sanitized: dict[str, object] = {}
        for raw_key, item in list(value.items())[:100]:
            key = str(raw_key)
            if not key or len(key) > 100 or _is_sensitive_query_key(key):
                continue
            clean_item = _sanitize_request_json_value(item, depth=depth + 1)
            if clean_item is not _DROP_JSON_VALUE:
                sanitized[key] = clean_item
        return sanitized
    return _DROP_JSON_VALUE


def _wait_condition(request: WebCrawlRequest) -> str | None:
    if not request.render_javascript:
        return None
    if request.wait_for_selector:
        return f"css:{request.wait_for_selector}"
    if request.wait_for_min_text_chars is not None:
        minimum = request.wait_for_min_text_chars
        return (
            "js:() => document.body && "
            f"(document.body.innerText || '').trim().length >= {minimum}"
        )
    return None


def _browser_document_content(html: str, content_type: str) -> str:
    """Recover JSON text that Chromium exposes as an HTML ``<pre>`` document."""

    if "json" not in content_type:
        return html
    soup = BeautifulSoup(html, "html.parser")
    pre = soup.select_one("body > pre")
    return pre.get_text() if pre is not None else html


def _bounded_browser_document_content(
    html: str,
    content_type: str,
    *,
    max_response_bytes: int,
    captured_json_available: bool,
) -> bytes | None:
    """Bound rendered HTML after removing non-importable browser payloads."""

    content = _browser_document_content(html, content_type).encode("utf-8")
    if len(content) <= max_response_bytes:
        return content
    if "html" in content_type:
        soup = BeautifulSoup(html, "html.parser")
        for node in soup.find_all(
            [
                "script",
                "style",
                "noscript",
                "template",
                "iframe",
                "object",
                "svg",
                "canvas",
                "picture",
                "source",
            ]
        ):
            node.decompose()
        for comment in soup.find_all(string=lambda value: isinstance(value, Comment)):
            comment.extract()
        for node in soup.find_all(True):
            if not isinstance(node, Tag):
                continue
            for attribute in tuple(node.attrs):
                normalized = str(attribute).casefold()
                if normalized == "style" or normalized.startswith("on"):
                    del node.attrs[attribute]
        compact = str(soup).encode("utf-8")
        if len(compact) <= max_response_bytes:
            return compact
    if captured_json_available:
        shell = (
            '<html><body><main data-artifex-document="captured-json-only">'
            "Structured responses captured from this rendered page."
            "</main></body></html>"
        ).encode()
        if len(shell) <= max_response_bytes:
            return shell
    return None


def _enforce_domain_policy(
    url: str,
    *,
    allowed: tuple[str, ...],
    blocked: tuple[str, ...],
) -> None:
    host = (urlsplit(url).hostname or "").casefold().rstrip(".")
    if any(host == domain or host.endswith(f".{domain}") for domain in blocked):
        raise WebFetchError(f"domain policy rejected host: {host}")
    if allowed and not any(
        host == domain or host.endswith(f".{domain}") for domain in allowed
    ):
        raise WebFetchError(f"domain policy rejected host: {host}")


def _media_type(value: str | None) -> str:
    return (value or "").split(";", maxsplit=1)[0].strip().casefold()


def _sanitize_observed_endpoint_url(url: str) -> str:
    """Drop credentials from browser-observed API URLs before they escape.

    A stripped signed endpoint may no longer be replayable. That is deliberate:
    discovery profiles are public, credential-free artifacts and must never turn
    an incidental browser request into persisted authentication material.
    """

    parsed = urlsplit(url)
    query = urlencode(
        [
            (key, value)
            for key, value in parse_qsl(parsed.query, keep_blank_values=True)
            if not _is_sensitive_query_key(key)
        ],
        doseq=True,
    )
    return urlunsplit((parsed.scheme, parsed.netloc, parsed.path, query, ""))


def _is_sensitive_query_key(key: str) -> bool:
    normalized = key.strip().casefold()
    return bool(
        _SENSITIVE_QUERY_KEY_RE.search(normalized)
        or normalized.startswith(("x-amz-", "x-goog-"))
        or normalized in {"auth", "jwt", "session", "sessionid", "sig"}
    )


def _bounded_header(value: str | None, *, limit: int = 512) -> str | None:
    if value is None:
        return None
    cleaned = value.strip()
    return cleaned[:limit] or None


def _optional_int(value: Any) -> int | None:
    return value if isinstance(value, int) and not isinstance(value, bool) else None


__all__ = ["Crawl4AIPageCrawler"]
