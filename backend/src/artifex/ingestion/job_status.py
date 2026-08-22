from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta
from hashlib import sha256
from html import unescape
import ipaddress
import re
from typing import Literal, Protocol
from urllib.parse import urlsplit, urlunsplit

from artifex.websearch import InvalidWebUrlError, WebFetchResponse, normalize_http_url


ObservedJobStatus = Literal["active", "inactive", "closed", "unknown"]
Refreshability = Literal["eligible", "unrefreshable", "paused", "disabled"]

_INTERNAL_HOST_SUFFIXES = (".internal", ".local", ".localhost")
_REASON_CODE_RE = re.compile(r"^[A-Z][A-Z0-9_]{0,99}$")
_SCRIPT_STYLE_RE = re.compile(
    r"<(script|style)\b[^>]*>.*?</\1\s*>",
    flags=re.IGNORECASE | re.DOTALL,
)
_HTML_TAG_RE = re.compile(r"<[^>]+>")
_WHITESPACE_RE = re.compile(r"\s+")
_CLOSED_MARKERS = (
    ("closed-data-status", 'data-status="closed"'),
    ("closed-zh-position", "职位已关闭"),
    ("closed-zh-offline", "职位已下线"),
    ("closed-zh-expired", "职位已失效"),
    ("closed-zh-stopped", "停止招聘"),
    ("closed-zh-ended", "招聘已结束"),
    ("closed-en-unavailable", "job is no longer available"),
    ("closed-en-filled", "position has been filled"),
    ("closed-en-expired", "job has expired"),
    ("closed-en-applications", "applications are closed"),
)
_APPLY_MARKERS = (
    ("apply-data-action", 'data-action="apply"'),
    ("apply-zh-now", "立即申请"),
    ("apply-zh-position", "申请职位"),
    ("apply-zh-submit", "投递简历"),
    ("apply-en-now", "apply now"),
    ("apply-en-job", "apply for this job"),
)


class StatusFetchError(RuntimeError):
    def __init__(
        self,
        code: str,
        message: str,
        *,
        http_status: int | None = None,
    ) -> None:
        super().__init__(message)
        self.code = code
        self.http_status = http_status


class RetryableStatusFetchError(StatusFetchError):
    pass


class PermanentStatusFetchError(StatusFetchError):
    pass


@dataclass(frozen=True, slots=True)
class JobStatusPostingContext:
    workspace_id: str
    raw_posting_id: str
    external_id: str
    title: str
    company: str | None
    source_url: str
    previous_status: ObservedJobStatus | None = None
    previous_observed_at: datetime | None = None


@dataclass(frozen=True, slots=True)
class JobStatusClassification:
    observed_status: ObservedJobStatus
    evidence_type: Literal["page_marker", "http_state"]
    machine_reason_code: str
    matched_marker_ids: tuple[str, ...] = ()
    matched_posting_identity: str | None = None
    evidence_excerpt: str | None = None
    confidence: float | None = None
    requires_confirmation: bool = False
    limitations: tuple[str, ...] = ()

    def __post_init__(self) -> None:
        if not _REASON_CODE_RE.fullmatch(self.machine_reason_code):
            raise ValueError("machine_reason_code 必须是稳定的大写代码")
        if self.confidence is not None and not 0 <= self.confidence <= 1:
            raise ValueError("confidence 必须在 0 到 1 之间")


class JobStatusClassifier(Protocol):
    version: str

    def classify(
        self,
        *,
        posting: JobStatusPostingContext,
        response: WebFetchResponse,
    ) -> JobStatusClassification: ...


