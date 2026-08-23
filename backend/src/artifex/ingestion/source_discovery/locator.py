from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, datetime
from hashlib import sha256
import json
import re
from typing import Any
from urllib.parse import parse_qsl, urlencode, urljoin, urlsplit, urlunsplit

from bs4 import BeautifulSoup, Tag
from sqlalchemy import select

from artifex.ingestion.source_discovery.identity import (
    normalize_candidate_url,
    validate_allowed_url,
)
from artifex.ingestion.source_discovery.parser import CrawlExecutor
from artifex.models.source_discovery import (
    CrawlRun,
    CrawlRunStatus,
    CrawlRunType,
    CrawlTriggerType,
    LocatorStatus,
    LocatorType,
)
from artifex.models.outbox import OutboxEventType
from artifex.storage.postgres import AsyncSessionFactory
from artifex.storage.postgres.outbox import OutboxRepository
from artifex.storage.postgres.source_discovery import (
    BindingLocatorContext,
    LocatorRecord,
    SourceDiscoveryRepository,
)
from artifex.storage.postgres.workspace_scope import set_workspace_scope
from artifex.websearch import WebCrawlRequest, WebSearchService


_SOFT_404_MARKERS = (
    "岗位不存在",
    "职位不存在",
    "职位已下线",
    "job not found",
    "position not found",
    "page not found",
)
_ACCESS_BLOCK_MARKERS = (
    "验证码",
    "captcha",
    "请登录",
    "sign in",
    "access denied",
)


class JobBindingNotFoundError(Exception):
    pass


@dataclass(frozen=True, slots=True)
class ResolvedJobLocator:
    binding_id: str
    resolved: bool
    locator_id: str | None
    locator_type: str | None
    url: str | None
    external_job_id: str | None
    confidence: float | None
    resolution_path: tuple[str, ...]
    reason: str | None = None
    retryable: bool = False
    source_status: str | None = None
    repair_run_id: str | None = None


@dataclass(frozen=True, slots=True)
class _LocatorAttempt:
    locator_id: str
    locator_type: str
    resolved_url: str | None
    success: bool
    path: str
    record_resolved_url: bool = True


@dataclass(frozen=True, slots=True)
class _ListingMatch:
    url: str
    is_detail: bool


