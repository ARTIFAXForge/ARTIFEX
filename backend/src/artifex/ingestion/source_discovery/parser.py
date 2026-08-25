from __future__ import annotations

from dataclasses import dataclass
from copy import deepcopy
from datetime import UTC, date, datetime
import json
import re
from typing import Any
from urllib.parse import parse_qsl, quote, urlencode, urljoin, urlsplit, urlunsplit
from urllib.robotparser import RobotFileParser
from xml.etree import ElementTree

from bs4 import BeautifulSoup, Tag

from artifex.ingestion.source_discovery.identity import validate_allowed_url
from artifex.ingestion.source_discovery.profiles import (
    EndpointProfile,
    HtmlValueSelector,
    PaginationProfile,
)
from artifex.websearch import (
    BrowserJsonPageRewrite,
    ObservedJsonResponse,
    WebCrawlRequest,
    WebFetchError,
    WebFetchRequest,
    WebSearchService,
)


_USER_AGENT = "ARTIFEX-WebSearch/1.0"
_JSON_PATH_TOKEN = re.compile(r"(?:^|\.)([A-Za-z0-9_:-]+)|\[(\d+|\*)\]")


class CrawlParseError(RuntimeError):
    pass


class RobotsDisallowedError(CrawlParseError):
    pass


class BrowserFetchRequiredError(CrawlParseError):
    pass


@dataclass(frozen=True, slots=True)
class PageState:
    url: str
    page_no: int = 1
    cursor_token: str | None = None
    offset: int = 0
    effective_page_size: int | None = None


@dataclass(frozen=True, slots=True)
class DiscoveredJobItem:
    external_job_id: str | None
    detail_url: str | None
    api_resource_url: str | None
    title: str | None
    location: str | None
    date_posted: datetime | None
    description: str | None
    canonical_url: str | None
    listing_url: str
    page_no: int
    cursor_token: str | None
    item_index: int


@dataclass(frozen=True, slots=True)
class DiscoveryPage:
    items: tuple[DiscoveredJobItem, ...]
    fetched_url: str
    page_no: int
    cursor_token: str | None
    next_state: PageState | None
    response_etag: str | None
    response_last_modified: str | None
    total_items: int | None = None
    total_pages: int | None = None
    response_page_size: int | None = None


