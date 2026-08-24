from __future__ import annotations

from dataclasses import dataclass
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
            response = await self._web_search.fetch_page(
                WebFetchRequest(
                    url=request_url,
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
            response = await self._web_search.crawl_page(
                WebCrawlRequest(
                    url=request_url,
                    allowed_ports=frozenset({80, 443}),
                    max_response_bytes=5 * 1024 * 1024,
                    total_timeout_seconds=20,
                    render_javascript=True,
                    wait_for_selector=(
                        profile.html.item_selector if profile.html is not None else None
                    ),
                    discover_json_endpoints=browser_json,
                    capture_json_responses=browser_json,
                    browser_json_page_rewrite=page_rewrite,
                ),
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
        if profile.method == "html":
            items, next_state = _parse_html(profile, state, final_url, body)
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
            else:
                items, next_state = _parse_json(profile, state, final_url, body)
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
        )


def initial_page_state(
    profile: EndpointProfile,
    checkpoint: dict[str, Any] | None = None,
) -> PageState:
    checkpoint = checkpoint or {}
    page_no = (
        profile.pagination.start_page if profile.pagination.type == "page_number" else 1
    )
    url = profile.entry_url
    if profile.pagination.type == "page_number":
        if profile.ordering == "oldest_first":
            previous_page = _positive_int(checkpoint.get("last_scanned_page"))
            if previous_page is not None:
                page_no = max(
                    profile.pagination.start_page,
                    previous_page - profile.incremental.overlap_pages + 1,
                )
        if profile.pagination.page_param is not None:
            url = _replace_query_value(
                url,
                profile.pagination.page_param,
                page_no,
            )
        if (
            profile.pagination.page_size_param is not None
            and profile.pagination.page_size is not None
        ):
            url = _replace_query_value(
                url,
                profile.pagination.page_size_param,
                profile.pagination.page_size,
            )
    cursor_token: str | None = None
    if profile.pagination.type == "cursor" and profile.ordering == "oldest_first":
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
            if cursor_token is not None:
                url = _replace_query_value(
                    url,
                    profile.pagination.cursor_param or "cursor",
                    cursor_token,
                )
    return PageState(url=url, page_no=page_no, cursor_token=cursor_token)


def _parse_html(
    profile: EndpointProfile,
    state: PageState,
    final_url: str,
    body: str,
) -> tuple[tuple[DiscoveredJobItem, ...], PageState | None]:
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
    if pagination.type == "page_number" and roots:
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
    return tuple(items), next_state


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
                location=_string_path(raw_item, fields.location_path),
                date_posted=_parse_datetime(
                    _string_path(raw_item, fields.date_posted_path)
                ),
                description=_string_path(raw_item, fields.description_path),
                canonical_url=None,
                listing_url=listing_url or final_url,
                page_no=state.page_no,
                cursor_token=state.cursor_token,
                item_index=index,
            )
        )
    next_state: PageState | None = None
    pagination = profile.pagination
    if pagination.type == "page_number" and raw_items:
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
        )
    elif pagination.type == "cursor":
        cursor = _json_path(payload, pagination.cursor_path or "")
        if cursor is not None and str(cursor).strip():
            token = str(cursor).strip()
            next_state = PageState(
                url=_replace_query_value(
                    state.url,
                    pagination.cursor_param or "cursor",
                    token,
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
    candidates: list[tuple[int, int, ObservedJsonResponse]] = []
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
        candidates.append((identified, len(raw_items), response))
    return max(candidates, key=lambda item: item[:2])[2] if candidates else None


def _browser_json_page_rewrite(
    profile: EndpointProfile,
    state: PageState,
) -> BrowserJsonPageRewrite | None:
    config = profile.json_api
    pagination = profile.pagination
    if (
        config is None
        or config.browser_response_path is None
        or config.browser_response_method != "POST"
        or pagination.type != "page_number"
        or pagination.page_body_path is None
    ):
        return None
    return BrowserJsonPageRewrite(
        request_path=config.browser_response_path,
        request_query=tuple(sorted(config.browser_response_query.items())),
        body_page_path=pagination.page_body_path,
        page_number=state.page_no,
    )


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


def _absolute_optional(base_url: str, value: str | None) -> str | None:
    return urljoin(base_url, value) if value else None


def _replace_query_value(url: str, name: str, value: object) -> str:
    parsed = urlsplit(url)
    fragment_path, separator, fragment_query = parsed.fragment.partition("?")
    query_pairs = parse_qsl(parsed.query, keep_blank_values=True)
    fragment_pairs = (
        parse_qsl(fragment_query, keep_blank_values=True) if separator else []
    )
    target_fragment = bool(separator) and not any(key == name for key, _ in query_pairs)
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
        return datetime.combine(parsed_date, datetime.min.time(), tzinfo=UTC)
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=UTC)
    return parsed.astimezone(UTC)


def _positive_int(value: object) -> int | None:
    if isinstance(value, int) and not isinstance(value, bool) and value > 0:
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
