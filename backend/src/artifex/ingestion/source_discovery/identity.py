from __future__ import annotations

from dataclasses import dataclass
from hashlib import sha256
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

from artifex.websearch import InvalidWebUrlError, normalize_http_url


_TRACKING_QUERY_NAMES = {
    "fbclid",
    "gclid",
    "mc_cid",
    "mc_eid",
    "ref",
    "referrer",
    "source",
}


@dataclass(frozen=True, slots=True)
class SourceJobIdentity:
    source_job_key: str
    kind: str
    stable: bool


def normalize_candidate_url(value: str, *, preserve_fragment: bool = False) -> str:
    normalized = normalize_http_url(value, preserve_fragment=preserve_fragment)
    parsed = urlsplit(normalized)
    query = sorted(
        (name, item)
        for name, item in parse_qsl(parsed.query, keep_blank_values=True)
        if not name.casefold().startswith("utm_")
        and name.casefold() not in _TRACKING_QUERY_NAMES
    )
    path = parsed.path or "/"
    if path != "/":
        path = path.rstrip("/") or "/"
    return urlunsplit(
        (
            parsed.scheme.casefold(),
            parsed.netloc.casefold(),
            path,
            urlencode(query, doseq=True),
            parsed.fragment if preserve_fragment else "",
        )
    )


def normalize_allowed_domains(values: list[str] | tuple[str, ...]) -> tuple[str, ...]:
    domains: list[str] = []
    for value in values:
        candidate = value.strip().casefold().rstrip(".")
        if not candidate or "/" in candidate or ":" in candidate:
            raise ValueError("allowed_domains 只能包含不带端口和路径的主机名")
        if candidate not in domains:
            domains.append(candidate)
    if not domains:
        raise ValueError("启用采集的数据源必须至少配置一个 allowed_domain")
    return tuple(domains)


def validate_allowed_url(
    value: str,
    allowed_domains: tuple[str, ...],
    *,
    preserve_fragment: bool = False,
) -> str:
    # Keep a hash route on endpoint URLs. HTTP clients ignore fragments, but
    # browser-rendered hash-router applications use them to select the page.
    normalized = normalize_candidate_url(value, preserve_fragment=preserve_fragment)
    hostname = (urlsplit(normalized).hostname or "").casefold().rstrip(".")
    if not any(
        hostname == domain or hostname.endswith(f".{domain}")
        for domain in allowed_domains
    ):
        raise InvalidWebUrlError("URL 不在 DataSource allowed_domains 白名单内")
    return normalized


def build_source_job_identity(
    *,
    source_id: str,
    endpoint_id: str,
    external_job_id: str | None,
    detail_url: str | None,
    api_resource_url: str | None,
    title: str | None,
    location: str | None,
    department: str | None = None,
) -> SourceJobIdentity:
    external = _clean(external_job_id)
    if external is not None:
        return SourceJobIdentity(
            source_job_key=f"{source_id}:external_id:{external}",
            kind="external_id",
            stable=True,
        )
    if detail_url is not None:
        normalized = normalize_candidate_url(detail_url)
        return SourceJobIdentity(
            source_job_key=(
                f"{source_id}:url:{sha256(normalized.encode()).hexdigest()}"
            ),
            kind="detail_url",
            stable=True,
        )
    if api_resource_url is not None:
        normalized = normalize_candidate_url(api_resource_url)
        return SourceJobIdentity(
            source_job_key=(
                f"{source_id}:api:{sha256(normalized.encode()).hexdigest()}"
            ),
            kind="api_resource",
            stable=True,
        )

    fallback_parts = tuple(
        _clean(value) or ""
        for value in (title, location, department, endpoint_id)
    )
    if not fallback_parts[0]:
        raise ValueError("岗位候选缺少稳定身份，也没有可用标题")
    digest = sha256("\x1f".join(fallback_parts).casefold().encode()).hexdigest()
    return SourceJobIdentity(
        source_job_key=f"{source_id}:temporary:{digest}",
        kind="temporary",
        stable=False,
    )


def _clean(value: str | None) -> str | None:
    if value is None:
        return None
    cleaned = " ".join(value.split())
    return cleaned or None


__all__ = [
    "SourceJobIdentity",
    "build_source_job_identity",
    "normalize_allowed_domains",
    "normalize_candidate_url",
    "validate_allowed_url",
]