class CrawlExecutor:
    """Replay declarative Crawl Profiles over the shared bounded fetcher."""

    def __init__(self, web_search: WebSearchService) -> None:
        self._web_search = web_search
        self._robots_cache: dict[
            tuple[str, tuple[str, ...]], RobotFileParser | None
        ] = {}

    async def ensure_robots_allowed(
        self,
        url: str,
        *,
        allowed_domains: tuple[str, ...],
    ) -> None:
        normalized = validate_allowed_url(url, allowed_domains)
        parsed = urlsplit(normalized)
        origin = urlunsplit((parsed.scheme, parsed.netloc, "", "", ""))
        cache_key = (origin, allowed_domains)
        policy = self._robots_cache.get(cache_key)
        if cache_key not in self._robots_cache:
            robots_url = f"{origin}/robots.txt"
            try:
                response = await self._web_search.fetch_page(
                    WebFetchRequest(
                        url=robots_url,
                        allowed_ports=frozenset({80, 443}),
                        max_redirects=3,
                        max_response_bytes=512_000,
                        total_timeout_seconds=10,
                        accepted_content_kinds=frozenset({"text"}),
                    ),
                    allowed_domains=allowed_domains,
                )
            except WebFetchError as error:
                if error.retryable:
                    raise CrawlParseError("robots.txt 暂时无法访问") from error
                policy = None
            else:
                if response.status_code in {401, 403}:
                    raise RobotsDisallowedError("来源禁止读取 robots.txt")
                if 200 <= response.status_code < 300:
                    policy = RobotFileParser()
                    policy.set_url(robots_url)
                    policy.parse(_decode(response.content).splitlines())
                else:
                    policy = None
            self._robots_cache[cache_key] = policy
        if policy is not None and not policy.can_fetch(_USER_AGENT, normalized):
            raise RobotsDisallowedError("robots.txt 不允许 ARTIFEX 访问该地址")

    async def fetch(
        self,
        profile: EndpointProfile,
        state: PageState,
        *,
        allowed_domains: tuple[str, ...],
        check_robots: bool = True,
    ) -> DiscoveryPage:
        request_url = validate_allowed_url(
            state.url,
            allowed_domains,
            preserve_fragment=profile.fetch_mode == "browser",
        )
        if check_robots:
            await self.ensure_robots_allowed(
                request_url,
                allowed_domains=allowed_domains,
            )
        browser_json = (
            profile.method == "json_api"
            and profile.json_api is not None
            and profile.json_api.browser_response_path is not None
        )
        if profile.fetch_mode == "http":
            json_request = profile.json_api.request if profile.json_api else None
            request_body = (
                _http_request_body(profile, state)
                if json_request is not None and json_request.method == "POST"
                else None
            )
            referer = json_request.referer if json_request is not None else None
            if referer is not None:
                validate_allowed_url(referer, allowed_domains)
            response = await self._web_search.fetch_page(
                WebFetchRequest(
                    url=request_url,
                    method=json_request.method if json_request is not None else "GET",
                    body=request_body,
                    body_encoding=(
                        json_request.encoding if json_request is not None else "json"
                    ),
                    referer=referer,
                    allowed_ports=frozenset({80, 443}),
                    max_redirects=5,
                    max_response_bytes=5 * 1024 * 1024,
                    total_timeout_seconds=20,
                    accepted_content_kinds=frozenset(
                        {
                            "json"
                            if profile.method == "json_api"
                            else "xml"
                            if profile.method == "sitemap"
                            else "html"
                        }
                    ),
                ),
                allowed_domains=allowed_domains,
            )
        else:
            page_rewrite = _browser_json_page_rewrite(profile, state)
            crawl_request = WebCrawlRequest(
                url=request_url,
                allowed_ports=frozenset({80, 443}),
                max_response_bytes=5 * 1024 * 1024,
                total_timeout_seconds=35 if profile.method == "html" else 20,
                render_javascript=True,
                wait_for_selector=(
                    profile.html.item_selector if profile.html is not None else None
                ),
                discover_json_endpoints=browser_json,
                capture_json_responses=browser_json,
                browser_json_page_rewrite=page_rewrite,
            )
            response = await self._web_search.crawl_page(
                crawl_request,
                allowed_domains=allowed_domains,
            )
            if (
                browser_json
                and 200 <= response.status_code < 300
                and _select_browser_json_response(
                    profile,
                    state,
                    response.observed_json_responses,
                )
                is None
            ):
                response = await self._web_search.crawl_page(
                    crawl_request,
                    allowed_domains=allowed_domains,
                )
        if not 200 <= response.status_code < 300:
            raise WebFetchError(
                f"来源返回 HTTP {response.status_code}",
                code=f"HTTP_{response.status_code}",
                retryable=response.status_code == 429
                or 500 <= response.status_code <= 599,
                status_code=response.status_code,
            )
        final_url = validate_allowed_url(
            response.final_url,
            allowed_domains,
            preserve_fragment=profile.fetch_mode == "browser",
        )
        body = _decode(response.content)
        metadata_body: str | None = None
        html_total_items: int | None = None
        html_total_pages: int | None = None
        if profile.method == "html":
            items, next_state, html_total_items, html_total_pages = _parse_html(
                profile,
                state,
                final_url,
                body,
            )
        elif profile.method == "json_api":
            if browser_json:
                captured = _select_browser_json_response(
                    profile,
                    state,
                    response.observed_json_responses,
                )
                if captured is None:
                    raise CrawlParseError(
                        "浏览器没有捕获到与 Profile 匹配的 JSON 岗位响应"
                    )
                items, next_state = _parse_json(
                    profile,
                    state,
                    captured.url,
                    _decode(captured.content),
                    listing_url=final_url,
                )
                metadata_body = _decode(captured.content)
            else:
                items, next_state = _parse_json(profile, state, final_url, body)
                metadata_body = body
        else:
            items, next_state = _parse_sitemap(profile, state, final_url, body)
        validated = tuple(
            _validate_item_urls(item, allowed_domains=allowed_domains) for item in items
        )
        return DiscoveryPage(
            items=validated,
            fetched_url=final_url,
            page_no=state.page_no,
            cursor_token=state.cursor_token,
            next_state=next_state,
            response_etag=response.etag,
            response_last_modified=response.last_modified,
            total_items=(
                _response_pagination_number(
                    metadata_body,
                    profile.pagination.total_items_path,
                )
                or html_total_items
            ),
            total_pages=(
                _response_pagination_number(
                    metadata_body,
                    profile.pagination.total_pages_path,
                )
                or html_total_pages
                or profile.pagination.total_pages
            ),
            response_page_size=(
                _response_pagination_number(
                    metadata_body,
                    profile.pagination.response_page_size_path,
                )
                or (
                    len(items)
                    if profile.method == "html"
                    and profile.pagination.page_size is not None
                    else None
                )
            ),
        )


