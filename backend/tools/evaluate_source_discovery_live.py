"""Run bounded live crawl checks for representative public career sites.

The tool records only aggregate metrics and public endpoint URLs; it does not
persist job descriptions, cookies, headers, credentials, or response bodies.

Run from ``backend/``::

    uv run python tools/evaluate_source_discovery_live.py \
        --allow-fake-ip-proxy
"""

from __future__ import annotations

import argparse
import asyncio
from dataclasses import asdict, dataclass
import json
from time import monotonic
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

from bs4 import BeautifulSoup

from artifex.ingestion.source_discovery.parser import (
    CrawlExecutor,
    initial_page_state,
)
from artifex.ingestion.source_discovery.profiler import SourceProfiler
from artifex.storage.postgres.source_discovery import EndpointRecord
from artifex.websearch.crawl4ai_adapter import Crawl4AIPageCrawler
from artifex.websearch.models import WebCrawlRequest
from artifex.websearch.service import WebSearchService, WebSearchServiceConfig


@dataclass(frozen=True, slots=True)
class LiveTarget:
    name: str
    url: str
    allowed_domains: tuple[str, ...]
    expected_json_path: str | None = None
    expect_job_signal: bool = True


@dataclass(frozen=True, slots=True)
class LiveResult:
    name: str
    url: str
    passed: bool
    elapsed_seconds: float
    status_code: int | None
    content_bytes: int
    visible_chars: int
    stable_job_identity_hints: int
    observed_json_endpoints: tuple[str, ...]
    error_code: str | None = None
    error: str | None = None


@dataclass(frozen=True, slots=True)
class ProfileLiveResult:
    name: str
    url: str
    passed: bool
    elapsed_seconds: float
    method: str | None
    fetch_mode: str | None
    generator: str | None
    confidence: float | None
    sample_items: int
    importable_items: int
    first_page_items: int
    detail_mode: str | None
    detail_content_chars: int | None
    selected_public_json: bool
    samples: tuple[dict[str, str | None], ...]
    error_code: str | None = None
    error: str | None = None


TARGETS = (
    LiveTarget(
        name="greenhouse-raft",
        url="https://job-boards.greenhouse.io/raft",
        allowed_domains=("greenhouse.io",),
    ),
    LiveTarget(
        name="workable-huggingface",
        url="https://apply.workable.com/huggingface/",
        allowed_domains=("apply.workable.com",),
    ),
    LiveTarget(
        name="ashby-linear",
        url="https://jobs.ashbyhq.com/Linear",
        allowed_domains=("jobs.ashbyhq.com",),
    ),
    LiveTarget(
        name="tencent-home",
        url="https://careers.tencent.com/home.html",
        allowed_domains=("careers.tencent.com",),
        expect_job_signal=False,
    ),
    LiveTarget(
        name="tencent-search",
        url="https://careers.tencent.com/search.html",
        allowed_domains=("careers.tencent.com",),
        expected_json_path="/tencentcareer/api/post/Query",
    ),
)

_VOLATILE_QUERY_KEYS = frozenset({"_", "cachebust", "cachebuster", "timestamp"})
_JOB_PATH_MARKERS = ("/j/", "/job/", "/jobs/", "/position/", "/positions/")


async def evaluate_target(
    service: WebSearchService,
    target: LiveTarget,
    *,
    timeout_seconds: float,
) -> LiveResult:
    started = monotonic()
    try:
        response = await service.crawl_page(
            WebCrawlRequest(
                url=target.url,
                render_javascript=True,
                wait_for_min_text_chars=500,
                discover_json_endpoints=True,
                total_timeout_seconds=timeout_seconds,
            ),
            allowed_domains=target.allowed_domains,
        )
    except Exception as error:
        return LiveResult(
            name=target.name,
            url=target.url,
            passed=False,
            elapsed_seconds=round(monotonic() - started, 3),
            status_code=getattr(error, "status_code", None),
            content_bytes=0,
            visible_chars=0,
            stable_job_identity_hints=0,
            observed_json_endpoints=(),
            error_code=getattr(error, "code", type(error).__name__),
            error=str(error)[:1000],
        )
    soup = BeautifulSoup(response.content, "html.parser")
    visible_chars = len(soup.get_text(" ", strip=True))
    stable_job_links = sum(
        _looks_like_job_link(str(node.get("href") or ""))
        for node in soup.select("a[href]")
    )

    stable_job_nodes = len(soup.select('[data-ui="job"][data-id], .job[data-id]'))
    stable_job_identity_hints = stable_job_links + stable_job_nodes
    observed = tuple(
        dict.fromkeys(
            _remove_volatile_query(url) for url in response.observed_json_endpoints
        )
    )
    json_signal = bool(
        target.expected_json_path
        and any(urlsplit(url).path == target.expected_json_path for url in observed)
    )
    has_job_signal = stable_job_identity_hints > 0 or json_signal
    passed = (
        200 <= response.status_code < 300
        and visible_chars >= 500
        and has_job_signal is target.expect_job_signal
    )
    return LiveResult(
        name=target.name,
        url=target.url,
        passed=passed,
        elapsed_seconds=round(monotonic() - started, 3),
        status_code=response.status_code,
        content_bytes=len(response.content),
        visible_chars=visible_chars,
        stable_job_identity_hints=stable_job_identity_hints,
        observed_json_endpoints=observed,
    )


class _UnavailableProfileRuntime:
    model_name = "disabled-for-deterministic-live-evaluation"

    async def run(self, **_kwargs):
        raise RuntimeError("LLM disabled for deterministic live evaluation")


