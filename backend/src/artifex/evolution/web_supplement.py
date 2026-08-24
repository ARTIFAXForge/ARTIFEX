"""Deterministic planning and fail-closed parsing for capability WebSearch.

Search snippets are discovery metadata only.  A result becomes an import
candidate only after the bounded page response exposes a real JobPosting with
title, employer, publication time, and a sufficiently long description.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta
from email.utils import parsedate_to_datetime
import json
import re
from typing import Any, Iterable

from bs4 import BeautifulSoup, Tag

from artifex.ontology import normalize_ontology_name


_SPACE_RE = re.compile(r"\s+")
_DATE_PREFIX_RE = re.compile(r"^(\d{4}-\d{2}-\d{2})")
_MAX_IMPORT_TEXT_CHARS = 100_000


@dataclass(frozen=True, slots=True)
class SupplementWindow:
    name: str
    start: date
    end: date


@dataclass(frozen=True, slots=True)
class SupplementQuery:
    target_window: str
    query: str


@dataclass(frozen=True, slots=True)
class ParsedJobPage:
    title: str
    company: str
    location: str | None
    published_at: datetime
    raw_text: str


def build_supplement_queries(
    *,
    job_name: str,
    role_field: str,
    role_level: str,
    windows: Iterable[SupplementWindow],
    maximum_per_window: int,
) -> tuple[SupplementQuery, ...]:
    """Build bounded replayable queries; dates are part of every query."""

    if maximum_per_window < 1:
        return ()
    role = _clean_text(job_name, maximum=100)
    # Field is validated after JD extraction; its English label hurts Chinese recall.
    level_hint = {
        "intern": "实习",
        "junior": "初级 1-3年",
        "intermediate": "社招 3-5年",
        "senior": "高级 5年以上",
        "expert": "专家 8年以上",
    }.get(role_level, "社招 工作经验")
    planned_by_window: list[tuple[SupplementWindow, tuple[str, ...]]] = []
    for window in windows:
        year_hint = (
            str(window.start.year)
            if window.start.year == window.end.year
            else f"{window.start.year}..{window.end.year}"
        )
        date_filter = (
            f"after:{(window.start - timedelta(days=1)).isoformat()} "
            f"before:{(window.end + timedelta(days=1)).isoformat()}"
        )
        employment_filter = (
            "-校招 -应届 -实习"
            if role_level in {"intermediate", "senior", "expert"}
            else ""
        )
        candidates = (
            f'"{role}" "发布时间" {year_hint} {date_filter} {employment_filter}',
            f'"{role}" {level_hint} "岗位职责" {year_hint} {date_filter} {employment_filter}',
            f'"{role}" "社招公告" {year_hint} {date_filter} {employment_filter}',
        )
        planned_by_window.append((window, candidates[:maximum_per_window]))
    result: list[SupplementQuery] = []
    for query_index in range(maximum_per_window):
        for window, candidates in planned_by_window:
            if query_index >= len(candidates):
                continue
            query = candidates[query_index]
            normalized = _SPACE_RE.sub(" ", query).strip()[:200]
            result.append(SupplementQuery(target_window=window.name, query=normalized))
    return tuple(result)


def parse_job_page(
    content: bytes,
    *,
    content_type: str | None,
    minimum_text_chars: int,
    expected_role: str | None = None,
) -> ParsedJobPage | None:
    """Extract one auditable JD, preferring schema.org ``JobPosting`` data."""

    if minimum_text_chars < 1:
        raise ValueError("minimum_text_chars must be positive")
    text = _decode(content, content_type)
    soup = BeautifulSoup(text, "html.parser")
    structured = _first_job_metadata(soup)

    embedded_title = _embedded_json_value(
        text, ("jobName", "positionName", "positionTitle")
    )
    title_candidates = (
        embedded_title,
        _value(structured, "title"),
        _tag_value(soup.select_one('[itemprop="title"]')),
        _tag_value(soup.title),
    )
    title = _best_title(title_candidates, expected_role=expected_role)
    company = (
        _organization_name(structured.get("hiringOrganization")) if structured else None
    )
    if company is None:
        company = _tag_value(soup.select_one('[itemprop="hiringOrganization"]'))
    if company is None:
        company = _embedded_json_value(
            text, ("companyName", "companyShortName", "employerName")
        )
    if company is None:
        company = _visible_company(soup)
    if company is None:
        company = _document_title_company(
            _tag_value(soup.title),
            expected_role=expected_role,
        )
    published_raw = (
        _first_value(structured, ("datePosted", "pubDate", "publishTime"))
        or _tag_content(soup.select_one('[itemprop="datePosted"]'))
        or _embedded_json_value(
            text,
            ("datePosted", "publishTime", "pubDate", "postDate"),
        )
        or _visible_published_date(soup)
    )
    location = _job_location(structured.get("jobLocation")) if structured else None
    if location is None:
        location = _tag_value(soup.select_one('[itemprop="jobLocation"]'))
    descriptions: list[str] = []
    structured_description = _value(structured, "description")
    if structured_description:
        descriptions.append(
            BeautifulSoup(structured_description, "html.parser").get_text("\n")
        )
    embedded_description = _embedded_json_value(
        text,
        ("jobDesc", "jobDescription", "positionDescription"),
    )
    if embedded_description:
        descriptions.append(
            BeautifulSoup(embedded_description, "html.parser").get_text("\n")
        )
    for selector in (
        '[itemprop="description"]',
        ".describtion-card__detail-content",
        ".job-detail-infos",
        ".job-detail-main",
        "main",
        "article",
    ):
        if node := soup.select_one(selector):
            descriptions.append(node.get_text("\n"))
    if visible_description := _visible_job_description(soup):
        descriptions.append(visible_description)
    description = max(descriptions, key=len, default="")

    title = _clean_text(title, maximum=300)
    company = _clean_company(company)
    location = _clean_text(location, maximum=300) or None
    published_at = _parse_datetime(published_raw)
    raw_text = _clean_multiline(description, maximum=_MAX_IMPORT_TEXT_CHARS)
    if (
        not title
        or not company
        or published_at is None
        or len(raw_text) < minimum_text_chars
    ):
        return None
    return ParsedJobPage(
        title=title,
        company=company,
        location=location,
        published_at=published_at,
        raw_text=raw_text,
    )


def role_title_match_confidence(target: str, observed: str) -> float:
    expected = normalize_ontology_name(target)
    actual = normalize_ontology_name(observed)
    if not expected or not actual:
        return 0.0
    if expected == actual:
        return 1.0
    if expected in actual:
        # Search-stage recall may include year, campaign, location, or job-code
        # qualifiers. Exact normalized role/field/level is enforced again after
        # the existing extraction pipeline, so these qualifiers must not cause
        # obvious same-role pages to be discarded before extraction.
        return 0.9
    if actual in expected:
        return min(len(expected), len(actual)) / max(len(expected), len(actual))
    expected_tokens = set(_tokens(expected))
    actual_tokens = set(_tokens(actual))
    if not expected_tokens or not actual_tokens:
        return 0.0
    return len(expected_tokens & actual_tokens) / len(expected_tokens | actual_tokens)


def _first_job_metadata(soup: BeautifulSoup) -> dict[str, Any]:
    fallback: dict[str, Any] = {}
    for node in soup.select('script[type="application/ld+json"]'):
        try:
            value = json.loads(node.get_text())
        except (TypeError, ValueError, json.JSONDecodeError):
            continue
        for item in _walk_json(value):
            kind = item.get("@type")
            kinds = kind if isinstance(kind, list) else [kind]
            if any(str(candidate).casefold() == "jobposting" for candidate in kinds):
                return item
            if (
                not fallback
                and _value(item, "title")
                and _first_value(item, ("datePosted", "pubDate", "publishTime"))
            ):
                fallback = item
    return fallback


def _walk_json(value: Any) -> Iterable[dict[str, Any]]:
    if isinstance(value, dict):
        yield value
        for nested in value.values():
            yield from _walk_json(nested)
    elif isinstance(value, list):
        for nested in value:
            yield from _walk_json(nested)


def _value(value: dict[str, Any], key: str) -> str | None:
    raw = value.get(key) if value else None
    return str(raw) if isinstance(raw, (str, int, float)) else None


def _first_value(value: dict[str, Any], keys: Iterable[str]) -> str | None:
    return next((found for key in keys if (found := _value(value, key))), None)


def _embedded_json_value(text: str, keys: Iterable[str]) -> str | None:
    for key in keys:
        match = re.search(
            rf'["\']{re.escape(key)}["\']\s*:\s*"((?:\\.|[^"\\])*)"',
            text,
            re.IGNORECASE,
        )
        if match is None:
            continue
        try:
            value = json.loads(f'"{match.group(1)}"')
        except (ValueError, json.JSONDecodeError):
            value = match.group(1)
        cleaned = _clean_text(str(value), maximum=_MAX_IMPORT_TEXT_CHARS)
        if cleaned:
            return cleaned
    return None


def _best_title(
    candidates: Iterable[str | None],
    *,
    expected_role: str | None,
) -> str | None:
    values = tuple(
        dict.fromkeys(
            candidate for raw in candidates if (candidate := _clean_document_title(raw))
        )
    )
    if not values:
        return None
    if expected_role:
        return max(
            values,
            key=lambda value: (
                role_title_match_confidence(expected_role, value),
                -len(value),
            ),
        )
    return values[0]


def _clean_document_title(value: str | None) -> str:
    cleaned = _clean_text(value, maximum=300)
    for separator in ("_", " - ", " | "):
        if separator in cleaned:
            cleaned = cleaned.split(separator, 1)[0].strip()
    if "招聘_" in cleaned:
        cleaned = cleaned.split("招聘_", 1)[0]
    if cleaned.endswith("招聘"):
        cleaned = cleaned.removesuffix("招聘")
    return cleaned


def _visible_company(soup: BeautifulSoup) -> str | None:
    text = soup.get_text("\n")
    label = re.search(
        r"(?:招聘单位|单位名称|公司名称)\s*[:：]\s*([^\n]{2,100})",
        text,
    )
    if label:
        return label.group(1)
    lines = [_clean_text(line, maximum=120) for line in text.splitlines()]
    for line in lines[:500]:
        if 4 <= len(line) <= 100 and re.search(
            r"(?:有限责任公司|股份有限公司|有限公司|集团|分公司)$",
            line,
        ):
            return line
        recruitment = re.fullmatch(
            r"(.{2,80}(?:证券|银行|科技|集团|公司|研究院|事务所))招聘",
            line,
        )
        if recruitment and line not in {"银行招聘", "校园招聘", "社会招聘"}:
            return recruitment.group(1)
    return None


def _document_title_company(
    value: str | None,
    *,
    expected_role: str | None,
) -> str | None:
    title = _clean_text(value, maximum=300)
    if not title:
        return None
    recruitment = re.search(r"招聘[_｜|]\s*([^_｜|]{2,100}?)招聘(?:[_｜|]|$)", title)
    if recruitment and recruitment.group(1) not in {
        "人才",
        "社会",
        "校园",
        "银行",
        "岗位",
    }:
        return recruitment.group(1)
    for segment in re.split(r"[_｜|]", title):
        match = re.fullmatch(r"(.{2,100}?)(?:社招|校招|招聘)", segment.strip())
        if match:
            candidate = match.group(1)
            if candidate in {"人才", "社会", "校园", "银行", "岗位"}:
                continue
            if normalize_ontology_name(candidate) != normalize_ontology_name(
                expected_role or ""
            ):
                return candidate
    if expected_role:
        match = re.search(
            rf"{re.escape(expected_role)}\s*[-—–]\s*"
            r"([^_｜|]{2,100}(?:公司|集团|研究院|事务所))(?=[_｜|]|$)",
            title,
            re.IGNORECASE,
        )
        if match:
            return match.group(1)
    return None


def _visible_job_description(soup: BeautifulSoup) -> str | None:
    lines = [
        _clean_text(line, maximum=1000) for line in soup.get_text("\n").splitlines()
    ]
    lines = [line for line in lines if line]
    start = next(
        (
            index
            for index, line in enumerate(lines)
            if re.search(r"(?:岗位职责|工作职责|职位描述|岗位要求|任职要求)", line)
        ),
        None,
    )
    if start is None:
        return None
    selected: list[str] = []
    for line in lines[start:]:
        if selected and re.search(
            r"^(?:上一篇|下一篇|版权所有|联系我们|网站地图|浏览次数|打印|关闭)",
            line,
        ):
            break
        selected.append(line)
    return "\n".join(selected)


def _clean_company(value: str | None) -> str:
    cleaned = _clean_text(value, maximum=500)
    cleaned = re.sub(
        r"^(?:招聘单位|单位名称|公司名称)\s*[:：]\s*",
        "",
        cleaned,
    )
    for marker in (
        " 行业：",
        " 行业:",
        " 官网：",
        " 官网:",
        " 公司简介：",
        " 公司简介:",
    ):
        cleaned = cleaned.split(marker, 1)[0].strip()
    cleaned = cleaned.lstrip("·• ")
    role_prefixed = re.match(
        r"^.*(?:工程师|开发|招聘|岗位)[-_—–]+"
        r"([^_—–]{2,120}?(?:有限责任公司|股份有限公司|有限公司|集团|分公司|研究院|事务所))$",
        cleaned,
        re.IGNORECASE,
    )
    if role_prefixed:
        cleaned = role_prefixed.group(1)
    if (
        not cleaned
        or len(cleaned) > 120
        or "http://" in cleaned
        or "https://" in cleaned
    ):
        return ""
    return cleaned


def _visible_published_date(soup: BeautifulSoup) -> str | None:
    text = _SPACE_RE.sub(" ", soup.get_text(" "))
    match = re.search(
        r"(?:发布时间|发布日期|更新日期|投递时间)\s*[:：]?\s*"
        r"(20\d{2}(?:[-/.年])\d{1,2}(?:[-/.月])\d{1,2}(?:日)?)",
        text,
    )
    if match:
        return match.group(1)
    node = soup.select_one(".time, time[datetime]")
    return _tag_content(node)


def _organization_name(value: Any) -> str | None:
    if isinstance(value, dict):
        return _value(value, "name")
    if isinstance(value, str):
        return value
    return None


def _job_location(value: Any) -> str | None:
    if isinstance(value, list):
        parts = [_job_location(item) for item in value]
        return "; ".join(part for part in parts if part) or None
    if not isinstance(value, dict):
        return str(value) if isinstance(value, str) else None
    address = value.get("address", value)
    if isinstance(address, str):
        return address
    if not isinstance(address, dict):
        return None
    parts = [
        address.get("addressLocality"),
        address.get("addressRegion"),
        address.get("addressCountry"),
    ]
    return ", ".join(str(part) for part in parts if part) or None


def _tag_content(node: Tag | None) -> str | None:
    if node is None:
        return None
    return str(node.get("content") or node.get("datetime") or node.get_text(" "))


def _tag_value(node: Tag | None, *, separator: str = " ") -> str | None:
    return node.get_text(separator) if node is not None else None


def _decode(content: bytes, content_type: str | None) -> str:
    match = re.search(r"charset=([\w.-]+)", content_type or "", re.IGNORECASE)
    if match is None:
        meta = re.search(
            rb"charset\s*=\s*[\"']?([\w.-]+)",
            content[:8192],
            re.IGNORECASE,
        )
        encoding = meta.group(1).decode("ascii", errors="ignore") if meta else "utf-8"
    else:
        encoding = match.group(1)
    if encoding.casefold() in {"gb2312", "gbk"}:
        encoding = "gb18030"
    try:
        return content.decode(encoding, errors="replace")
    except LookupError:
        return content.decode("utf-8", errors="replace")


def _parse_datetime(value: str | None) -> datetime | None:
    if not value:
        return None
    candidate = value.strip()
    try:
        parsed = datetime.fromisoformat(candidate.replace("Z", "+00:00"))
    except ValueError:
        parsed = None
    if parsed is not None:
        return (
            parsed.replace(tzinfo=UTC)
            if parsed.tzinfo is None
            else parsed.astimezone(UTC)
        )
    localized = re.match(
        r"^(20\d{2})[-/.年](\d{1,2})[-/.月](\d{1,2})(?:日)?",
        candidate,
    )
    if localized:
        try:
            return datetime(
                int(localized.group(1)),
                int(localized.group(2)),
                int(localized.group(3)),
                tzinfo=UTC,
            )
        except ValueError:
            return None
    prefix = _DATE_PREFIX_RE.match(candidate)
    if prefix:
        try:
            parsed = datetime.fromisoformat(prefix.group(1))
        except ValueError:
            return None
    else:
        try:
            parsed = parsedate_to_datetime(candidate)
        except (TypeError, ValueError, OverflowError):
            return None
    return (
        parsed.replace(tzinfo=UTC) if parsed.tzinfo is None else parsed.astimezone(UTC)
    )


def _clean_text(value: str | None, *, maximum: int) -> str:
    return _SPACE_RE.sub(" ", value or "").strip()[:maximum]


def _clean_multiline(value: str | None, *, maximum: int) -> str:
    lines = [_SPACE_RE.sub(" ", line).strip() for line in (value or "").splitlines()]
    return "\n".join(line for line in lines if line)[:maximum]


def _tokens(value: str) -> tuple[str, ...]:
    words = tuple(re.findall(r"[a-z0-9+#.]+", value.casefold()))
    if words:
        return words
    compact = re.sub(r"\s+", "", value)
    return tuple(
        compact[index : index + 2] for index in range(max(0, len(compact) - 1))
    )


__all__ = [
    "ParsedJobPage",
    "SupplementQuery",
    "SupplementWindow",
    "build_supplement_queries",
    "parse_job_page",
    "role_title_match_confidence",
]