def initial_page_state(
    profile: EndpointProfile,
    checkpoint: dict[str, Any] | None = None,
) -> PageState:
    checkpoint = checkpoint or {}
    pagination = profile.pagination
    page_no = pagination.start_page if pagination.type == "page_number" else 1
    offset = pagination.start_offset if pagination.type == "offset" else 0
    url = profile.entry_url
    browser_interception = (
        profile.fetch_mode == "browser"
        and profile.json_api is not None
        and profile.json_api.browser_response_path is not None
    )
    if pagination.type == "page_number":
        if profile.ordering == "oldest_first":
            previous_page = _positive_int(checkpoint.get("last_scanned_page"))
            if previous_page is not None:
                page_no = max(
                    pagination.start_page,
                    previous_page - profile.incremental.overlap_pages + 1,
                )
        if pagination.page_param is not None:
            url = _replace_query_value(
                url,
                pagination.page_param,
                page_no,
            )
    elif pagination.type == "offset":
        if profile.ordering == "oldest_first":
            previous_offset = _non_negative_int(checkpoint.get("last_scanned_offset"))
            if previous_offset is not None:
                overlap = (
                    pagination.page_size or 1
                ) * profile.incremental.overlap_pages
                offset = max(pagination.start_offset, previous_offset - overlap)
                page_no = max(
                    1,
                    (offset - pagination.start_offset)
                    // max(1, pagination.page_size or 1)
                    + 1,
                )
        if pagination.offset_param is not None and not browser_interception:
            url = _replace_query_value(url, pagination.offset_param, offset)
    if (
        pagination.type in {"page_number", "offset"}
        and pagination.page_size_param is not None
        and pagination.page_size is not None
        and (not browser_interception or pagination.type == "page_number")
    ):
        url = _replace_query_value(
            url,
            pagination.page_size_param,
            pagination.page_size,
        )
    cursor_token: str | None = None
    if pagination.type == "cursor" and profile.ordering == "oldest_first":
        cursor_states = checkpoint.get("cursor_states")
        states = (
            [str(item) for item in cursor_states if isinstance(item, str)]
            if isinstance(cursor_states, list)
            else []
        )
        next_cursor = checkpoint.get("next_cursor_token")
        if isinstance(next_cursor, str) and next_cursor:
            states.append(next_cursor)
        if states:
            position = max(0, len(states) - profile.incremental.overlap_pages - 1)
            cursor_token = states[position] or None
            page_no = max(1, len(states) - profile.incremental.overlap_pages)
            if cursor_token is not None and pagination.cursor_param is not None:
                url = _replace_query_value(
                    url,
                    pagination.cursor_param,
                    cursor_token,
                )
    return PageState(
        url=url,
        page_no=page_no,
        cursor_token=cursor_token,
        offset=offset,
    )