async def evaluate_profile_target(
    service: WebSearchService,
    target: LiveTarget,
) -> ProfileLiveResult:
    """Exercise generic profile inference, replay, and one detail import path."""

    started = monotonic()
    executor = CrawlExecutor(service)
    profiler = object.__new__(SourceProfiler)
    profiler._runtime = _UnavailableProfileRuntime()
    profiler._web_search = service
    profiler._executor = executor
    profiler._retries = 0
    profiler._generation_timeout_seconds = 0.01
    profiler._model_settings = {"max_tokens": 1}
    endpoint = EndpointRecord(
        endpoint_id=f"live_{target.name.replace('-', '_')}",
        source_id="live_evaluation",
        name=target.name,
        url=target.url,
        endpoint_type="search" if target.name == "tencent-search" else "auto",
        fetch_mode="browser",
        scope_json={},
        priority=100,
        enabled=True,
        endpoint_status="pending",
    )
    try:
        profile, confidence, report = await profiler._profile_endpoint(
            endpoint,
            allowed_domains=target.allowed_domains,
        )
        page = await executor.fetch(
            profile,
            initial_page_state(profile),
            allowed_domains=target.allowed_domains,
            check_robots=False,
        )
    except Exception as error:
        return ProfileLiveResult(
            name=target.name,
            url=target.url,
            passed=False,
            elapsed_seconds=round(monotonic() - started, 3),
            method=None,
            fetch_mode=None,
            generator=None,
            confidence=None,
            sample_items=0,
            importable_items=0,
            first_page_items=0,
            detail_mode=None,
            detail_content_chars=None,
            selected_public_json=False,
            samples=(),
            error_code=getattr(error, "code", type(error).__name__),
            error=str(error)[:1000],
        )
    detail_validation = report.get("detail_validation") or {}
    samples = tuple(
        {
            "external_job_id": item.external_job_id,
            "title": item.title,
            "location": item.location,
            "date_posted": (
                item.date_posted.isoformat() if item.date_posted is not None else None
            ),
        }
        for item in page.items[:3]
    )
    return ProfileLiveResult(
        name=target.name,
        url=target.url,
        passed=bool(page.items),
        elapsed_seconds=round(monotonic() - started, 3),
        method=profile.method,
        fetch_mode=profile.fetch_mode,
        generator=str(report.get("generator") or "") or None,
        confidence=round(confidence, 3),
        sample_items=int(report.get("sample_items") or 0),
        importable_items=int(report.get("importable_items") or 0),
        first_page_items=len(page.items),
        detail_mode=str(detail_validation.get("mode") or "") or None,
        detail_content_chars=(
            int(detail_validation["content_chars"])
            if detail_validation.get("content_chars") is not None
            else None
        ),
        selected_public_json=bool((report.get("api_probe") or {}).get("selected")),
        samples=samples,
    )


async def run(args: argparse.Namespace) -> list[LiveResult | ProfileLiveResult]:
    selected = tuple(
        target
        for target in TARGETS
        if (not args.site or target.name in args.site)
        and (not args.profile or target.expect_job_signal)
    )
    config = WebSearchServiceConfig(
        fetch_timeout_seconds=args.timeout,
        read_timeout_seconds=args.timeout,
        allow_fake_ip_proxy=args.allow_fake_ip_proxy,
    )
    crawler = Crawl4AIPageCrawler(
        default_timeout_seconds=args.timeout,
        default_max_response_bytes=5 * 1024 * 1024,
        allow_fake_ip_proxy=args.allow_fake_ip_proxy,
    )
    async with WebSearchService(config=config, browser_crawler=crawler) as service:
        results = []
        for target in selected:
            if args.profile:
                results.append(await evaluate_profile_target(service, target))
            else:
                results.append(
                    await evaluate_target(
                        service,
                        target,
                        timeout_seconds=args.timeout,
                    )
                )
        return results


def _looks_like_job_link(value: str) -> bool:
    path = urlsplit(value).path.casefold()
    if any(marker in path for marker in _JOB_PATH_MARKERS):
        return True
    segments = [segment for segment in path.split("/") if segment]
    return (
        len(segments) >= 2 and len(segments[-1]) == 36 and segments[-1].count("-") == 4
    )


def _remove_volatile_query(url: str) -> str:
    parsed = urlsplit(url)
    query = urlencode(
        [
            (key, value)
            for key, value in parse_qsl(parsed.query, keep_blank_values=True)
            if key.casefold() not in _VOLATILE_QUERY_KEYS
        ]
    )
    return urlunsplit((parsed.scheme, parsed.netloc, parsed.path, query, ""))


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--site",
        action="append",
        choices=tuple(target.name for target in TARGETS),
        help="Run only a named target; repeat for multiple targets.",
    )
    parser.add_argument("--timeout", type=float, default=35.0)
    parser.add_argument(
        "--profile",
        action="store_true",
        help=(
            "Run deterministic generic Profile inference and replay; entry-only "
            "targets such as tencent-home are skipped."
        ),
    )
    parser.add_argument(
        "--allow-fake-ip-proxy",
        action="store_true",
        help="Explicitly allow RFC 2544 fake-IP DNS answers from a local proxy.",
    )
    return parser.parse_args()


def main() -> None:
    results = asyncio.run(run(parse_args()))
    print(
        json.dumps([asdict(result) for result in results], ensure_ascii=False, indent=2)
    )
    if not results or any(not result.passed for result in results):
        raise SystemExit(1)


if __name__ == "__main__":
    main()