class ExplicitPageStatusClassifier:
    """Classify public source pages from explicit, auditable markers."""

    version = "explicit-page-status-v1"

    def classify(
        self,
        *,
        posting: JobStatusPostingContext,
        response: WebFetchResponse,
    ) -> JobStatusClassification:
        if response.status_code == 304:
            if posting.previous_status is None:
                return JobStatusClassification(
                    observed_status="unknown",
                    evidence_type="http_state",
                    machine_reason_code="NOT_MODIFIED_WITHOUT_PRIOR_STATUS",
                    limitations=("来源未返回页面，且没有可复用的历史状态",),
                )
            return JobStatusClassification(
                observed_status=posting.previous_status,
                evidence_type="http_state",
                machine_reason_code="SOURCE_NOT_MODIFIED",
                matched_marker_ids=("http-304",),
                limitations=("来源通过 HTTP 304 确认页面未变化",),
            )
        if response.status_code == 410:
            return JobStatusClassification(
                observed_status="closed",
                evidence_type="http_state",
                machine_reason_code="SOURCE_HTTP_GONE",
                matched_marker_ids=("http-410",),
                confidence=0.99,
            )
        if response.status_code == 404:
            return JobStatusClassification(
                observed_status="closed",
                evidence_type="http_state",
                machine_reason_code="SOURCE_HTTP_NOT_FOUND",
                matched_marker_ids=("http-404",),
                confidence=0.9,
                requires_confirmation=True,
                limitations=("首次 404 需要再次确认后才能形成关闭结论",),
            )
        if not 200 <= response.status_code <= 299:
            return JobStatusClassification(
                observed_status="unknown",
                evidence_type="http_state",
                machine_reason_code="HTTP_STATE_INCONCLUSIVE",
                limitations=(f"HTTP {response.status_code} 不能证明岗位状态",),
            )

        # Structural data attributes are status evidence and disappear during
        # cleaning. Keep the bounded raw response for classification, then only
        # persist a sanitized visible-text excerpt in the worker.
        raw_html = response.content.decode("utf-8", errors="replace")
        searchable_html = _SCRIPT_STYLE_RE.sub(" ", raw_html).casefold()
        visible_text = _visible_page_text(raw_html)
        identity = _matched_posting_identity(posting, visible_text, searchable_html)

        closed_marker = _first_marker(_CLOSED_MARKERS, visible_text, searchable_html)
        if closed_marker is not None:
            marker_id, marker_text = closed_marker
            if identity is None:
                return JobStatusClassification(
                    observed_status="unknown",
                    evidence_type="page_marker",
                    machine_reason_code="CLOSED_MARKER_WITHOUT_POSTING_IDENTITY",
                    matched_marker_ids=(marker_id,),
                    evidence_excerpt=_marker_excerpt(visible_text, marker_text),
                    limitations=("页面存在关闭标记，但无法确认是目标岗位",),
                )
            return JobStatusClassification(
                observed_status="closed",
                evidence_type="page_marker",
                machine_reason_code="POSTING_EXPLICITLY_CLOSED",
                matched_marker_ids=("posting-identity", marker_id),
                matched_posting_identity=identity,
                evidence_excerpt=_marker_excerpt(visible_text, marker_text),
                confidence=0.99,
            )

        open_marker = (
            ("open-data-status", 'data-status="open"')
            if 'data-status="open"' in searchable_html
            else None
        )
        apply_marker = _first_marker(_APPLY_MARKERS, visible_text, searchable_html)
        if (
            identity is not None
            and open_marker is not None
            and apply_marker is not None
        ):
            apply_marker_id, apply_marker_text = apply_marker
            return JobStatusClassification(
                observed_status="active",
                evidence_type="page_marker",
                machine_reason_code="POSTING_OPEN_AND_APPLY_AVAILABLE",
                matched_marker_ids=(
                    "posting-identity",
                    open_marker[0],
                    apply_marker_id,
                ),
                matched_posting_identity=identity,
                evidence_excerpt=_marker_excerpt(visible_text, apply_marker_text),
                confidence=0.99,
            )
        return JobStatusClassification(
            observed_status="unknown",
            evidence_type="page_marker",
            machine_reason_code="PAGE_STATUS_NOT_EXPLICIT",
            matched_posting_identity=identity,
            limitations=("页面没有同时提供可验证的岗位身份和明确状态标记",),
        )


@dataclass(frozen=True, slots=True)
class RefreshEnrollment:
    refreshability: Refreshability
    normalized_source_url: str | None
    status: Literal["pending", "suspended"]
    next_refresh_at: datetime | None
    disabled_reason: str | None = None


@dataclass(frozen=True, slots=True)
class StatusRefreshPolicy:
    version: str = "status-refresh-policy-v1"
    active_interval: timedelta = timedelta(hours=24)
    unknown_interval: timedelta = timedelta(hours=6)
    closed_interval: timedelta = timedelta(days=7)
    confirmation_interval: timedelta = timedelta(hours=1)
    confirmation_count: int = 2
    max_consecutive_failures: int = 5
    retry_delays: tuple[timedelta, ...] = (
        timedelta(hours=1),
        timedelta(hours=6),
        timedelta(hours=24),
        timedelta(hours=72),
        timedelta(days=7),
    )

    def __post_init__(self) -> None:
        intervals = (
            self.active_interval,
            self.unknown_interval,
            self.closed_interval,
            self.confirmation_interval,
            *self.retry_delays,
        )
        if any(interval <= timedelta(0) for interval in intervals):
            raise ValueError("状态刷新时间间隔必须为正数")
        if self.confirmation_count < 1:
            raise ValueError("confirmation_count 必须至少为 1")
        if self.max_consecutive_failures < 1:
            raise ValueError("max_consecutive_failures 必须至少为 1")
        if not self.retry_delays:
            raise ValueError("retry_delays 不能为空")

    def next_refresh_at(
        self,
        status: ObservedJobStatus,
        *,
        now: datetime,
        jitter_key: str,
    ) -> datetime:
        interval = (
            self.active_interval
            if status == "active"
            else self.closed_interval
            if status in {"inactive", "closed"}
            else self.unknown_interval
        )
        return now + _with_deterministic_jitter(interval, jitter_key)

    def retry_at(self, consecutive_failures: int, *, now: datetime) -> datetime:
        index = min(max(consecutive_failures, 1), len(self.retry_delays)) - 1
        return now + self.retry_delays[index]