class JobLocatorService:
    """Resolve a binding without holding a database session across HTTP waits."""

    def __init__(
        self,
        session_factory: AsyncSessionFactory,
        web_search: WebSearchService,
        *,
        workspace_id: str,
    ) -> None:
        self._session_factory = session_factory
        self._web_search = web_search
        self._executor = CrawlExecutor(web_search)
        self._workspace_id = workspace_id

    async def resolve(
        self,
        binding_id: str,
        *,
        allow_browser: bool = True,
        repair: bool = True,
    ) -> ResolvedJobLocator:
        context = await self._load_context(binding_id)
        failed_ids: list[str] = []
        path: list[str] = []
        for locator in context.locators:
            if locator.locator_status in {
                LocatorStatus.INVALID.value,
                LocatorStatus.SUPERSEDED.value,
            }:
                continue
            attempt = await self._try_locator(
                context,
                locator,
                render_javascript=False,
            )
            path.append(attempt.path)
            if not attempt.success:
                failed_ids.append(locator.locator_id)
                continue
            selected_id = await self._record(
                context,
                successful_locator_id=locator.locator_id,
                failed_locator_ids=failed_ids,
                resolved_url=(
                    attempt.resolved_url if attempt.record_resolved_url else None
                ),
            )
            return ResolvedJobLocator(
                binding_id=context.binding_id,
                resolved=True,
                locator_id=selected_id or locator.locator_id,
                locator_type=locator.locator_type,
                url=attempt.resolved_url,
                external_job_id=context.external_job_id,
                confidence=0.99 if context.external_job_id else 0.9,
                resolution_path=tuple(path),
                source_status=context.source_status,
            )

        search_attempt = await self._site_search(
            context,
            render_javascript=False,
        )
        if search_attempt is not None:
            path.append(search_attempt.path)
            if search_attempt.success:
                selected_id = await self._record(
                    context,
                    successful_locator_id=None,
                    failed_locator_ids=failed_ids,
                    resolved_url=search_attempt.resolved_url,
                )
                return ResolvedJobLocator(
                    binding_id=context.binding_id,
                    resolved=True,
                    locator_id=selected_id,
                    locator_type=LocatorType.SITE_SEARCH.value,
                    url=search_attempt.resolved_url,
                    external_job_id=context.external_job_id,
                    confidence=0.95 if context.external_job_id else 0.85,
                    resolution_path=tuple(path),
                    source_status=context.source_status,
                )

        if allow_browser:
            for locator in context.locators:
                if locator.locator_status in {
                    LocatorStatus.INVALID.value,
                    LocatorStatus.SUPERSEDED.value,
                }:
                    continue
                attempt = await self._try_locator(
                    context,
                    locator,
                    render_javascript=True,
                )
                path.append(attempt.path)
                if not attempt.success:
                    failed_ids.append(locator.locator_id)
                    continue
                selected_id = await self._record(
                    context,
                    successful_locator_id=locator.locator_id,
                    failed_locator_ids=failed_ids,
                    resolved_url=(
                        attempt.resolved_url if attempt.record_resolved_url else None
                    ),
                )
                return ResolvedJobLocator(
                    binding_id=context.binding_id,
                    resolved=True,
                    locator_id=selected_id or locator.locator_id,
                    locator_type=locator.locator_type,
                    url=attempt.resolved_url,
                    external_job_id=context.external_job_id,
                    confidence=0.99 if context.external_job_id else 0.9,
                    resolution_path=tuple(path),
                    source_status=context.source_status,
                )
            browser_search = await self._site_search(
                context,
                render_javascript=True,
            )
            if browser_search is not None:
                path.append(browser_search.path)
                if browser_search.success:
                    selected_id = await self._record(
                        context,
                        successful_locator_id=None,
                        failed_locator_ids=failed_ids,
                        resolved_url=browser_search.resolved_url,
                    )
                    return ResolvedJobLocator(
                        binding_id=context.binding_id,
                        resolved=True,
                        locator_id=selected_id,
                        locator_type=LocatorType.SITE_SEARCH.value,
                        url=browser_search.resolved_url,
                        external_job_id=context.external_job_id,
                        confidence=0.95 if context.external_job_id else 0.85,
                        resolution_path=tuple(path),
                        source_status=context.source_status,
                    )
        repair_run_id = await self._record_unresolved(
            context,
            failed_locator_ids=failed_ids,
            repair=repair,
        )
        return ResolvedJobLocator(
            binding_id=context.binding_id,
            resolved=False,
            locator_id=None,
            locator_type=None,
            url=None,
            external_job_id=context.external_job_id,
            confidence=None,
            resolution_path=tuple(path),
            reason="all_locators_failed",
            retryable=True,
            source_status="degraded",
            repair_run_id=repair_run_id,
        )

    async def _load_context(self, binding_id: str) -> BindingLocatorContext:
        async with self._session_factory() as session:
            set_workspace_scope(session, self._workspace_id)
            context = await SourceDiscoveryRepository(session).get_binding_context(
                binding_id
            )
            await session.rollback()
        if context is None:
            raise JobBindingNotFoundError(binding_id)
        return context

    async def _try_locator(
        self,
        context: BindingLocatorContext,
        locator: LocatorRecord,
        *,
        render_javascript: bool,
    ) -> _LocatorAttempt:
        if locator.locator_type in {
            LocatorType.DETAIL_URL.value,
            LocatorType.CANONICAL_URL.value,
            LocatorType.API_RESOURCE.value,
            LocatorType.SITEMAP_ENTRY.value,
        }:
            url = _locator_url(locator.locator_json)
            if url is None:
                return _failed(locator, "invalid_locator_payload")
            resolved = await self._validate_detail_url(
                context,
                url,
                render_javascript=render_javascript,
            )
            return _LocatorAttempt(
                locator_id=locator.locator_id,
                locator_type=locator.locator_type,
                resolved_url=resolved,
                success=resolved is not None,
                path=(
                    f"browser:direct:{locator.locator_type}"
                    if render_javascript
                    else f"direct:{locator.locator_type}"
                ),
            )
        if locator.locator_type in {
            LocatorType.LISTING_POSITION.value,
            LocatorType.CATEGORY_PATH.value,
        }:
            return await self._scan_listing_locator(
                context,
                locator,
                render_javascript=render_javascript,
            )
        return _failed(locator, f"unsupported:{locator.locator_type}")

    async def _validate_detail_url(
        self,
        context: BindingLocatorContext,
        url: str,
        *,
        render_javascript: bool,
    ) -> str | None:
        try:
            normalized = validate_allowed_url(url, context.allowed_domains)
            await self._executor.ensure_robots_allowed(
                normalized,
                allowed_domains=context.allowed_domains,
            )
            response = await self._web_search.crawl_page(
                WebCrawlRequest(
                    url=normalized,
                    allowed_ports=frozenset({80, 443}),
                    max_response_bytes=5 * 1024 * 1024,
                    total_timeout_seconds=20,
                    render_javascript=render_javascript,
                    wait_for_min_text_chars=300 if render_javascript else None,
                ),
                allowed_domains=context.allowed_domains,
            )
        except Exception:
            return None
        if not 200 <= response.status_code < 300:
            return None
        final_url = validate_allowed_url(response.final_url, context.allowed_domains)
        body = response.content.decode("utf-8", errors="replace")
        folded = _visible_text(body).casefold()
        if any(
            marker in folded for marker in _SOFT_404_MARKERS + _ACCESS_BLOCK_MARKERS
        ):
            return None
        requested_path = urlsplit(normalized).path.rstrip("/")
        final_path = urlsplit(final_url).path.rstrip("/")
        if (
            requested_path
            and requested_path != final_path
            and final_path in {"", "/jobs", "/careers"}
        ):
            return None
        if context.external_job_id:
            if not _contains_identifier(
                context.external_job_id,
                f"{final_url}\n{body}",
            ):
                return None
        else:
            normalized_final = normalize_candidate_url(final_url)
            if ":url:" in context.source_job_key:
                expected_key = (
                    f"{context.source_id}:url:"
                    f"{sha256(normalized_final.encode()).hexdigest()}"
                )
            elif ":api:" in context.source_job_key:
                expected_key = (
                    f"{context.source_id}:api:"
                    f"{sha256(normalized_final.encode()).hexdigest()}"
                )
            else:
                # A title-only temporary identity cannot safely prove that a
                # newly located page represents the same source job.
                return None
            if expected_key != context.source_job_key:
                return None
            if context.job_title.casefold() not in folded:
                return None
            if normalize_candidate_url(normalized) != normalize_candidate_url(
                final_url
            ):
                return None
        return final_url

    async def _scan_listing_locator(
        self,
        context: BindingLocatorContext,
        locator: LocatorRecord,
        *,
        render_javascript: bool,
    ) -> _LocatorAttempt:
        payload = locator.locator_json
        url = _locator_url(payload, keys=("listing_url", "entry_url", "url"))
        if url is None:
            return _failed(locator, "listing_payload_invalid")
        candidates = [url]
        page_no = payload.get("page_no")
        page_param = _optional_payload_string(payload.get("page_param"))
        if isinstance(page_no, int) and page_no > 0:
            candidates.extend(
                _replace_page_number(url, page, parameter=page_param)
                for offset in (-1, 1, -2, 2)
                if (page := page_no + offset) > 0
            )
        elif locator.locator_type == LocatorType.CATEGORY_PATH.value:
            candidates.extend(
                _replace_page_number(url, page, parameter=page_param)
                for page in range(1, 11)
            )
        for listing_url in dict.fromkeys(candidates):
            match = await self._find_detail_in_listing(
                context,
                listing_url,
                render_javascript=render_javascript,
            )
            if match is None:
                continue
            if not match.is_detail:
                return _LocatorAttempt(
                    locator_id=locator.locator_id,
                    locator_type=locator.locator_type,
                    resolved_url=match.url,
                    success=True,
                    path=(
                        "browser:json_listing_scan"
                        if render_javascript
                        else "json_listing_scan"
                    ),
                    record_resolved_url=False,
                )
            resolved = await self._validate_detail_url(
                context,
                match.url,
                render_javascript=render_javascript,
            )
            if resolved is not None:
                return _LocatorAttempt(
                    locator_id=locator.locator_id,
                    locator_type=locator.locator_type,
                    resolved_url=resolved,
                    success=True,
                    path=(
                        "browser:listing_scan" if render_javascript else "listing_scan"
                    ),
                )
        return _failed(locator, "listing_scan")

    async def _find_detail_in_listing(
        self,
        context: BindingLocatorContext,
        listing_url: str,
        *,
        render_javascript: bool,
    ) -> _ListingMatch | None:
        try:
            normalized = validate_allowed_url(listing_url, context.allowed_domains)
            await self._executor.ensure_robots_allowed(
                normalized,
                allowed_domains=context.allowed_domains,
            )
            response = await self._web_search.crawl_page(
                WebCrawlRequest(
                    url=normalized,
                    allowed_ports=frozenset({80, 443}),
                    max_response_bytes=5 * 1024 * 1024,
                    total_timeout_seconds=20,
                    render_javascript=render_javascript,
                    wait_for_min_text_chars=300 if render_javascript else None,
                ),
                allowed_domains=context.allowed_domains,
            )
        except Exception:
            return None
        if not 200 <= response.status_code < 300:
            return None
        body = response.content.decode("utf-8", errors="replace")
        final_url = validate_allowed_url(response.final_url, context.allowed_domains)
        identifier = context.external_job_id if context.external_job_id else None
        content_type = response.content_type or response.headers.get("content-type")
        if (
            identifier is not None
            and (
                "json" in (content_type or "").casefold()
                or body.lstrip().startswith(("{", "["))
            )
            and _json_contains_identifier(identifier, body)
        ):
            return _ListingMatch(url=final_url, is_detail=False)
        soup = BeautifulSoup(body, "html.parser")
        for anchor in soup.select("a[href]"):
            if not isinstance(anchor, Tag):
                continue
            href = anchor.get("href")
            if not isinstance(href, str):
                continue
            searchable = " ".join(
                (
                    href,
                    anchor.get_text(" ", strip=True),
                    " ".join(f"{key}={value}" for key, value in anchor.attrs.items()),
                )
            ).casefold()
            if identifier is not None:
                matched = _contains_identifier(identifier, searchable)
            else:
                matched = context.job_title.casefold() in searchable
            if matched:
                try:
                    return _ListingMatch(
                        url=validate_allowed_url(
                            urljoin(final_url, href), context.allowed_domains
                        ),
                        is_detail=True,
                    )
                except Exception:
                    continue
        return None

    async def _site_search(
        self,
        context: BindingLocatorContext,
        *,
        render_javascript: bool,
    ) -> _LocatorAttempt | None:
        query = context.external_job_id or context.job_title
        if not query:
            return None
        try:
            response = await self._web_search.search(
                query,
                max_results=5,
                allowed_domains=context.allowed_domains,
            )
        except Exception:
            return None
        for hit in response.results:
            resolved = await self._validate_detail_url(
                context,
                hit.url,
                render_javascript=render_javascript,
            )
            if resolved is not None:
                return _LocatorAttempt(
                    locator_id="site_search",
                    locator_type=LocatorType.SITE_SEARCH.value,
                    resolved_url=resolved,
                    success=True,
                    path=(
                        "browser:site_search" if render_javascript else "site_search"
                    ),
                )
        return _LocatorAttempt(
            locator_id="site_search",
            locator_type=LocatorType.SITE_SEARCH.value,
            resolved_url=None,
            success=False,
            path=("browser:site_search" if render_javascript else "site_search"),
        )

    async def _record(
        self,
        context: BindingLocatorContext,
        *,
        successful_locator_id: str | None,
        failed_locator_ids: list[str],
        resolved_url: str | None,
    ) -> str | None:
        async with self._session_factory() as session:
            set_workspace_scope(session, self._workspace_id)
            try:
                selected = await SourceDiscoveryRepository(
                    session
                ).record_locator_result(
                    context=context,
                    successful_locator_id=successful_locator_id,
                    failed_locator_ids=failed_locator_ids,
                    resolved_url=resolved_url,
                    now=datetime.now(UTC),
                )
                if selected is not None:
                    OutboxRepository(session).enqueue(
                        event_type=OutboxEventType.JOB_LOCATOR_UPDATED,
                        aggregate_type="job_source_binding",
                        aggregate_id=context.binding_id,
                        payload={
                            "job_id": context.job_id,
                            "binding_id": context.binding_id,
                            "locator_id": selected,
                            "source_id": context.source_id,
                            "reason": "locator_resolved",
                        },
                    )
                await session.commit()
                return selected
            except BaseException:
                await session.rollback()
                raise

    async def _record_unresolved(
        self,
        context: BindingLocatorContext,
        *,
        failed_locator_ids: list[str],
        repair: bool,
    ) -> str | None:
        now = datetime.now(UTC)
        async with self._session_factory() as session:
            set_workspace_scope(session, self._workspace_id)
            try:
                repository = SourceDiscoveryRepository(session)
                await repository.record_locator_result(
                    context=context,
                    successful_locator_id=None,
                    failed_locator_ids=failed_locator_ids,
                    resolved_url=None,
                    now=now,
                )
                run_id = None
                if repair:
                    existing = await session.scalar(
                        select(CrawlRun)
                        .where(
                            CrawlRun.source_id == context.source_id,
                            CrawlRun.run_type == CrawlRunType.REPAIR.value,
                            CrawlRun.status.in_(
                                (
                                    CrawlRunStatus.PENDING.value,
                                    CrawlRunStatus.RUNNING.value,
                                )
                            ),
                        )
                        .limit(1)
                    )
                    if existing is None:
                        run = await repository.create_run(
                            workspace_id=context.workspace_id,
                            source_id=context.source_id,
                            run_type=CrawlRunType.REPAIR,
                            trigger_type=CrawlTriggerType.LOCATOR_REPAIR,
                            reason="locator_unresolved",
                            profile_id=context.active_profile_id,
                        )
                        run_id = run.run_id
                    else:
                        run_id = existing.run_id
                OutboxRepository(session).enqueue(
                    event_type=OutboxEventType.JOB_LOCATOR_UNRESOLVED,
                    aggregate_type="job_source_binding",
                    aggregate_id=context.binding_id,
                    payload={
                        "job_id": context.job_id,
                        "binding_id": context.binding_id,
                        "source_id": context.source_id,
                        "failed_locator_ids": sorted(set(failed_locator_ids)),
                        "repair_run_id": run_id,
                    },
                )
                await session.commit()
                return run_id
            except BaseException:
                await session.rollback()
                raise