def _parse_html(
    profile: EndpointProfile,
    state: PageState,
    final_url: str,
    body: str,
) -> tuple[tuple[DiscoveredJobItem, ...], PageState | None, int | None, int | None]:
    config = profile.html
    if config is None:
        raise CrawlParseError("HTML Profile 配置缺失")
    soup = BeautifulSoup(body, "html.parser")
    roots = soup.select(config.item_selector)
    items: list[DiscoveredJobItem] = []
    for index, root in enumerate(roots):
        external_id = _html_value(root, config.fields.external_id)
        detail_url = _absolute_optional(
            final_url,
            _html_value(root, config.fields.detail_url),
        )
        if detail_url is None and profile.detail.url_template and external_id:
            detail_url = profile.detail.url_template.format(
                external_id=quote(external_id, safe="")
            )
        api_resource_url = _absolute_optional(
            final_url,
            _html_value(root, config.fields.api_resource_url),
        )
        items.append(
            DiscoveredJobItem(
                external_job_id=external_id,
                detail_url=detail_url,
                api_resource_url=api_resource_url,
                title=_html_value(root, config.fields.title),
                location=_html_value(root, config.fields.location),
                date_posted=_parse_datetime(
                    _html_value(root, config.fields.date_posted)
                ),
                description=_html_value(root, config.fields.description),
                canonical_url=None,
                listing_url=final_url,
                page_no=state.page_no,
                cursor_token=state.cursor_token,
                item_index=index,
            )
        )
    next_state: PageState | None = None
    pagination = profile.pagination
    observed_total_items, observed_total_pages = _html_pagination_metadata(
        soup,
        pagination_type=pagination.type,
        item_count=len(items),
    )
    total_pages = observed_total_pages or pagination.total_pages
    if (
        pagination.type == "page_number"
        and roots
        and (total_pages is None or state.page_no < total_pages)
    ):
        next_page = state.page_no + 1
        next_state = PageState(
            url=_replace_query_value(
                state.url,
                pagination.page_param or "page",
                next_page,
            ),
            page_no=next_page,
        )
    elif pagination.type == "next_link":
        node = soup.select_one(pagination.next_selector or "")
        if isinstance(node, Tag):
            href = node.get("href")
            if isinstance(href, str) and href.strip():
                next_state = PageState(
                    url=urljoin(final_url, href),
                    page_no=state.page_no + 1,
                )
    return tuple(items), next_state, observed_total_items, observed_total_pages