def build_refresh_enrollment(
    source_url: str | None,
    *,
    now: datetime,
) -> RefreshEnrollment:
    if source_url is None or not source_url.strip():
        return RefreshEnrollment(
            refreshability="unrefreshable",
            normalized_source_url=None,
            status="suspended",
            next_refresh_at=None,
            disabled_reason="SOURCE_URL_MISSING",
        )
    try:
        normalized = normalize_source_url(source_url)
        _validate_literal_or_hostname(normalized)
    except PermanentStatusFetchError as error:
        return RefreshEnrollment(
            refreshability="disabled",
            normalized_source_url=None,
            status="suspended",
            next_refresh_at=None,
            disabled_reason=error.code,
        )
    return RefreshEnrollment(
        refreshability="eligible",
        normalized_source_url=normalized,
        status="pending",
        next_refresh_at=now,
    )


def normalize_source_url(value: str) -> str:
    try:
        normalized = normalize_http_url(value)
    except InvalidWebUrlError as error:
        message = str(error).casefold()
        code = (
            "URL_CREDENTIALS_NOT_ALLOWED"
            if "credential" in message
            else "URL_TOO_LONG"
            if "2048" in message
            else "URL_SCHEME_NOT_ALLOWED"
            if "http(s)" in message
            else "URL_HOST_INVALID"
        )
        raise PermanentStatusFetchError(code, str(error)) from error
    parsed = urlsplit(normalized)
    port = parsed.port or (443 if parsed.scheme == "https" else 80)
    if port not in {80, 443}:
        raise PermanentStatusFetchError(
            "URL_PORT_NOT_ALLOWED",
            "来源 URL 只允许 80 或 443 端口",
        )
    return normalized


def redact_url(value: str) -> str:
    parsed = urlsplit(value)
    return urlunsplit((parsed.scheme, parsed.netloc, parsed.path or "/", "", ""))


def _validate_literal_or_hostname(url: str) -> None:
    host = urlsplit(url).hostname
    if host is None:
        raise PermanentStatusFetchError("URL_HOST_MISSING", "来源 URL 缺少主机名")
    lowered = host.rstrip(".").casefold()
    if lowered == "localhost" or lowered.endswith(_INTERNAL_HOST_SUFFIXES):
        raise PermanentStatusFetchError(
            "URL_INTERNAL_HOST_BLOCKED",
            "来源 URL 指向内部主机名",
        )
    try:
        address = ipaddress.ip_address(lowered)
    except ValueError:
        if "." not in lowered:
            raise PermanentStatusFetchError(
                "URL_INTERNAL_HOST_BLOCKED",
                "来源 URL 不允许单标签主机名",
            )
        return
    if isinstance(address, ipaddress.IPv6Address) and address.ipv4_mapped is not None:
        address = address.ipv4_mapped
    if not address.is_global:
        raise PermanentStatusFetchError(
            "SSRF_ADDRESS_BLOCKED",
            "来源 URL 指向非公网地址",
        )


def _visible_page_text(raw_html: str) -> str:
    without_scripts = _SCRIPT_STYLE_RE.sub(" ", raw_html)
    without_tags = _HTML_TAG_RE.sub(" ", without_scripts)
    return _WHITESPACE_RE.sub(" ", unescape(without_tags)).strip()


def _matched_posting_identity(
    posting: JobStatusPostingContext,
    visible_text: str,
    searchable_html: str,
) -> str | None:
    folded_text = visible_text.casefold()
    external_id = posting.external_id.strip()
    if external_id and external_id.casefold() in searchable_html:
        return external_id
    title = _WHITESPACE_RE.sub(" ", posting.title).strip()
    if title and title.casefold() in folded_text:
        return title
    return None


def _first_marker(
    markers: tuple[tuple[str, str], ...],
    visible_text: str,
    searchable_html: str,
) -> tuple[str, str] | None:
    folded_text = visible_text.casefold()
    for marker_id, marker_text in markers:
        needle = marker_text.casefold()
        if needle in folded_text or needle in searchable_html:
            return marker_id, marker_text
    return None


def _marker_excerpt(visible_text: str, marker_text: str) -> str | None:
    if not visible_text:
        return None
    folded_text = visible_text.casefold()
    position = folded_text.find(marker_text.casefold())
    if position < 0:
        return visible_text[:300]
    start = max(0, position - 100)
    end = min(len(visible_text), position + len(marker_text) + 100)
    return visible_text[start:end]


def _with_deterministic_jitter(interval: timedelta, key: str) -> timedelta:
    digest = int.from_bytes(sha256(key.encode()).digest()[:2], "big")
    ratio = 0.9 + (digest / 65535) * 0.1
    return timedelta(seconds=interval.total_seconds() * ratio)


__all__ = [
    "ExplicitPageStatusClassifier",
    "JobStatusClassification",
    "JobStatusClassifier",
    "JobStatusPostingContext",
    "PermanentStatusFetchError",
    "RefreshEnrollment",
    "RetryableStatusFetchError",
    "StatusFetchError",
    "StatusRefreshPolicy",
    "build_refresh_enrollment",
    "normalize_source_url",
    "redact_url",
]