def _failed(locator: LocatorRecord, path: str) -> _LocatorAttempt:
    return _LocatorAttempt(
        locator_id=locator.locator_id,
        locator_type=locator.locator_type,
        resolved_url=None,
        success=False,
        path=path,
    )


def _locator_url(
    payload: dict[str, Any],
    *,
    keys: tuple[str, ...] = ("url", "normalized_url"),
) -> str | None:
    for key in keys:
        value = payload.get(key)
        if isinstance(value, str) and value.strip():
            return value
    return None


def _visible_text(body: str) -> str:
    soup = BeautifulSoup(body, "html.parser")
    for node in soup.find_all(["script", "style", "noscript"]):
        node.decompose()
    return " ".join(soup.get_text(" ", strip=True).split())


def _contains_identifier(identifier: str, value: str) -> bool:
    """Match an external ID as a token, not as an arbitrary substring."""

    cleaned = identifier.strip()
    if not cleaned:
        return False
    pattern = rf"(?<![A-Za-z0-9]){re.escape(cleaned)}(?![A-Za-z0-9])"
    return re.search(pattern, value, flags=re.IGNORECASE) is not None


def _json_contains_identifier(identifier: str, body: str) -> bool:
    needle = identifier.strip().casefold()
    if not needle:
        return False
    try:
        payload = json.loads(body)
    except json.JSONDecodeError:
        return False
    pending: list[Any] = [payload]
    visited = 0
    while pending and visited < 100_000:
        value = pending.pop()
        visited += 1
        if isinstance(value, dict):
            pending.extend(value.values())
        elif isinstance(value, list):
            pending.extend(value)
        elif value is not None and not isinstance(value, bool):
            if str(value).strip().casefold() == needle:
                return True
    return False


def _replace_page_number(
    url: str,
    page: int,
    *,
    parameter: str | None = None,
) -> str:
    parsed = urlsplit(url)
    pairs = parse_qsl(parsed.query, keep_blank_values=True)
    names = {"page", "pageindex", "pageno", "page_no", "pagenumber", "p"}
    selected = parameter or next(
        (key for key, _ in pairs if key.casefold() in names), "page"
    )
    updated = [(key, value) for key, value in pairs if key != selected]
    updated.append((selected, str(page)))
    return urlunsplit(
        (parsed.scheme, parsed.netloc, parsed.path, urlencode(updated), parsed.fragment)
    )


def _optional_payload_string(value: object) -> str | None:
    return value.strip() if isinstance(value, str) and value.strip() else None


__all__ = ["JobBindingNotFoundError", "JobLocatorService", "ResolvedJobLocator"]