def _html_pagination_metadata(
    soup: BeautifulSoup,
    *,
    pagination_type: str,
    item_count: int,
) -> tuple[int | None, int | None]:
    if pagination_type != "page_number":
        return None, None
    total_pages: int | None = None
    for container in soup.select('[class*="pagination" i], [class*="pager" i]'):
        if not isinstance(container, Tag):
            continue
        numbers = [
            int(label)
            for control in container.select('button, [role="button"]')
            if isinstance(control, Tag)
            and (label := control.get_text(" ", strip=True)).isdecimal()
            and 1 <= int(label) <= 500
        ]
        if numbers:
            total_pages = max(numbers)
            break
    total_items: int | None = None
    text = " ".join(soup.get_text(" ", strip=True).split())[:5000]
    count_patterns = (
        r"(?<!\d)(\d{1,7})\s*(?:个|条|项)?\s*(?:结果|职位|岗位)",
        r"(?<!\d)(\d{1,7})\s+(?:results?|openings?|positions?|jobs?)\b",
        r"(?:共|total)\s*(\d{1,7})\s*(?:个|条|项)?",
    )
    for pattern in count_patterns:
        match = re.search(pattern, text, re.IGNORECASE)
        if match is None:
            continue
        observed = int(match.group(1))
        if observed >= item_count:
            total_items = observed
            break
    if total_items is not None and item_count > 0 and total_pages is None:
        total_pages = min(500, (total_items + item_count - 1) // item_count)
    return total_items, total_pages


def _parse_json(
    profile: EndpointProfile,
    state: PageState,
    final_url: str,
    body: str,
    *,
    listing_url: str | None = None,
) -> tuple[tuple[DiscoveredJobItem, ...], PageState | None]:
    config = profile.json_api
    if config is None:
        raise CrawlParseError("JSON API Profile 配置缺失")
    try:
        payload = json.loads(body)
    except json.JSONDecodeError as error:
        raise CrawlParseError("来源响应不是合法 JSON") from error
    raw_items = _json_path(payload, config.items_path)
    if not isinstance(raw_items, list):
        raise CrawlParseError("items_path 未解析为数组")
    fields = config.fields
    items: list[DiscoveredJobItem] = []
    for index, raw_item in enumerate(raw_items):
        external_id = _string_path(raw_item, fields.external_id_path)
        detail_url = _absolute_optional(
            final_url,
            _string_path(raw_item, fields.detail_url_path),
        )
        if detail_url is None and profile.detail.url_template and external_id:
            detail_url = profile.detail.url_template.format(
                external_id=quote(external_id, safe="")
            )
        api_url = _absolute_optional(
            final_url,
            _string_path(raw_item, fields.api_resource_url_path),
        )
        items.append(
            DiscoveredJobItem(
                external_job_id=external_id,
                detail_url=detail_url,
                api_resource_url=api_url,
                title=_string_path(raw_item, fields.title_path),
                location=_location_path(raw_item, fields.location_path),
                date_posted=_parse_datetime(
                    _string_path(raw_item, fields.date_posted_path)
                ),
                description=_description_paths(
                    raw_item,
                    fields.description_path,
                    fields.description_paths,
                ),
                canonical_url=None,
                listing_url=listing_url or final_url,
                page_no=state.page_no,
                cursor_token=state.cursor_token,
                item_index=index,
            )
        )
    next_state: PageState | None = None
    pagination = profile.pagination
    effective_page_size = _effective_page_capacity(
        pagination,
        state,
        payload,
        len(raw_items),
    )
    if not raw_items or _pagination_exhausted(
        pagination,
        state,
        payload,
        len(raw_items),
    ):
        return tuple(items), None
    browser_interception = config.browser_response_path is not None
    if pagination.type == "page_number":
        next_page = state.page_no + 1
        next_url = state.url
        if pagination.page_param is not None:
            next_url = _replace_query_value(
                state.url,
                pagination.page_param,
                next_page,
            )
        next_state = PageState(
            url=next_url,
            page_no=next_page,
            effective_page_size=effective_page_size,
        )
    elif pagination.type == "offset":
        next_offset = state.offset + len(raw_items)
        next_url = state.url
        if pagination.offset_param is not None and not browser_interception:
            next_url = _replace_query_value(
                state.url,
                pagination.offset_param,
                next_offset,
            )
        next_state = PageState(
            url=next_url,
            page_no=state.page_no + 1,
            offset=next_offset,
            effective_page_size=effective_page_size,
        )
    elif pagination.type == "cursor":
        cursor = _json_path(payload, pagination.cursor_path or "")
        if cursor is not None and str(cursor).strip():
            token = str(cursor).strip()
            if token == state.cursor_token:
                return tuple(items), None
            next_state = PageState(
                url=(
                    _replace_query_value(state.url, pagination.cursor_param, token)
                    if pagination.cursor_param is not None and not browser_interception
                    else state.url
                ),
                page_no=state.page_no + 1,
                cursor_token=token,
            )
    return tuple(items), next_state


def _select_browser_json_response(
    profile: EndpointProfile,
    state: PageState,
    responses: tuple[ObservedJsonResponse, ...],
) -> ObservedJsonResponse | None:
    config = profile.json_api
    if config is None or config.browser_response_path is None:
        return None
    expected_query = config.browser_response_query
    candidates: list[tuple[int, int, int, ObservedJsonResponse]] = []
    for response in responses:
        parsed = urlsplit(response.url)
        if parsed.path != config.browser_response_path:
            continue
        if (
            config.browser_response_method is not None
            and response.request_method != config.browser_response_method
        ):
            continue
        query = dict(parse_qsl(parsed.query, keep_blank_values=True))
        if any(query.get(key) != value for key, value in expected_query.items()):
            continue
        pagination = profile.pagination
        if pagination.type == "page_number" and pagination.page_param is not None:
            if query.get(pagination.page_param) != str(state.page_no):
                continue
        if pagination.type == "offset" and pagination.offset_param is not None:
            if query.get(pagination.offset_param) != str(state.offset):
                continue
        try:
            payload = json.loads(_decode(response.content))
        except json.JSONDecodeError:
            continue
        raw_items = _json_path(payload, config.items_path)
        if not isinstance(raw_items, list):
            continue
        identity_paths = (
            config.fields.external_id_path,
            config.fields.detail_url_path,
            config.fields.api_resource_url_path,
        )
        identified = sum(
            any(_string_path(item, path) for path in identity_paths if path is not None)
            for item in raw_items
            if isinstance(item, dict)
        )
        total_items = _pagination_value(payload, pagination.total_items_path)
        candidates.append(
            (
                identified,
                len(raw_items),
                total_items if total_items is not None else len(raw_items),
                response,
            )
        )
    return max(candidates, key=lambda item: item[:3])[3] if candidates else None


def _browser_json_page_rewrite(
    profile: EndpointProfile,
    state: PageState,
) -> BrowserJsonPageRewrite | None:
    config = profile.json_api
    pagination = profile.pagination
    if (
        config is None
        or config.browser_response_path is None
        or config.browser_response_method not in {"GET", "POST"}
        or pagination.type not in {"page_number", "offset"}
    ):
        return None
    body_page_path = (
        pagination.page_body_path
        if pagination.type == "page_number"
        else pagination.offset_body_path
    )
    query_page_param = (
        pagination.page_param
        if pagination.type == "page_number"
        else pagination.offset_param
    )
    if body_page_path is None and query_page_param is None:
        return None
    return BrowserJsonPageRewrite(
        request_path=config.browser_response_path,
        request_query=tuple(sorted(config.browser_response_query.items())),
        request_method=config.browser_response_method,
        body_page_path=body_page_path,
        page_number=(state.offset if pagination.type == "offset" else state.page_no),
        query_page_param=query_page_param,
        query_page_size_param=pagination.page_size_param,
        body_page_size_path=pagination.page_size_body_path,
        page_size=pagination.page_size,
    )


def _http_request_body(profile: EndpointProfile, state: PageState) -> dict[str, Any]:
    config = profile.json_api
    if config is None:
        raise CrawlParseError("POST 招聘接口缺少 JSON Profile")
    body = deepcopy(config.request.body)
    pagination = profile.pagination
    assignments: tuple[tuple[str | None, object], ...] = (
        (pagination.page_body_path, state.page_no),
        (pagination.offset_body_path, state.offset),
        (pagination.page_size_body_path, pagination.page_size),
        (pagination.cursor_body_path, state.cursor_token),
    )
    for path, value in assignments:
        if path is None or value is None:
            continue
        current: dict[str, Any] = body
        tokens = path.removeprefix("$.").split(".")
        for token in tokens[:-1]:
            nested = current.get(token)
            if not isinstance(nested, dict):
                raise CrawlParseError("POST 分页字段路径不是有效对象")
            current = nested
        if tokens[-1] not in current:
            raise CrawlParseError("POST 请求正文缺少分页字段")
        current[tokens[-1]] = value
    return body


def _pagination_exhausted(
    pagination: PaginationProfile,
    state: PageState,
    payload: object,
    item_count: int,
) -> bool:
    total_pages = _pagination_value(payload, pagination.total_pages_path)
    total_items = _pagination_value(payload, pagination.total_items_path)
    if total_items is not None:
        if pagination.type == "offset":
            return state.offset + item_count >= total_items
        if pagination.type == "page_number":
            completed_pages = state.page_no - pagination.start_page + 1
            effective_page_size = _effective_page_capacity(
                pagination,
                state,
                payload,
                item_count,
            )
            if effective_page_size is not None:
                completed_items = (
                    max(0, completed_pages - 1) * effective_page_size + item_count
                )
                return completed_items >= total_items
            if total_pages is not None:
                return completed_pages >= total_pages
    if total_pages is not None and pagination.type == "page_number":
        return state.page_no - pagination.start_page + 1 >= total_pages
    if pagination.has_next_path is not None:
        has_next = _json_path(payload, pagination.has_next_path)
        if has_next is False or (
            isinstance(has_next, str) and has_next.casefold() == "false"
        ):
            return True
    return False


def _effective_page_capacity(
    pagination: PaginationProfile,
    state: PageState,
    payload: object,
    item_count: int,
) -> int | None:
    if state.effective_page_size is not None:
        return state.effective_page_size
    reported_page_size = _pagination_value(
        payload,
        pagination.response_page_size_path,
    )
    if reported_page_size is not None and reported_page_size >= item_count:
        return reported_page_size
    return pagination.page_size


def _pagination_value(payload: object, path: str | None) -> int | None:
    if path is None:
        return None
    value = _json_path(payload, path)
    if isinstance(value, bool):
        return None
    if isinstance(value, int):
        return value if value >= 0 else None
    if isinstance(value, str) and value.isdecimal():
        return int(value)
    return None


def _response_pagination_number(body: str | None, path: str | None) -> int | None:
    if body is None or path is None:
        return None
    try:
        payload = json.loads(body)
    except json.JSONDecodeError:
        return None
    return _pagination_value(payload, path)


def _parse_sitemap(
    profile: EndpointProfile,
    state: PageState,
    final_url: str,
    body: str,
) -> tuple[tuple[DiscoveredJobItem, ...], None]:
    config = profile.sitemap
    if config is None:
        raise CrawlParseError("Sitemap Profile 配置缺失")
    try:
        root = ElementTree.fromstring(body)
    except ElementTree.ParseError as error:
        raise CrawlParseError("来源响应不是合法 Sitemap XML") from error
    pattern = (
        re.compile(config.include_pattern, re.IGNORECASE)
        if config.include_pattern
        else None
    )
    items: list[DiscoveredJobItem] = []
    for index, url_node in enumerate(root.findall(".//{*}url")):
        loc_node = url_node.find("{*}loc")
        if loc_node is None or not (loc_node.text or "").strip():
            continue
        detail_url = urljoin(final_url, (loc_node.text or "").strip())
        if pattern is not None and pattern.search(detail_url) is None:
            continue
        lastmod_node = url_node.find("{*}lastmod")
        items.append(
            DiscoveredJobItem(
                external_job_id=None,
                detail_url=detail_url,
                api_resource_url=None,
                title=None,
                location=None,
                date_posted=_parse_datetime(
                    (lastmod_node.text or "").strip()
                    if lastmod_node is not None
                    else None
                ),
                description=None,
                canonical_url=None,
                listing_url=final_url,
                page_no=state.page_no,
                cursor_token=None,
                item_index=index,
            )
        )
    return tuple(items), None


def _validate_item_urls(
    item: DiscoveredJobItem,
    *,
    allowed_domains: tuple[str, ...],
) -> DiscoveredJobItem:
    return DiscoveredJobItem(
        external_job_id=item.external_job_id,
        detail_url=(
            validate_allowed_url(item.detail_url, allowed_domains)
            if item.detail_url
            else None
        ),
        api_resource_url=(
            validate_allowed_url(item.api_resource_url, allowed_domains)
            if item.api_resource_url
            else None
        ),
        title=item.title,
        location=item.location,
        date_posted=item.date_posted,
        description=item.description,
        canonical_url=(
            validate_allowed_url(item.canonical_url, allowed_domains)
            if item.canonical_url
            else None
        ),
        listing_url=validate_allowed_url(item.listing_url, allowed_domains),
        page_no=item.page_no,
        cursor_token=item.cursor_token,
        item_index=item.item_index,
    )


def _html_value(root: Tag, selector: HtmlValueSelector | None) -> str | None:
    if selector is None:
        return None
    node: Tag | None
    if selector.selector is None:
        node = root
    else:
        selected = root.select_one(selector.selector)
        node = selected if isinstance(selected, Tag) else None
    if node is None:
        return None
    if selector.attribute is not None:
        raw = node.get(selector.attribute)
        value = (
            raw
            if isinstance(raw, str)
            else " ".join(raw)
            if isinstance(raw, list)
            else None
        )
    else:
        value = node.get_text(" ", strip=True)
    if value is None:
        return None
    cleaned = " ".join(value.split())
    if selector.regex:
        match = re.search(selector.regex, cleaned)
        if match is None:
            return None
        cleaned = match.group(1) if match.lastindex else match.group(0)
    return cleaned or None


def _json_path(value: Any, path: str) -> Any:
    normalized = path.strip()
    if normalized in {"", "$"}:
        return value
    if normalized.startswith("$"):
        normalized = normalized[1:]
    current: list[Any] = [value]
    for match in _JSON_PATH_TOKEN.finditer(normalized):
        name, index = match.groups()
        next_values: list[Any] = []
        for item in current:
            if name is not None and isinstance(item, dict) and name in item:
                next_values.append(item[name])
            elif index == "*" and isinstance(item, list):
                next_values.extend(item)
            elif index is not None and isinstance(item, list):
                position = int(index)
                if position < len(item):
                    next_values.append(item[position])
        current = next_values
        if not current:
            return None
    if len(current) == 1:
        return current[0]
    return current


def _string_path(value: Any, path: str | None) -> str | None:
    if path is None:
        return None
    resolved = _json_path(value, path)
    if resolved is None or isinstance(resolved, (dict, list)):
        return None
    cleaned = " ".join(str(resolved).split())
    return cleaned or None


def _location_path(value: Any, path: str | None) -> str | None:
    if path is None:
        return None
    resolved = _json_path(value, path)
    if not isinstance(resolved, list):
        return _string_path(value, path)
    locations: list[str] = []
    for item in resolved[:20]:
        if isinstance(item, dict):
            item = next(
                (
                    candidate
                    for key in (
                        "name",
                        "cityName",
                        "locationName",
                        "locName",
                        "text",
                        "label",
                    )
                    if isinstance(candidate := item.get(key), str) and candidate.strip()
                ),
                None,
            )
        if not isinstance(item, str):
            continue
        cleaned = " ".join(item.split())
        if cleaned and cleaned not in locations:
            locations.append(cleaned)
    return "、".join(locations) if locations else None


def _description_paths(
    value: Any,
    primary_path: str | None,
    additional_paths: list[str],
) -> str | None:
    sections: list[str] = []
    for path in (primary_path, *additional_paths):
        section = _string_path(value, path)
        if section and section not in sections:
            sections.append(section)
    return "\n\n".join(sections) if sections else None


def _absolute_optional(base_url: str, value: str | None) -> str | None:
    return urljoin(base_url, value) if value else None


def _replace_query_value(url: str, name: str, value: object) -> str:
    parsed = urlsplit(url)
    fragment_path, separator, fragment_query = parsed.fragment.partition("?")
    query_pairs = parse_qsl(parsed.query, keep_blank_values=True)
    fragment_pairs = (
        parse_qsl(fragment_query, keep_blank_values=True) if separator else []
    )
    target_fragment = (bool(separator) or fragment_path.startswith("/")) and not any(
        key == name for key, _ in query_pairs
    )
    pairs = fragment_pairs if target_fragment else query_pairs
    pairs = [(key, item) for key, item in pairs if key != name]
    pairs.append((name, str(value)))
    query = parsed.query
    fragment = parsed.fragment
    if target_fragment:
        fragment = f"{fragment_path}?{urlencode(pairs)}"
    else:
        query = urlencode(pairs)
    return urlunsplit((parsed.scheme, parsed.netloc, parsed.path, query, fragment))


def _parse_datetime(value: str | None) -> datetime | None:
    if value is None:
        return None
    candidate = value.strip()
    if not candidate:
        return None
    prefixed_date = re.search(
        r"\d{4}(?:[-/]\d{1,2}[-/]\d{1,2}|年\d{1,2}月\d{1,2}日)",
        candidate,
    )
    if prefixed_date is not None and prefixed_date.start() > 0:
        candidate = candidate[prefixed_date.start() :]
    if re.fullmatch(r"\d{10}(?:\d{3})?", candidate):
        timestamp = int(candidate) / (1000 if len(candidate) == 13 else 1)
        try:
            return datetime.fromtimestamp(timestamp, tz=UTC)
        except (OverflowError, OSError, ValueError):
            return None
    try:
        parsed = datetime.fromisoformat(candidate.replace("Z", "+00:00"))
    except ValueError:
        parsed_date: date | None = None
        for date_format, width in (
            ("%Y-%m-%d", 10),
            ("%Y/%m/%d", 10),
            ("%Y年%m月%d日", 11),
        ):
            try:
                parsed_date = datetime.strptime(candidate[:width], date_format).date()
            except ValueError:
                continue
            break
        if parsed_date is None:
            return None
        if parsed_date.year < 1970:
            return None
        return datetime.combine(parsed_date, datetime.min.time(), tzinfo=UTC)
    if parsed.year < 1970:
        return None
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=UTC)
    return parsed.astimezone(UTC)


def _positive_int(value: object) -> int | None:
    if isinstance(value, int) and not isinstance(value, bool) and value > 0:
        return value
    return None


def _non_negative_int(value: object) -> int | None:
    if isinstance(value, int) and not isinstance(value, bool) and value >= 0:
        return value
    return None


def _decode(value: bytes) -> str:
    return value.decode("utf-8", errors="replace")


__all__ = [
    "BrowserFetchRequiredError",
    "CrawlExecutor",
    "CrawlParseError",
    "DiscoveryPage",
    "DiscoveredJobItem",
    "PageState",
    "RobotsDisallowedError",
    "initial_page_state",
]
