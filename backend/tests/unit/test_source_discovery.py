from __future__ import annotations

import asyncio
from copy import deepcopy
from dataclasses import replace
from datetime import UTC, datetime, timedelta
import json
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock
from urllib.parse import parse_qsl, urlsplit

import pytest
from sqlalchemy.dialects import postgresql

from artifex.core.settings import LLMProfileSettings, Settings
from artifex.ingestion.source_discovery.identity import (
    build_source_job_identity,
    normalize_candidate_url,
    validate_allowed_url,
)
from artifex.ingestion.source_discovery.locator import (
    JobLocatorService,
    _contains_identifier,
    _replace_page_number,
)
from artifex.ingestion.source_discovery.parser import (
    CrawlParseError,
    CrawlExecutor,
    _parse_datetime,
    initial_page_state,
)
from artifex.ingestion.source_discovery.profiles import (
    CrawlProfileSpec,
    EndpointProfile,
    JsonRequestProfile,
)
from artifex.ingestion.source_discovery.profiler import (
    SourceProfileError,
    SourceProfiler,
    _adapt_replayed_pagination,
    _best_captured_job_response,
    _effective_profile_fetch_mode,
    _html_profile_has_import_path,
    _infer_html_endpoint_profile,
    _infer_json_endpoint_profile,
    _job_json_score,
    _pagination_capacity_variants,
    _remove_volatile_query,
    _sanitize_sample,
    _profile_matches_sample,
)
from artifex.ingestion.source_discovery.service import SourceDiscoveryService
from artifex.ingestion.source_discovery.worker import (
    SourceDiscoveryRunError,
    SourceDiscoveryWorker,
    _is_retryable_source_error,
    _safe_endpoint_reports,
    _safe_error_summary,
)
from artifex.models.data_source import DataSourceStatus
from artifex.models.outbox import OutboxEventType
from artifex.models.import_task import (
    ImportReviewStatus,
    ImportTask,
    ImportTaskOrigin,
    TaskStatus,
)
from artifex.models.source_discovery import (
    CandidateStatus,
    CrawlRunType,
    JobLocator,
    LocatorType,
)
from artifex.storage.postgres.outbox import OutboxRepository
from artifex.storage.postgres.source_discovery import (
    BindingLocatorContext,
    CandidateClaim,
    CrawlRunClaim,
    DiscoveryRunContext,
    EndpointRecord,
    LocatorRecord,
    SourceDiscoveryRepository,
    _capped_retry_delay,
    _fully_scanned_endpoint_ids,
    _locator_fingerprint,
    _scheduled_run_dedupe_key,
)
from artifex.websearch import (
    InvalidWebUrlError,
    ObservedJsonResponse,
    WebFetchError,
    WebFetchResponse,
)


def _response(
    url: str,
    *,
    body: bytes,
    status_code: int = 200,
    content_type: str = "text/html",
) -> WebFetchResponse:
    return WebFetchResponse(
        requested_url=url,
        final_url=url,
        fetched_at=datetime.now(UTC),
        status_code=status_code,
        content_type=content_type,
        headers={"content-type": content_type},
        content=body,
        content_digest="sha256:test",
        etag="etag-1",
        last_modified=None,
        redirect_chain=(),
        outcome="success" if 200 <= status_code < 300 else "http_state",
    )


class _FakeWebSearch:
    def __init__(
        self,
        *,
        crawl_body: bytes | None = None,
        content_type: str = "text/html",
    ) -> None:
        self.fetch_calls: list[str] = []
        self.crawl_calls: list[str] = []
        self.crawl_body = crawl_body or (
            b'<section><article class="job" data-id="REQ-42">'
            b'<a href="/jobs/42?utm_source=test">AI Engineer</a>'
            b'<span class="location">Shanghai</span>'
            b"</article></section>"
        )
        self.content_type = content_type

    async def fetch_page(self, request, **_kwargs):
        self.fetch_calls.append(request.url)
        if not request.url.endswith("/robots.txt"):
            return _response(
                request.url,
                body=self.crawl_body,
                content_type=self.content_type,
            )
        return _response(
            request.url,
            body=b"User-agent: *\nAllow: /\n",
            content_type="text/plain",
        )

    async def crawl_page(self, request, **_kwargs):
        self.crawl_calls.append(request.url)
        return _response(
            request.url,
            body=self.crawl_body,
            content_type=self.content_type,
        )


def test_source_discovery_error_summary_is_bounded_and_redacted() -> None:
    error = WebFetchError(
        "GET https://jobs.example.com/openings?token=url-secret#trace "
        "token=body-secret owner@example.com 13812345678",
        code="HTTP_429",
        retryable=True,
        status_code=429,
    )

    summary = _safe_error_summary(error)

    assert summary.startswith("HTTP_429: GET https://jobs.example.com/openings")
    assert "url-secret" not in summary
    assert "body-secret" not in summary
    assert "owner@example.com" not in summary
    assert "13812345678" not in summary
    assert "token=<redacted>" in summary


def test_source_discovery_retryability_follows_nested_web_fetch_error() -> None:
    try:
        try:
            raise WebFetchError(
                "source timed out",
                code="FETCH_TIMEOUT",
                retryable=True,
            )
        except WebFetchError as error:
            raise CrawlParseError("robots.txt 暂时无法访问") from error
    except CrawlParseError as error:
        assert _is_retryable_source_error(error) is True

    assert _is_retryable_source_error(RuntimeError("bug")) is False


def test_source_discovery_schedule_keys_and_retry_delays_allow_early_retry() -> None:
    scheduled_for = datetime(2026, 8, 24, 1, 2, 3, tzinfo=UTC)

    assert _scheduled_run_dedupe_key("source_1", scheduled_for) != (
        _scheduled_run_dedupe_key(
            "source_1",
            scheduled_for.replace(second=33),
        )
    )
    assert _capped_retry_delay(
        timedelta(seconds=30),
        timedelta(hours=1),
        consecutive_failures=1,
    ) == timedelta(seconds=30)
    assert _capped_retry_delay(
        timedelta(seconds=30),
        timedelta(hours=1),
        consecutive_failures=2,
    ) == timedelta(seconds=60)
    assert _capped_retry_delay(
        timedelta(seconds=30),
        timedelta(hours=1),
        consecutive_failures=20,
    ) == timedelta(hours=1)


def test_source_profiler_preserves_retryable_crawl_failure() -> None:
    class _Executor:
        async def ensure_robots_allowed(self, _url, **_kwargs) -> None:
            return None

    class _UnavailableWebSearch(_FakeWebSearch):
        async def crawl_page(self, _request, **_kwargs):
            raise WebFetchError(
                "source is in cooldown",
                code="SOURCE_COOLDOWN",
                retryable=True,
                status_code=429,
            )

    profiler = object.__new__(SourceProfiler)
    profiler._executor = _Executor()
    profiler._web_search = _UnavailableWebSearch()
    endpoint = EndpointRecord(
        endpoint_id="endpoint_retryable",
        source_id="src_1",
        name="Jobs",
        url="https://jobs.example.com/openings",
        endpoint_type="listing",
        fetch_mode="browser",
        scope_json={},
        priority=100,
        enabled=True,
        endpoint_status="pending",
    )

    async def run() -> None:
        with pytest.raises(SourceProfileError) as caught:
            await profiler._profile_endpoint(
                endpoint,
                allowed_domains=("example.com",),
            )
        assert caught.value.code == "SOURCE_TEMPORARILY_UNAVAILABLE"
        assert caught.value.retryable is True

    asyncio.run(run())


def test_source_profiler_preserves_retryability_across_endpoint_aggregation() -> None:
    profiler = object.__new__(SourceProfiler)
    profiler._profile_endpoint = AsyncMock(  # type: ignore[method-assign]
        side_effect=SourceProfileError(
            "SOURCE_COOLDOWN",
            "source is in cooldown",
            retryable=True,
        )
    )
    context = SimpleNamespace(
        endpoints=(
            EndpointRecord(
                endpoint_id="endpoint_retryable",
                source_id="src_1",
                name="Jobs",
                url="https://jobs.example.com/openings",
                endpoint_type="listing",
                fetch_mode="browser",
                scope_json={},
                priority=100,
                enabled=True,
                endpoint_status="pending",
            ),
        ),
        allowed_domains=("example.com",),
    )

    async def run() -> None:
        with pytest.raises(SourceProfileError) as caught:
            await profiler.generate(context)
        assert caught.value.code == "SOURCE_PROFILE_REPLAY_FAILED"
        assert caught.value.retryable is True
        assert caught.value.source_status == "degraded"

    asyncio.run(run())


def test_source_discovery_worker_propagates_retryable_run_failure() -> None:
    worker = SourceDiscoveryWorker(
        MagicMock(),
        MagicMock(),
        MagicMock(),
        MagicMock(),
        MagicMock(),
        Settings(_env_file=None),
        worker_id="source-worker-test",
    )
    claim = CrawlRunClaim(
        run_id="run_retryable",
        workspace_id="ws_1",
        source_id="source_1",
        run_type=CrawlRunType.INCREMENTAL.value,
        worker_id="source-worker-test",
        attempt_count=1,
        reclaimed=False,
    )
    worker._maintain_run_lease = AsyncMock()  # type: ignore[method-assign]
    worker._load_run_context = AsyncMock(  # type: ignore[method-assign]
        return_value=SimpleNamespace(active_profile_id="profile_1")
    )
    worker._discover_source = AsyncMock(  # type: ignore[method-assign]
        side_effect=WebFetchError(
            "source timed out",
            code="FETCH_TIMEOUT",
            retryable=True,
        )
    )
    fail_run = AsyncMock()
    worker._fail_run = fail_run  # type: ignore[method-assign]

    asyncio.run(worker._process_run_with_lease(claim))

    fail_run.assert_awaited_once()
    assert fail_run.await_args.kwargs["retryable"] is True


def test_source_discovery_worker_fails_run_with_endpoint_reports() -> None:
    worker = SourceDiscoveryWorker(
        MagicMock(),
        MagicMock(),
        MagicMock(),
        MagicMock(),
        MagicMock(),
        Settings(_env_file=None),
        worker_id="source-worker-test",
    )
    claim = CrawlRunClaim(
        run_id="run_all_endpoints_failed",
        workspace_id="ws_1",
        source_id="source_1",
        run_type=CrawlRunType.INCREMENTAL.value,
        worker_id="source-worker-test",
        attempt_count=1,
        reclaimed=False,
    )
    error = SourceDiscoveryRunError(
        "SOURCE_DISCOVERY_ENDPOINTS_FAILED",
        "所有启用入口均回放失败",
        retryable=False,
        endpoint_reports=(
            {
                "endpoint_id": "endpoint_1",
                "status": "failed",
                "error_code": "ROBOTS_DISALLOWED",
                "message": "robots.txt 不允许抓取",
                "retryable": False,
            },
        ),
    )
    worker._maintain_run_lease = AsyncMock()  # type: ignore[method-assign]
    worker._load_run_context = AsyncMock(  # type: ignore[method-assign]
        return_value=SimpleNamespace(active_profile_id="profile_1")
    )
    worker._discover_source = AsyncMock(  # type: ignore[method-assign]
        side_effect=error
    )
    fail_run = AsyncMock()
    worker._fail_run = fail_run  # type: ignore[method-assign]

    asyncio.run(worker._process_run_with_lease(claim))

    fail_run.assert_awaited_once()
    assert fail_run.await_args.args[1] is error
    assert fail_run.await_args.kwargs["retryable"] is False
    assert _safe_endpoint_reports(error) == (
        {
            "endpoint_id": "endpoint_1",
            "status": "failed",
            "error_code": "ROBOTS_DISALLOWED",
            "message": "robots.txt 不允许抓取",
            "retryable": False,
        },
    )


def _discovery_run_claim() -> CrawlRunClaim:
    return CrawlRunClaim(
        run_id="crawl_001",
        workspace_id="ws_default",
        source_id="src_001",
        run_type=CrawlRunType.INCREMENTAL.value,
        worker_id="discovery-worker",
        attempt_count=1,
        reclaimed=False,
    )


def _discovery_run_context(*endpoint_ids: str) -> DiscoveryRunContext:
    profiles = [
        EndpointProfile.model_validate(
            {
                "endpoint_id": endpoint_id,
                "method": "html",
                "fetch_mode": "browser",
                "entry_url": f"https://jobs.example.com/{endpoint_id}",
                "html": {
                    "item_selector": ".job",
                    "fields": {
                        "external_id": {"attribute": "data-id"},
                        "detail_url": {"selector": "a", "attribute": "href"},
                        "title": {"selector": "a"},
                    },
                },
                "pagination": {
                    "type": "page_number",
                    "page_param": "page",
                    "start_page": 1,
                },
            }
        )
        for endpoint_id in endpoint_ids
    ]
    return DiscoveryRunContext(
        run_id="crawl_001",
        workspace_id="ws_default",
        source_id="src_001",
        run_type=CrawlRunType.INCREMENTAL.value,
        requested_endpoint_ids=None,
        allowed_domains=("example.com",),
        crawl_interval_seconds=3600,
        active_profile_id="profile_001",
        profile_json=CrawlProfileSpec(endpoints=profiles).model_dump(mode="json"),
        endpoints=tuple(
            EndpointRecord(
                endpoint_id=endpoint_id,
                source_id="src_001",
                name=endpoint_id,
                url=f"https://jobs.example.com/{endpoint_id}",
                endpoint_type="listing",
                fetch_mode="browser",
                scope_json={},
                priority=index,
                enabled=True,
                endpoint_status="active",
            )
            for index, endpoint_id in enumerate(endpoint_ids)
        ),
        checkpoints=(),
    )


def _discovery_run_worker(
    monkeypatch: pytest.MonkeyPatch,
    *,
    completed: dict[str, object],
    events: list[object],
) -> SourceDiscoveryWorker:
    class FakeSession:
        def __init__(self) -> None:
            self.info: dict[str, object] = {}
            self.commit = AsyncMock()
            self.rollback = AsyncMock()

        async def __aenter__(self) -> "FakeSession":
            return self

        async def __aexit__(self, *_args: object) -> None:
            return None

    class CompletingRepository:
        def __init__(self, _session: FakeSession) -> None:
            return None

        async def complete_run(
            self,
            claim: CrawlRunClaim,
            *,
            now: datetime,
            stats_json: dict[str, object],
        ) -> bool:
            completed["claim"] = claim
            completed["stats_json"] = deepcopy(stats_json)
            return True

    class RecordingOutbox:
        def __init__(self, _session: FakeSession) -> None:
            return None

        def enqueue(self, *, event_type: object, **_payload: object) -> None:
            events.append(event_type)

    monkeypatch.setattr(
        "artifex.ingestion.source_discovery.worker.SourceDiscoveryRepository",
        CompletingRepository,
    )
    monkeypatch.setattr(
        "artifex.ingestion.source_discovery.worker.OutboxRepository",
        RecordingOutbox,
    )
    worker = object.__new__(SourceDiscoveryWorker)
    worker._worker_id = "discovery-worker"
    worker._session_factory = lambda: FakeSession()
    return worker


def test_discovery_run_keeps_going_when_one_endpoint_fails(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    completed: dict[str, object] = {}
    events: list[object] = []
    worker = _discovery_run_worker(monkeypatch, completed=completed, events=events)
    succeeded_stats = {
        "endpoint_id": "endpoint_2",
        "status": "succeeded",
        "pages": 1,
        "items": 3,
        "invalid_items": 0,
        "listing_exhausted": True,
    }
    worker._discover_endpoint = AsyncMock(  # type: ignore[method-assign]
        side_effect=[
            WebFetchError(
                "fetch https://jobs.example.com/endpoint_1?token=secret timed out",
                code="FETCH_TIMEOUT",
                retryable=True,
            ),
            succeeded_stats,
        ]
    )

    asyncio.run(
        worker._discover_source(
            _discovery_run_claim(),
            _discovery_run_context("endpoint_1", "endpoint_2"),
        )
    )

    assert worker._discover_endpoint.await_count == 2
    stats = completed["stats_json"]
    assert stats["endpoints"] == [
        {
            "endpoint_id": "endpoint_1",
            "status": "failed",
            "error_code": "FETCH_TIMEOUT",
            "message": "fetch https://jobs.example.com/endpoint_1 timed out",
            "retryable": True,
        },
        succeeded_stats,
    ]
    assert _fully_scanned_endpoint_ids(stats) == ("endpoint_2",)
    assert events == [OutboxEventType.SOURCE_DISCOVERY_COMPLETED]


def test_discovery_run_fails_only_when_every_endpoint_fails(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    completed: dict[str, object] = {}
    events: list[object] = []
    worker = _discovery_run_worker(monkeypatch, completed=completed, events=events)
    worker._discover_endpoint = AsyncMock(  # type: ignore[method-assign]
        side_effect=[
            WebFetchError("source timed out", code="FETCH_TIMEOUT", retryable=True),
            RuntimeError("selector matched nothing"),
        ]
    )

    with pytest.raises(SourceDiscoveryRunError) as caught:
        asyncio.run(
            worker._discover_source(
                _discovery_run_claim(),
                _discovery_run_context("endpoint_1", "endpoint_2"),
            )
        )

    error = caught.value
    assert worker._discover_endpoint.await_count == 2
    assert error.code == "SOURCE_DISCOVERY_ENDPOINTS_FAILED"
    assert error.retryable is True
    assert _is_retryable_source_error(error) is True
    assert _safe_endpoint_reports(error) == (
        {
            "endpoint_id": "endpoint_1",
            "status": "failed",
            "error_code": "FETCH_TIMEOUT",
            "message": "source timed out",
            "retryable": True,
        },
        {
            "endpoint_id": "endpoint_2",
            "status": "failed",
            "error_code": "RUNTIMEERROR",
            "message": "selector matched nothing",
            "retryable": False,
        },
    )
    assert completed == {}
    assert events == []


def test_source_discovery_worker_cancellation_releases_run_claim() -> None:
    worker = SourceDiscoveryWorker(
        MagicMock(),
        MagicMock(),
        MagicMock(),
        MagicMock(),
        MagicMock(),
        Settings(_env_file=None),
        worker_id="source-worker-test",
    )
    claim = CrawlRunClaim(
        run_id="run_cancelled",
        workspace_id="ws_1",
        source_id="source_1",
        run_type=CrawlRunType.INCREMENTAL.value,
        worker_id="source-worker-test",
        attempt_count=1,
        reclaimed=False,
    )
    discovery_started = asyncio.Event()

    async def maintain_lease(_claim, _lease_lost) -> None:
        await asyncio.Future()

    async def discover(_claim, _context) -> None:
        discovery_started.set()
        await asyncio.Future()

    worker._maintain_run_lease = maintain_lease  # type: ignore[method-assign]
    worker._load_run_context = AsyncMock(  # type: ignore[method-assign]
        return_value=SimpleNamespace(active_profile_id="profile_1")
    )
    worker._discover_source = discover  # type: ignore[method-assign]
    release_run = AsyncMock()
    worker._release_run = release_run  # type: ignore[method-assign]
    fail_run = AsyncMock()
    worker._fail_run = fail_run  # type: ignore[method-assign]

    async def exercise() -> None:
        task = asyncio.create_task(worker._process_run_with_lease(claim))
        await discovery_started.wait()
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task

    asyncio.run(exercise())

    release_run.assert_awaited_once_with(claim)
    fail_run.assert_not_awaited()


def test_crawl_executor_replays_html_profile_through_crawl4ai_facade() -> None:
    web_search = _FakeWebSearch()
    profile = EndpointProfile.model_validate(
        {
            "endpoint_id": "endpoint_1",
            "method": "html",
            "fetch_mode": "browser",
            "entry_url": "https://jobs.example.com/openings",
            "html": {
                "item_selector": ".job",
                "fields": {
                    "external_id": {"attribute": "data-id"},
                    "detail_url": {"selector": "a", "attribute": "href"},
                    "title": {"selector": "a"},
                    "location": {"selector": ".location"},
                },
            },
            "pagination": {
                "type": "page_number",
                "page_param": "page",
                "start_page": 1,
            },
        }
    )

    page = asyncio.run(
        CrawlExecutor(web_search).fetch(
            profile,
            initial_page_state(profile),
            allowed_domains=("example.com",),
        )
    )

    assert web_search.fetch_calls == ["https://jobs.example.com/robots.txt"]
    assert web_search.crawl_calls == ["https://jobs.example.com/openings?page=1"]
    assert len(page.items) == 1
    item = page.items[0]
    assert item.external_job_id == "REQ-42"
    assert item.detail_url == "https://jobs.example.com/jobs/42"
    assert item.title == "AI Engineer"
    assert item.location == "Shanghai"
    assert page.next_state is not None
    assert page.next_state.url.endswith("?page=2")


def test_source_job_identity_prefers_external_id_and_normalizes_tracking() -> None:
    identity = build_source_job_identity(
        source_id="src_1",
        endpoint_id="endpoint_1",
        external_job_id=" REQ-42 ",
        detail_url="https://jobs.example.com/jobs/42?utm_source=x",
        api_resource_url=None,
        title="AI Engineer",
        location="Shanghai",
    )

    assert identity.source_job_key == "src_1:external_id:REQ-42"
    assert identity.kind == "external_id"
    assert identity.stable is True
    assert (
        normalize_candidate_url(
            "HTTPS://Jobs.Example.com/jobs/42/?utm_source=x&lang=zh#top"
        )
        == "https://jobs.example.com/jobs/42?lang=zh"
    )
    assert (
        validate_allowed_url(
            "HTTPS://Jobs.Example.com/#/official/social/?workLocationCode=domestic",
            ("example.com",),
            preserve_fragment=True,
        )
        == "https://jobs.example.com/#/official/social/?workLocationCode=domestic"
    )
    with pytest.raises(InvalidWebUrlError):
        validate_allowed_url(
            "https://example.com.evil.test/jobs/42",
            ("example.com",),
        )


def test_json_cursor_and_sitemap_profiles_replay_through_crawl4ai_facade() -> None:
    json_web_search = _FakeWebSearch(
        crawl_body=json.dumps(
            {
                "items": [
                    {
                        "id": "REQ-43",
                        "url": "/jobs/43",
                        "title": "ML Engineer",
                    }
                ],
                "nextCursor": "cursor-2",
            }
        ).encode(),
        content_type="application/json",
    )
    json_profile = EndpointProfile.model_validate(
        {
            "endpoint_id": "endpoint_json",
            "method": "json_api",
            "entry_url": "https://jobs.example.com/api/jobs",
            "json_api": {
                "items_path": "$.items",
                "fields": {
                    "external_id_path": "$.id",
                    "detail_url_path": "$.url",
                    "title_path": "$.title",
                },
            },
            "pagination": {
                "type": "cursor",
                "cursor_path": "$.nextCursor",
                "cursor_param": "cursor",
            },
        }
    )

    json_page = asyncio.run(
        CrawlExecutor(json_web_search).fetch(
            json_profile,
            initial_page_state(json_profile),
            allowed_domains=("example.com",),
        )
    )

    assert json_page.items[0].external_job_id == "REQ-43"
    assert json_page.items[0].detail_url == "https://jobs.example.com/jobs/43"
    assert json_page.next_state is not None
    assert json_page.next_state.cursor_token == "cursor-2"
    assert json_page.next_state.url.endswith("?cursor=cursor-2")
    assert json_web_search.fetch_calls[-1] == "https://jobs.example.com/api/jobs"
    assert json_web_search.crawl_calls == []

    sitemap_web_search = _FakeWebSearch(
        crawl_body=(
            '<?xml version="1.0"?>'
            '<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">'
            "<url><loc>https://jobs.example.com/jobs/44</loc>"
            "<lastmod>2026-08-23</lastmod></url>"
            "<url><loc>https://jobs.example.com/about</loc></url>"
            "</urlset>"
        ).encode(),
        content_type="application/xml",
    )
    sitemap_profile = EndpointProfile.model_validate(
        {
            "endpoint_id": "endpoint_sitemap",
            "method": "sitemap",
            "entry_url": "https://jobs.example.com/sitemap.xml",
            "sitemap": {"include_pattern": "/jobs/"},
        }
    )

    sitemap_page = asyncio.run(
        CrawlExecutor(sitemap_web_search).fetch(
            sitemap_profile,
            initial_page_state(sitemap_profile),
            allowed_domains=("example.com",),
        )
    )

    assert [item.detail_url for item in sitemap_page.items] == [
        "https://jobs.example.com/jobs/44"
    ]
    assert sitemap_page.items[0].date_posted == datetime(2026, 8, 23, tzinfo=UTC)
    assert sitemap_page.next_state is None


def test_dynamic_api_shape_scoring_and_cache_buster_removal() -> None:
    tencent_payload = json.dumps(
        {
            "Code": 200,
            "Data": {
                "Posts": [
                    {
                        "RecruitPostId": 10002955,
                        "RecruitPostName": "Producer",
                        "LocationName": "Los Angeles",
                        "LastUpdateTime": "2026年08月21日",
                        "Responsibility": "Build creator partnerships",
                        "PostURL": "https://outside.example/jobs/10002955",
                    },
                    {
                        "RecruitPostId": 10002956,
                        "RecruitPostName": "AI Engineer",
                        "LocationName": "Shenzhen",
                        "LastUpdateTime": "2026年08月20日",
                        "Responsibility": "Build AI systems",
                        "PostURL": "https://outside.example/jobs/10002956",
                    },
                ]
            },
        }
    ).encode()
    category_payload = json.dumps(
        {
            "Data": [
                {
                    "CategoryId": "40001",
                    "CategoryName": "Technical",
                    "PostNumber": 834,
                }
            ]
        }
    ).encode()

    assert _job_json_score(tencent_payload) >= 9
    assert _job_json_score(category_payload) < 9
    inferred = _infer_json_endpoint_profile(
        endpoint_id="endpoint_tencent",
        entry_url=(
            "https://careers.tencent.com/api/post/Query?"
            "pageIndex=1&pageSize=10&language=zh-cn"
        ),
        content=tencent_payload,
        allowed_domains=("careers.tencent.com",),
        fetch_mode="auto",
    )
    assert inferred is not None
    assert inferred.method == "json_api"
    assert inferred.entry_url.endswith("pageIndex=1&pageSize=10&language=zh-cn")
    assert inferred.json_api is not None
    assert inferred.json_api.items_path == "$.Data.Posts"
    assert inferred.json_api.fields.external_id_path == "$.RecruitPostId"
    assert inferred.json_api.fields.title_path == "$.RecruitPostName"
    assert inferred.json_api.fields.detail_url_path is None
    assert inferred.json_api.fields.date_posted_path == "$.LastUpdateTime"
    assert inferred.pagination.page_param == "pageIndex"
    assert inferred.pagination.page_size_param == "pageSize"
    assert _remove_volatile_query(
        "https://careers.tencent.com/api/post/Query?"
        "timestamp=1787492646672&pageIndex=1&keyword=&language=zh-cn&"
        "access_token=do-not-persist&X-Amz-Signature=signed#result"
    ) == (
        "https://careers.tencent.com/api/post/Query?pageIndex=1&keyword=&language=zh-cn"
    )
    assert _parse_datetime("2026年08月21日") == datetime(
        2026,
        8,
        21,
        tzinfo=UTC,
    )
    assert _parse_datetime("1784804755") == datetime.fromtimestamp(
        1784804755,
        tz=UTC,
    )
    assert _parse_datetime("1784804755000") == datetime.fromtimestamp(
        1784804755,
        tz=UTC,
    )
    assert _parse_datetime("0001-01-01T00:00:00") is None
    assert _parse_datetime("0001-01-01") is None
    assert _parse_datetime("发布于 2026-08-25") == datetime(
        2026,
        8,
        25,
        tzinfo=UTC,
    )


def test_generic_json_shape_inference_and_news_rejection() -> None:
    generic_jobs = json.dumps(
        {
            "payload": {
                "vacancies": [
                    {
                        "vacancyRef": "VX-101",
                        "vacancyTitle": "Robotics Engineer",
                        "workRegion": "Singapore",
                        "summaryText": "Build and validate robotics systems. " * 3,
                    },
                    {
                        "vacancyRef": "VX-102",
                        "vacancyTitle": "Controls Engineer",
                        "workRegion": "Tokyo",
                        "summaryText": "Design and validate control systems. " * 3,
                    },
                ]
            }
        }
    ).encode()
    news = json.dumps(
        {
            "items": [
                {"id": 101, "title": "Quarterly update", "url": "/news/101"},
                {"id": 102, "title": "Product launch", "url": "/news/102"},
            ]
        }
    ).encode()
    generic_name_jobs = json.dumps(
        {
            "openPositions": [
                {
                    "id": "OP-1",
                    "name": "Compiler Engineer",
                    "region": "Berlin",
                    "detailUrl": "/roles/compiler-engineer",
                },
                {
                    "id": "OP-2",
                    "name": "Product Designer",
                    "region": "Remote",
                    "detailUrl": "/roles/product-designer",
                },
            ]
        }
    ).encode()
    nested_departments = json.dumps(
        {
            "jobs": {
                "departments": [
                    {"id": "DEP-1", "name": "Engineering"},
                    {"id": "DEP-2", "name": "Design"},
                ]
            }
        }
    ).encode()
    location_filters = json.dumps(
        {
            "data": {
                "city_list": [
                    {"code": "CT_11", "name": "Beijing", "location_type": 3},
                    {"code": "CT_31", "name": "Shanghai", "location_type": 3},
                ]
            }
        }
    ).encode()

    profile = _infer_json_endpoint_profile(
        endpoint_id="endpoint_generic_json",
        entry_url="https://careers.example.com/feed?batch=1",
        content=generic_jobs,
        allowed_domains=("careers.example.com",),
        fetch_mode="auto",
    )

    assert profile is not None
    assert profile.json_api is not None
    assert profile.json_api.items_path == "$.payload.vacancies"
    assert profile.json_api.fields.external_id_path == "$.vacancyRef"
    assert profile.json_api.fields.title_path == "$.vacancyTitle"
    assert profile.json_api.fields.location_path == "$.workRegion"
    assert profile.json_api.fields.description_path == "$.summaryText"
    generic_name_profile = _infer_json_endpoint_profile(
        endpoint_id="endpoint_generic_name_json",
        entry_url="https://careers.example.com/feed",
        content=generic_name_jobs,
        allowed_domains=("careers.example.com",),
        fetch_mode="auto",
    )
    assert generic_name_profile is not None
    assert generic_name_profile.json_api is not None
    assert generic_name_profile.json_api.items_path == "$.openPositions"
    assert generic_name_profile.json_api.fields.title_path == "$.name"
    assert _job_json_score(news) < 9
    assert _job_json_score(nested_departments) < 9
    assert _job_json_score(location_filters) < 9


def test_json_profile_combines_recruiting_duties_requirements_and_locations() -> None:
    payload = json.dumps(
        {
            "Data": [
                {
                    "Id": f"portal-{index}",
                    "JobAdId": 1000 + index,
                    "JobAdName": f"AI Engineer (J{index})",
                    "PostDate": "2026-08-20T09:00:00",
                    "EndTime": "2027-08-20T09:00:00",
                    "LocNames": ["北京", {"name": "合肥"}],
                    "Duty": "负责大模型训练、推理和产品落地。" * 4,
                    "Require": "熟悉 Python、机器学习和分布式系统。" * 4,
                }
                for index in (1, 2)
            ]
        },
        ensure_ascii=False,
    ).encode()
    profile = _infer_json_endpoint_profile(
        endpoint_id="endpoint_jobad",
        entry_url="https://careers.example.com/api/Jobad/GetJobAdPageList",
        content=payload,
        allowed_domains=("example.com",),
        fetch_mode="http",
    )

    assert profile is not None
    assert profile.json_api is not None
    assert profile.json_api.fields.external_id_path == "$.JobAdId"
    assert profile.json_api.fields.title_path == "$.JobAdName"
    assert profile.json_api.fields.date_posted_path == "$.PostDate"
    assert profile.json_api.fields.location_path == "$.LocNames"
    assert profile.json_api.fields.description_path == "$.Duty"
    assert profile.json_api.fields.description_paths == ["$.Require"]

    page = asyncio.run(
        CrawlExecutor(
            _FakeWebSearch(crawl_body=payload, content_type="application/json")
        ).fetch(
            profile,
            initial_page_state(profile),
            allowed_domains=("example.com",),
        )
    )
    assert page.items[0].external_job_id == "1001"
    assert page.items[0].location == "北京、合肥"
    assert page.items[0].date_posted == datetime(2026, 8, 20, 9, tzinfo=UTC)
    assert page.items[0].description is not None
    assert "负责大模型训练" in page.items[0].description
    assert "熟悉 Python" in page.items[0].description


def test_json_profile_prefers_populated_case_variant_and_business_duties() -> None:
    payload = json.dumps(
        {
            "result": [
                {
                    "jobId": 3000 + index,
                    "jobname": f"硬件工程师 {index}",
                    "jobName": None,
                    "jobAddress": "中国/杭州",
                    "workPlace": None,
                    "releaseDate": "2026-05-29T17:50:01.000+0800",
                    "lastUpdateDate": "2026-05-29T17:49:59.000+0800",
                    "mainBusiness": "负责算力集群硬件系统方案设计和工程交付。" * 4,
                    "jobRequire": "掌握电子技术、硬件设计及跨团队协作能力。" * 4,
                }
                for index in (1, 2)
            ]
        },
        ensure_ascii=False,
    ).encode()
    profile = _infer_json_endpoint_profile(
        endpoint_id="endpoint_case_variants",
        entry_url="https://careers.example.com/api/openings",
        content=payload,
        allowed_domains=("example.com",),
        fetch_mode="http",
    )

    assert profile is not None
    assert profile.json_api is not None
    assert profile.json_api.fields.title_path == "$.jobname"
    assert profile.json_api.fields.location_path == "$.jobAddress"
    assert profile.json_api.fields.date_posted_path == "$.releaseDate"
    assert profile.json_api.fields.description_path == "$.mainBusiness"
    assert profile.json_api.fields.description_paths == ["$.jobRequire"]


def test_offset_pagination_rewrites_browser_query_and_body_until_total() -> None:
    listing_url = "https://jobs.example.com/experienced/position"
    api_url = (
        "https://jobs.example.com/api/search/job/posts?offset=0&limit=10&portal_type=2"
    )

    def response_body(offset: int, count: int) -> bytes:
        return json.dumps(
            {
                "data": {
                    "count": 5,
                    "job_post_list": [
                        {
                            "job_id": f"JOB-{number}",
                            "title": f"Engineer {number}",
                            "location": "Shanghai",
                            "description": "Build reliable distributed systems. " * 5,
                        }
                        for number in range(offset, offset + count)
                    ],
                }
            }
        ).encode()

    profile = _infer_json_endpoint_profile(
        endpoint_id="endpoint_offset",
        entry_url=listing_url,
        resource_url=api_url,
        content=response_body(0, 3),
        allowed_domains=("example.com",),
        fetch_mode="browser",
        browser_response_url=api_url,
        browser_response_method="POST",
        browser_request_json={"offset": 0, "limit": 10, "portal_type": 2},
    )
    assert profile is not None
    assert profile.json_api is not None
    assert profile.pagination.type == "offset"
    assert profile.pagination.offset_param == "offset"
    assert profile.pagination.offset_body_path == "$.offset"
    assert profile.pagination.page_size_param == "limit"
    assert profile.pagination.page_size_body_path == "$.limit"
    assert profile.pagination.page_size == 200
    assert profile.pagination.total_items_path == "$.data.count"
    assert profile.json_api.browser_response_query == {"portal_type": "2"}
    assert [
        variant.pagination.page_size
        for variant in _pagination_capacity_variants(
            profile,
            observed_page_size=10,
            adaptive=True,
        )
    ] == [200, 100, 50, 20, 10]

    class _OffsetBrowserWebSearch(_FakeWebSearch):
        def __init__(self) -> None:
            super().__init__()
            self.rewrites = []

        async def crawl_page(self, request, **_kwargs):
            self.crawl_calls.append(request.url)
            rewrite = request.browser_json_page_rewrite
            assert rewrite is not None
            self.rewrites.append(rewrite)
            offset = rewrite.page_number
            count = 3 if offset == 0 else 2
            observed_url = (
                "https://jobs.example.com/api/search/job/posts?"
                f"offset={offset}&limit={rewrite.page_size}&portal_type=2"
            )
            observed = ObservedJsonResponse(
                url=observed_url,
                request_method="POST",
                status_code=200,
                content_type="application/json",
                content=response_body(offset, count),
                content_digest=f"sha256:offset-{offset}",
                request_json={"offset": offset, "limit": rewrite.page_size},
            )
            return replace(
                _response(request.url, body=b"<main>Jobs</main>"),
                observed_json_responses=(observed,),
            )

    search = _OffsetBrowserWebSearch()
    executor = CrawlExecutor(search)
    first = asyncio.run(
        executor.fetch(
            profile, initial_page_state(profile), allowed_domains=("example.com",)
        )
    )
    assert first.total_items == 5
    assert first.next_state is not None
    assert first.next_state.offset == 3
    assert first.next_state.page_no == 2
    second = asyncio.run(
        executor.fetch(profile, first.next_state, allowed_domains=("example.com",))
    )
    assert [item.external_job_id for item in first.items + second.items] == [
        "JOB-0",
        "JOB-1",
        "JOB-2",
        "JOB-3",
        "JOB-4",
    ]
    assert second.next_state is None
    assert [rewrite.page_number for rewrite in search.rewrites] == [0, 3]
    assert all(rewrite.query_page_param == "offset" for rewrite in search.rewrites)
    assert all(rewrite.body_page_path == "$.offset" for rewrite in search.rewrites)


def test_browser_json_capture_retries_once_when_initial_navigation_misses_api() -> None:
    listing_url = "https://jobs.example.com/openings"
    api_url = "https://jobs.example.com/api/positions?offset=0&limit=10"
    payload = json.dumps(
        {
            "data": {
                "total": 2,
                "positions": [
                    {
                        "jobId": f"JOB-{number}",
                        "title": f"Engineer {number}",
                        "description": "Build reliable distributed systems. " * 5,
                    }
                    for number in (1, 2)
                ],
            }
        }
    ).encode()
    profile = _infer_json_endpoint_profile(
        endpoint_id="endpoint_browser_retry",
        entry_url=listing_url,
        resource_url=api_url,
        content=payload,
        allowed_domains=("example.com",),
        fetch_mode="browser",
        browser_response_url=api_url,
        browser_response_method="GET",
    )
    assert profile is not None

    class _DelayedCaptureWebSearch(_FakeWebSearch):
        async def crawl_page(self, request, **_kwargs):
            self.crawl_calls.append(request.url)
            if len(self.crawl_calls) == 1:
                return _response(request.url, body=b"<main>Jobs</main>")
            rewrite = request.browser_json_page_rewrite
            assert rewrite is not None
            observed = ObservedJsonResponse(
                url=(
                    "https://jobs.example.com/api/positions?"
                    f"offset=0&limit={rewrite.page_size}"
                ),
                request_method="GET",
                status_code=200,
                content_type="application/json",
                content=payload,
                content_digest="sha256:captured-on-retry",
            )
            return replace(
                _response(request.url, body=b"<main>Jobs</main>"),
                observed_json_responses=(observed,),
            )

    search = _DelayedCaptureWebSearch()
    page = asyncio.run(
        CrawlExecutor(search).fetch(
            profile,
            initial_page_state(profile),
            allowed_domains=("example.com",),
        )
    )

    assert len(search.crawl_calls) == 2
    assert [item.external_job_id for item in page.items] == ["JOB-1", "JOB-2"]


def test_page_number_uses_reported_capacity_when_has_next_is_incorrect() -> None:
    api_url = "https://jobs.example.com/api/positions?pageNum=1&pageSize=10"

    def response_body(page_no: int) -> bytes:
        start = (page_no - 1) * 10
        records = [
            {
                "jobId": f"JOB-{number}",
                "jobName": f"Engineer {number}",
                "description": "Build reliable distributed systems. " * 5,
            }
            for number in range(start, min(start + 10, 25))
        ]
        return json.dumps(
            {
                "result": {
                    "total": 25,
                    "pages": 3,
                    "pageSize": 10,
                    "hasNextPage": False,
                    "list": records,
                }
            }
        ).encode()

    profile = _infer_json_endpoint_profile(
        endpoint_id="endpoint_capped_capacity",
        entry_url=api_url,
        content=response_body(1),
        allowed_domains=("example.com",),
        fetch_mode="http",
    )
    assert profile is not None
    assert profile.pagination.page_size == 200
    assert profile.pagination.response_page_size_path == "$.result.pageSize"
    assert profile.pagination.has_next_path == "$.result.hasNextPage"

    class _CappedPageWebSearch(_FakeWebSearch):
        async def fetch_page(self, request, **kwargs):
            if request.url.endswith("/robots.txt"):
                return await super().fetch_page(request, **kwargs)
            page_no = int(dict(parse_qsl(urlsplit(request.url).query))["pageNum"])
            return _response(
                request.url,
                body=response_body(page_no),
                content_type="application/json",
            )

    async def fetch_pages() -> tuple[list[int], object]:
        executor = CrawlExecutor(_CappedPageWebSearch())
        state = initial_page_state(profile)
        counts = []
        first = None
        while state is not None:
            page = await executor.fetch(
                profile,
                state,
                allowed_domains=("example.com",),
            )
            if first is None:
                first = page
            counts.append(len(page.items))
            state = page.next_state
        assert first is not None
        return counts, first

    counts, first = asyncio.run(fetch_pages())
    assert counts == [10, 10, 5]
    assert first.response_page_size == 10
    adapted = _adapt_replayed_pagination(
        profile,
        replace(first, total_items=1399),
        adaptive=True,
    )
    assert adapted.pagination.page_size == 10
    assert adapted.incremental.maximum_pages == 140


def test_page_number_stops_at_total_when_total_pages_metadata_is_stale() -> None:
    api_url = "https://jobs.example.com/api/positions"

    def response_body(page_no: int) -> bytes:
        start = (page_no - 1) * 200
        records = [
            {
                "jobId": f"JOB-{number}",
                "jobName": f"Engineer {number}",
                "description": "Build reliable distributed systems. " * 5,
            }
            for number in range(start, min(start + 200, 491))
        ]
        return json.dumps(
            {
                "data": {
                    "total": 491,
                    "pages": 6 if page_no == 3 else 50,
                    "size": len(records) if page_no == 3 else 10,
                    "list": records,
                }
            }
        ).encode()

    profile = _infer_json_endpoint_profile(
        endpoint_id="endpoint_stale_total_pages",
        entry_url=api_url,
        content=response_body(1),
        allowed_domains=("example.com",),
        fetch_mode="http",
        browser_request_json={"pageNum": 1, "pageSize": 10},
        http_request=JsonRequestProfile.model_validate(
            {
                "method": "POST",
                "body": {"pageNum": 1, "pageSize": 10},
            }
        ),
        optimize_request_page_size=True,
    )
    assert profile is not None
    assert profile.pagination.page_size == 200
    assert profile.pagination.response_page_size_path == "$.data.size"

    class _StaleMetadataWebSearch(_FakeWebSearch):
        async def fetch_page(self, request, **kwargs):
            if request.url.endswith("/robots.txt"):
                return await super().fetch_page(request, **kwargs)
            page_no = int((request.body or {})["pageNum"])
            return _response(
                request.url,
                body=response_body(page_no),
                content_type="application/json",
            )

    async def fetch_pages() -> list[int]:
        executor = CrawlExecutor(_StaleMetadataWebSearch())
        state = initial_page_state(profile)
        counts = []
        while state is not None:
            page = await executor.fetch(
                profile,
                state,
                allowed_domains=("example.com",),
            )
            counts.append(len(page.items))
            state = page.next_state
        return counts

    assert asyncio.run(fetch_pages()) == [200, 200, 91]


def test_json_inference_supports_snake_case_description_and_max_results() -> None:
    payload = json.dumps(
        {
            "data": [
                {
                    "job_id": f"JOB-{number}",
                    "job_title": f"Engineer {number}",
                    "job_desc": "Build reliable distributed systems. " * 5,
                }
                for number in (1, 2)
            ],
            "meta": {"page": 1, "total": 566, "page_count": 57},
        }
    ).encode()

    profile = _infer_json_endpoint_profile(
        endpoint_id="endpoint_snake_case",
        entry_url="https://jobs.example.com/jobs",
        resource_url="https://jobs.example.com/api/portal/page",
        content=payload,
        allowed_domains=("example.com",),
        fetch_mode="browser",
        browser_response_url="https://jobs.example.com/api/portal/page",
        browser_response_method="POST",
        browser_request_json={"page": 1, "max_results": 10},
    )
    assert profile is not None
    assert profile.json_api is not None
    assert profile.json_api.fields.description_path == "$.job_desc"
    assert profile.pagination.page_body_path == "$.page"
    assert profile.pagination.page_size_body_path == "$.max_results"
    assert profile.pagination.page_size == 200


def test_json_inference_derives_detail_template_from_rendered_job_links() -> None:
    payload = json.dumps(
        {
            "data": {
                "total": 1058,
                "items": [
                    {"id": None, "jdId": 65141, "jobName": "Platform Engineer"},
                    {"id": None, "jdId": 65933, "jobName": "Product Manager"},
                ],
            }
        }
    ).encode()
    listing = (
        '<a href="/social/p/65141">Platform Engineer</a>'
        '<a href="/social/p/65933">Product Manager</a>'
        '<a href="https://outside.example/social/p/65141">Unsafe link</a>'
    ).encode()

    profile = _infer_json_endpoint_profile(
        endpoint_id="endpoint_rendered_details",
        entry_url="https://jobs.example.com/social",
        resource_url="https://jobs.example.com/api/front/list?page=1&size=16",
        content=payload,
        allowed_domains=("example.com",),
        fetch_mode="browser",
        browser_response_url="https://jobs.example.com/api/front/list?page=1&size=16",
        browser_response_method="GET",
        listing_url="https://jobs.example.com/social",
        listing_content=listing,
    )
    assert profile is not None
    assert profile.json_api is not None
    assert profile.json_api.fields.external_id_path == "$.jdId"
    assert profile.detail.url_template == (
        "https://jobs.example.com/social/p/{external_id}"
    )


def test_browser_replay_prefers_largest_matching_job_collection() -> None:
    listing_url = "https://jobs.example.com/openings"
    api_url = "https://jobs.example.com/api/position/search"

    def captured(total: int, label: str) -> ObservedJsonResponse:
        payload = {
            "data": {
                "count": total,
                "positionList": [
                    {
                        "jobId": f"{label}-{number}",
                        "jobName": f"Platform Engineer {number}",
                        "description": "Build reliable distributed systems. " * 5,
                    }
                    for number in (1, 2)
                ],
            }
        }
        return ObservedJsonResponse(
            url=api_url,
            request_method="POST",
            status_code=200,
            content_type="application/json",
            content=json.dumps(payload).encode(),
            content_digest=f"sha256:{label}",
            request_json={"pageNum": 1, "pageSize": 10},
        )

    narrow = captured(113, "filtered")
    broad = captured(936, "all")
    selected = _best_captured_job_response((broad, narrow))
    assert selected is not None
    assert selected[1] is broad

    profile = _infer_json_endpoint_profile(
        endpoint_id="endpoint_matching_collection",
        entry_url=listing_url,
        resource_url=api_url,
        content=narrow.content,
        allowed_domains=("example.com",),
        fetch_mode="browser",
        browser_response_url=api_url,
        browser_response_method="POST",
        browser_request_json=narrow.request_json,
    )
    assert profile is not None

    class _CompetingResponseWebSearch(_FakeWebSearch):
        async def crawl_page(self, request, **_kwargs):
            return replace(
                _response(request.url, body=b"<main>Jobs</main>"),
                observed_json_responses=(broad, narrow),
            )

    page = asyncio.run(
        CrawlExecutor(_CompetingResponseWebSearch()).fetch(
            profile,
            initial_page_state(profile),
            allowed_domains=("example.com",),
        )
    )
    assert page.total_items == 936
    assert [item.external_job_id for item in page.items] == ["all-1", "all-2"]


def test_form_post_pagination_preserves_explicit_safe_page_capacity() -> None:
    body = {
        "data": {
            "pageNum": 1,
            "pageSize": 20,
            "pages": 2,
            "total": "21",
            "list": [
                {
                    "jobId": f"JOB-{index}",
                    "name": f"Engineer {index}",
                    "workContent": "Build reliable platforms and own delivery. " * 4,
                }
                for index in range(20)
            ],
        }
    }
    request = JsonRequestProfile.model_validate(
        {
            "method": "POST",
            "encoding": "form",
            "referer": "https://jobs.example.com/openings",
            "body": {"recruitType": "GRADUATE", "curPage": 1, "pageSize": 20},
        }
    )
    profile = _infer_json_endpoint_profile(
        endpoint_id="endpoint_form",
        entry_url="https://jobs.example.com/api/getPostList",
        content=json.dumps(body).encode(),
        allowed_domains=("example.com",),
        fetch_mode="http",
        browser_request_json=request.body,
        http_request=request,
    )
    assert profile is not None
    assert profile.json_api is not None
    assert profile.json_api.request.method == "POST"
    assert profile.json_api.request.encoding == "form"
    assert profile.json_api.fields.description_path == "$.workContent"
    assert profile.pagination.page_body_path == "$.curPage"
    assert profile.pagination.page_size_body_path == "$.pageSize"
    assert profile.pagination.page_size == 20
    assert profile.pagination.total_items_path == "$.data.total"
    assert profile.pagination.total_pages_path == "$.data.pages"
    assert (
        len(
            _pagination_capacity_variants(
                profile,
                observed_page_size=20,
                adaptive=False,
            )
        )
        == 1
    )

    class _FormWebSearch(_FakeWebSearch):
        def __init__(self) -> None:
            super().__init__()
            self.requests = []

        async def fetch_page(self, request, **kwargs):
            if request.url.endswith("/robots.txt"):
                return await super().fetch_page(request, **kwargs)
            self.requests.append(request)
            page_no = int((request.body or {})["curPage"])
            payload = deepcopy(body)
            payload["data"]["pageNum"] = page_no
            if page_no == 2:
                payload["data"]["list"] = [payload["data"]["list"][-1]]
            return _response(
                request.url,
                body=json.dumps(payload).encode(),
                content_type="application/json",
            )

    search = _FormWebSearch()
    executor = CrawlExecutor(search)
    first = asyncio.run(
        executor.fetch(
            profile, initial_page_state(profile), allowed_domains=("example.com",)
        )
    )
    assert first.total_items == 21
    assert first.next_state is not None
    second = asyncio.run(
        executor.fetch(profile, first.next_state, allowed_domains=("example.com",))
    )
    assert second.next_state is None
    assert [request.body["curPage"] for request in search.requests if request.body] == [
        1,
        2,
    ]
    assert all(
        request.referer == "https://jobs.example.com/openings"
        for request in search.requests
    )


def test_configured_public_post_rejects_credentials() -> None:
    endpoint = EndpointRecord(
        endpoint_id="endpoint_secret",
        source_id="src_secret",
        name="Jobs",
        url="https://jobs.example.com/api/search",
        endpoint_type="api",
        fetch_mode="http",
        scope_json={
            "request": {
                "method": "POST",
                "body": {"pageNum": 1, "accessToken": "must-not-persist"},
            }
        },
        priority=100,
        enabled=True,
        endpoint_status="pending",
    )
    profiler = object.__new__(SourceProfiler)

    with pytest.raises(SourceProfileError, match="凭据或敏感字段"):
        asyncio.run(
            profiler._profile_endpoint(endpoint, allowed_domains=("example.com",))
        )


def test_source_profiler_promotes_credential_free_post_to_fast_http() -> None:
    listing_url = "https://jobs.example.com/positions"
    api_url = "https://jobs.example.com/api/official/job/getJobList"

    def response_body(page_no: int, page_size: int) -> bytes:
        start = (page_no - 1) * page_size
        return json.dumps(
            {
                "data": {
                    "page": {
                        "totalCount": 225,
                        "totalPage": (225 + page_size - 1) // page_size,
                    },
                    "jobList": [
                        {
                            "jobId": f"JOB-{index}",
                            "jobName": f"Engineer {index}",
                            "description": "Build reliable distributed systems. " * 5,
                        }
                        for index in range(start, min(start + page_size, 225))
                    ],
                }
            }
        ).encode()

    class _PublicPostWebSearch(_FakeWebSearch):
        def __init__(self) -> None:
            super().__init__()
            self.post_sizes: list[int] = []

        async def fetch_page(self, request, **kwargs):
            if request.url.endswith("/robots.txt"):
                return await super().fetch_page(request, **kwargs)
            if request.url == listing_url:
                return _response(listing_url, body=b"<main>JavaScript jobs</main>")
            assert request.url == api_url
            assert request.method == "POST"
            assert request.referer == listing_url
            body = request.body or {}
            page = body["page"]
            assert isinstance(page, dict)
            page_no = int(page["pageNo"])
            page_size = int(page["pageSize"])
            self.post_sizes.append(page_size)
            return _response(
                request.url,
                body=response_body(page_no, page_size),
                content_type="application/json",
            )

        async def crawl_page(self, request, **_kwargs):
            self.crawl_calls.append(request.url)
            observed = ObservedJsonResponse(
                url=api_url,
                request_method="POST",
                status_code=200,
                content_type="application/json",
                content=response_body(1, 10),
                content_digest="sha256:public-post",
                request_json={"page": {"pageNo": 1, "pageSize": 10}, "filters": []},
            )
            return replace(
                _response(request.url, body=b"<main>Rendered jobs</main>"),
                observed_json_responses=(observed,),
            )

    class _UnavailableRuntime:
        model_name = "not-needed"

        async def run(self, **_kwargs):
            raise AssertionError("verified public JSON does not require an LLM")

    web_search = _PublicPostWebSearch()
    profiler = object.__new__(SourceProfiler)
    profiler._runtime = _UnavailableRuntime()
    profiler._web_search = web_search
    profiler._executor = CrawlExecutor(web_search)
    profiler._retries = 0
    profiler._generation_timeout_seconds = 1
    profiler._model_settings = {"max_tokens": 100}
    endpoint = EndpointRecord(
        endpoint_id="endpoint_public_post",
        source_id="src_public_post",
        name="Jobs",
        url=listing_url,
        endpoint_type="auto",
        fetch_mode="auto",
        scope_json={},
        priority=100,
        enabled=True,
        endpoint_status="pending",
    )

    profile, _, report = asyncio.run(
        profiler._profile_endpoint(endpoint, allowed_domains=("example.com",))
    )
    assert profile.fetch_mode == "http"
    assert profile.entry_url == api_url
    assert profile.json_api is not None
    assert profile.json_api.request.method == "POST"
    assert profile.pagination.page_body_path == "$.page.pageNo"
    assert profile.pagination.page_size_body_path == "$.page.pageSize"
    assert profile.pagination.page_size == 200
    assert report["api_probe"]["selection_mode"] == "credential_free_http_post"
    assert report["generator"] == "deterministic_public_json"
    assert report["pagination"]["observed_page_size"] == 10
    assert report["pagination"]["attempted_page_sizes"] == [200]

    first = asyncio.run(
        profiler._executor.fetch(
            profile,
            initial_page_state(profile),
            allowed_domains=("example.com",),
        )
    )
    assert len(first.items) == 200
    assert first.next_state is not None
    second = asyncio.run(
        profiler._executor.fetch(
            profile,
            first.next_state,
            allowed_domains=("example.com",),
        )
    )
    assert len(second.items) == 25
    assert second.next_state is None
    assert web_search.crawl_calls == [listing_url]
    assert web_search.post_sizes == [10, 200, 200, 200]


def test_browser_json_selection_prefers_real_jobs_over_position_filters() -> None:
    category_payload = json.dumps(
        {
            "data": {
                "families": [
                    {
                        "id": index,
                        "title": f"Job family {index}",
                        "jobRequirement": None,
                        "coverUrl": f"/assets/{index}.png",
                        "fileUrl": "",
                    }
                    for index in (1, 2, 3)
                ]
            }
        }
    ).encode()
    jobs_payload = json.dumps(
        {
            "data": {
                "positionList": [
                    {
                        "id": index,
                        "postId": f"POST-{index}",
                        "positionTitle": f"AI Engineer {index}",
                        "positionUrl": None,
                        "workCities": ["深圳", "北京"],
                    }
                    for index in (1, 2, 3)
                ]
            }
        },
        ensure_ascii=False,
    ).encode()
    categories = ObservedJsonResponse(
        url="https://careers.example.com/api/position/getPositionFamily",
        request_method="GET",
        status_code=200,
        content_type="application/json",
        content=category_payload,
        content_digest="sha256:categories",
    )
    jobs = ObservedJsonResponse(
        url="https://careers.example.com/api/position/searchPosition",
        request_method="POST",
        status_code=200,
        content_type="application/json",
        content=jobs_payload,
        content_digest="sha256:jobs",
        request_json={"pageIndex": 1, "pageSize": 10},
    )

    selected = _best_captured_job_response((categories, jobs))

    assert selected is not None
    assert selected[1] is jobs
    source_response = replace(
        _response(
            "https://careers.example.com/post.html?query=p_1",
            body=b"<main>Campus positions</main>",
        ),
        observed_json_endpoints=(categories.url,),
        observed_json_responses=(categories, jobs),
    )

    class _CategoryWebSearch(_FakeWebSearch):
        async def fetch_page(self, request, **kwargs):
            if request.url == categories.url:
                return _response(
                    request.url,
                    body=category_payload,
                    content_type="application/json",
                )
            return await super().fetch_page(request, **kwargs)

    web_search = _CategoryWebSearch()
    profiler = object.__new__(SourceProfiler)
    profiler._web_search = web_search
    profiler._executor = CrawlExecutor(web_search)
    endpoint = EndpointRecord(
        endpoint_id="endpoint_campus",
        source_id="src_campus",
        name="Campus",
        url="https://careers.example.com/post.html?query=p_1",
        endpoint_type="auto",
        fetch_mode="auto",
        scope_json={},
        priority=100,
        enabled=True,
        endpoint_status="pending",
    )
    response, report, browser_url, browser_response = asyncio.run(
        profiler._select_profile_response(
            source_response,
            endpoint=endpoint,
            allowed_domains=("example.com",),
        )
    )
    assert response.final_url == jobs.url
    assert report["selection_mode"] == "browser_response"
    assert browser_url == jobs.url
    assert browser_response is jobs
    profile = _infer_json_endpoint_profile(
        endpoint_id="endpoint_campus",
        entry_url="https://careers.example.com/post.html?query=p_1",
        content=jobs_payload,
        allowed_domains=("example.com",),
        fetch_mode="browser",
        resource_url=jobs.url,
        browser_response_url=jobs.url,
        browser_response_method=jobs.request_method,
        browser_request_json=jobs.request_json,
    )
    assert profile is not None
    assert profile.json_api is not None
    assert profile.json_api.fields.external_id_path == "$.postId"
    assert profile.json_api.fields.location_path == "$.workCities"
    assert profile.detail.fetch_mode == "browser"
    assert profile.detail.url_template == (
        "https://careers.example.com/post_detail.html?postid={external_id}"
    )


def test_browser_json_selection_rejects_described_job_function_taxonomy() -> None:
    categories = ObservedJsonResponse(
        url="https://careers.example.com/api/recruit/school/job/function",
        request_method="GET",
        status_code=200,
        content_type="application/json",
        content=json.dumps(
            {
                "data": {
                    "list": [
                        {
                            "id": index,
                            "title": f"Career function {index}",
                            "description": "This family covers several departments.",
                        }
                        for index in range(3)
                    ]
                }
            }
        ).encode(),
        content_digest="sha256:described-functions",
    )
    jobs = ObservedJsonResponse(
        url="https://careers.example.com/api/recruit/school/job-page",
        request_method="GET",
        status_code=200,
        content_type="application/json",
        content=json.dumps(
            {
                "data": {
                    "total": 1025,
                    "items": [
                        {
                            "id": 10000 + index,
                            "jobCode": f"JOB-{index}",
                            "title": f"Software Engineer {index}",
                            "location": "Shanghai",
                        }
                        for index in range(10)
                    ],
                }
            }
        ).encode(),
        content_digest="sha256:real-jobs",
    )

    selected = _best_captured_job_response((categories, jobs))

    assert selected is not None
    assert selected[1] is jobs


def test_source_profiler_preserves_retryable_endpoint_failure_details() -> None:
    endpoint = EndpointRecord(
        endpoint_id="endpoint_retryable",
        source_id="src_retryable",
        name="Jobs",
        url="https://careers.example.com/jobs",
        endpoint_type="auto",
        fetch_mode="auto",
        scope_json={},
        priority=100,
        enabled=True,
        endpoint_status="pending",
    )
    profiler = object.__new__(SourceProfiler)
    profiler._profile_endpoint = AsyncMock(  # type: ignore[method-assign]
        side_effect=SourceProfileError(
            "SOURCE_TEMPORARILY_UNAVAILABLE",
            "招聘入口抓取失败：FETCH_TIMEOUT",
            retryable=True,
        )
    )

    async def exercise() -> None:
        with pytest.raises(SourceProfileError) as caught:
            await profiler.generate(
                SimpleNamespace(
                    endpoints=(endpoint,),
                    allowed_domains=("example.com",),
                )
            )
        assert caught.value.source_status == "degraded"
        assert caught.value.retryable is True
        assert caught.value.endpoint_reports == (
            {
                "endpoint_id": "endpoint_retryable",
                "status": "failed",
                "error_code": "SOURCE_TEMPORARILY_UNAVAILABLE",
                "message": "招聘入口抓取失败：FETCH_TIMEOUT",
                "retryable": True,
            },
        )

    asyncio.run(exercise())


def test_source_profiler_distinguishes_temporary_robots_fetch_failure() -> None:
    class _UnavailableRobotsExecutor:
        async def ensure_robots_allowed(self, _url, **_kwargs) -> None:
            try:
                raise WebFetchError(
                    "robots timed out",
                    code="FETCH_TIMEOUT",
                    retryable=True,
                )
            except WebFetchError as error:
                raise CrawlParseError("robots.txt 暂时无法访问") from error

    profiler = object.__new__(SourceProfiler)
    profiler._executor = _UnavailableRobotsExecutor()
    endpoint = EndpointRecord(
        endpoint_id="endpoint_robots",
        source_id="src_robots",
        name="Jobs",
        url="https://careers.example.com/jobs",
        endpoint_type="auto",
        fetch_mode="auto",
        scope_json={},
        priority=100,
        enabled=True,
        endpoint_status="pending",
    )

    async def exercise() -> None:
        with pytest.raises(SourceProfileError) as caught:
            await profiler._profile_endpoint(
                endpoint,
                allowed_domains=("example.com",),
            )
        assert caught.value.code == "ROBOTS_CHECK_FAILED"
        assert caught.value.retryable is True

    asyncio.run(exercise())


def test_failed_probe_persists_bounded_endpoint_diagnostics() -> None:
    now = datetime(2026, 8, 25, tzinfo=UTC)
    run = SimpleNamespace(
        status="running",
        finished_at=None,
        error_summary=None,
        stats_json={"existing": "progress"},
        failed_items=0,
        locked_by="worker-test",
        locked_until=now,
    )
    source = SimpleNamespace(
        status=DataSourceStatus.PENDING_PROBE.value,
        consecutive_failures=0,
        health_score=1,
        last_probe_at=None,
        crawl_enabled=False,
    )
    repository = SourceDiscoveryRepository(MagicMock())
    repository._lock_active_run_claim = AsyncMock(  # type: ignore[method-assign]
        return_value=run
    )
    repository.get_source = AsyncMock(  # type: ignore[method-assign]
        return_value=source
    )
    error = SourceProfileError(
        "SOURCE_PROFILE_REPLAY_FAILED",
        "所有招聘入口均未通过 Profile 回放",
        retryable=True,
        endpoint_reports=(
            {
                "endpoint_id": "endpoint_diagnostic",
                "status": "failed",
                "error_code": "SOURCE_TEMPORARILY_UNAVAILABLE",
                "message": "temporarily unavailable",
                "retryable": True,
                "ignored_secret": "must-not-persist",
            },
        ),
    )

    succeeded = asyncio.run(
        repository.fail_run(
            SimpleNamespace(
                source_id="src_diagnostic",
                run_type=CrawlRunType.PROBE.value,
            ),
            now=now,
            error_summary=_safe_error_summary(error),
            retryable=True,
            retry_base=timedelta(seconds=30),
            retry_max=timedelta(hours=1),
            error_code=error.code,
            endpoint_reports=_safe_endpoint_reports(error),
        )
    )

    assert succeeded is True
    assert source.status == DataSourceStatus.DEGRADED.value
    assert run.stats_json == {
        "existing": "progress",
        "error_code": "SOURCE_PROFILE_REPLAY_FAILED",
        "retryable": True,
        "endpoints": [
            {
                "endpoint_id": "endpoint_diagnostic",
                "status": "failed",
                "error_code": "SOURCE_TEMPORARILY_UNAVAILABLE",
                "message": "temporarily unavailable",
                "retryable": True,
            }
        ],
    }


@pytest.mark.parametrize(
    "url_template",
    [
        "https://jobs.example.com/job/static",
        "https://jobs.example.com/job/{external_id}/{external_id}",
        "https://jobs.example.com/job/{external_id.__class__}",
    ],
)
def test_detail_url_template_allows_only_one_external_id_placeholder(
    url_template: str,
) -> None:
    with pytest.raises(ValueError, match="external_id"):
        EndpointProfile.model_validate(
            {
                "endpoint_id": "endpoint_1",
                "method": "json_api",
                "entry_url": "https://jobs.example.com/api/jobs",
                "json_api": {
                    "items_path": "$.items",
                    "fields": {"external_id_path": "$.id"},
                },
                "detail": {"url_template": url_template},
            }
        )


def test_discovered_json_api_does_not_inherit_spa_browser_mode() -> None:
    source_response = _response(
        "https://jobs.example.com/search",
        body=b"<main>dynamic jobs</main>",
    )
    api_response = _response(
        "https://jobs.example.com/api/jobs",
        body=b'{"items": []}',
        content_type="application/json",
    )

    assert (
        _effective_profile_fetch_mode(
            endpoint_fetch_mode="browser",
            source_response=source_response,
            selected_response=api_response,
        )
        == "http"
    )
    assert (
        _effective_profile_fetch_mode(
            endpoint_fetch_mode="browser",
            source_response=source_response,
            selected_response=source_response,
        )
        == "browser"
    )


def test_profile_sample_sanitizer_handles_children_of_decomposed_nodes() -> None:
    sample = _sanitize_sample(
        b"<main><section hidden><span>secret</span></section><p>jobs</p></main>",
        "text/html",
    )

    assert "secret" not in sample
    assert "jobs" in sample
    json_sample = _sanitize_sample(
        b'{"signature":"do-not-send","jobs":[{"title":"Engineer"}]}',
        "application/json",
    )
    assert "do-not-send" not in json_sample
    assert "[REDACTED]" in json_sample


def test_source_profiler_enforces_total_llm_deadline() -> None:
    class _NeverReturningRuntime:
        model_name = "test-model"

        async def run(self, **_kwargs):
            await asyncio.Future()

    class _Executor:
        async def ensure_robots_allowed(self, _url, **_kwargs) -> None:
            return None

        async def fetch(self, *_args, **_kwargs):
            raise AssertionError("replay must not run after a generation timeout")

    web_search = _FakeWebSearch()
    profile = LLMProfileSettings(
        base_url="https://llm.example.com/v1",
        api_key="secret-key",
        model="test-model",
        timeout_seconds=0.01,
        max_retries=0,
        temperature=0.0,
    )
    profiler = SourceProfiler(
        _NeverReturningRuntime(),
        web_search,
        _Executor(),
        profile,
    )
    endpoint = EndpointRecord(
        endpoint_id="endpoint_timeout",
        source_id="src_1",
        name="Jobs",
        url="https://jobs.example.com/openings",
        endpoint_type="listing",
        fetch_mode="http",
        scope_json={},
        priority=100,
        enabled=True,
        endpoint_status="pending",
    )

    async def run() -> None:
        with pytest.raises(SourceProfileError) as caught:
            await profiler._profile_endpoint(
                endpoint,
                allowed_domains=("example.com",),
            )
        assert caught.value.code == "SOURCE_PROFILE_GENERATION_TIMEOUT"

    asyncio.run(run())


@pytest.mark.parametrize(
    ("html", "entry_url", "expected_selector_fragment", "expected_identity"),
    [
        (
            """
            <ul data-ui="list">
              <li data-ui="job" data-id="REQ-1">
                <h3 data-ui="job-title">Engineer</h3>
                <div data-ui="job-location">Remote</div>
              </li>
              <li data-ui="job" data-id="REQ-2">
                <h3 data-ui="job-title">Designer</h3>
                <div data-ui="job-location">Paris</div>
              </li>
            </ul>
            """,
            "https://apply.example.com/company/",
            '[data-ui="job"][data-id]',
            "data-id",
        ),
        (
            """
            <a href="/Linear/11111111-1111-1111-1111-111111111111">
              <div class="posting-card">
                <h3 class="posting-title">Engineer</h3>
                <div class="posting-meta">Remote</div>
              </div>
            </a>
            <a href="/Linear/22222222-2222-2222-2222-222222222222">
              <div class="posting-card">
                <h3 class="posting-title">Designer</h3>
                <div class="posting-meta">London</div>
              </div>
            </a>
            """,
            "https://jobs.example.com/Linear",
            "posting-card",
            "href",
        ),
        (
            """
            <a href="https://boards.example.com/company/jobs/101">
              <p class="body body--medium">Engineer</p>
              <p class="body body__secondary">Rome</p>
            </a>
            <a href="https://boards.example.com/company/jobs/102">
              <p class="body body--medium">Designer</p>
              <p class="body body__secondary">Paris</p>
            </a>
            """,
            "https://boards.example.com/company",
            'href*="/jobs/"',
            "href",
        ),
        (
            """
            <a class="role-card" href="/careers/platform-engineer">
              <h3>Platform Engineer</h3>
            </a>
            <a class="role-card" href="/careers/product-designer">
              <h3>Product Designer</h3>
            </a>
            """,
            "https://careers.example.com/openings",
            "role-card",
            "href",
        ),
    ],
)
def test_deterministic_html_profile_fallbacks(
    html: str,
    entry_url: str,
    expected_selector_fragment: str,
    expected_identity: str,
) -> None:
    profile = _infer_html_endpoint_profile(
        endpoint_id="endpoint_html",
        entry_url=entry_url,
        content=html.encode(),
        fetch_mode="auto",
    )

    assert profile is not None
    assert profile.method == "html"
    assert profile.fetch_mode == "browser"
    assert profile.html is not None
    assert expected_selector_fragment in profile.html.item_selector
    assert profile.html.fields.external_id is not None
    assert profile.html.fields.external_id.attribute == expected_identity


def test_html_profile_uses_query_job_identity_and_excludes_navigation() -> None:
    html = b"""
      <a href="/personal/job/?code=115">AI careers</a>
      <a href="/personal/job/?code=117">Computing careers</a>
      <a href="/personal/job/detail.html?id=10101&type=social">
        <h3 class="job-title">Platform Engineer</h3>
        <span class="job-location">Shanghai</span>
        <div class="JobDescription">Build distributed platforms and own delivery.</div>
      </a>
      <a href="/personal/job/detail.html?id=10102&type=social">
        <h3 class="job-title">Product Designer</h3>
        <span class="job-location">Beijing</span>
        <div class="JobDescription">Design useful products for internal teams.</div>
      </a>
      <a href="/personal/job/detail.html?type=social&id=10103">
        <h3 class="job-title">Security Engineer</h3>
        <span class="job-location">Shenzhen</span>
        <div class="JobDescription">Harden public platforms and improve safety.</div>
      </a>
    """
    profile = _infer_html_endpoint_profile(
        endpoint_id="endpoint_query_identity",
        entry_url="https://careers.example.com/personal/society/list.html",
        content=html,
        fetch_mode="http",
    )

    assert profile is not None
    assert profile.html is not None
    assert profile.html.fields.external_id is not None
    assert profile.html.fields.external_id.regex == r"(?:[?&])id=([^&#]+)"
    assert profile.html.fields.title is not None
    assert profile.html.fields.title.selector == '[class*="job-title" i]'

    page = asyncio.run(
        CrawlExecutor(_FakeWebSearch(crawl_body=html)).fetch(
            profile,
            initial_page_state(profile),
            allowed_domains=("example.com",),
        )
    )

    assert [item.external_job_id for item in page.items] == ["10101", "10102", "10103"]
    assert [item.title for item in page.items] == [
        "Platform Engineer",
        "Product Designer",
        "Security Engineer",
    ]


def test_html_anchor_profile_selects_title_without_inline_job_description() -> None:
    html = b"""
      <a href="/jobs/11111111-1111-1111-1111-111111111111">
        <span class="JobTitle">Platform Engineer</span>
        <div class="JobDescription">Build reliable systems across several teams.</div>
      </a>
      <a href="/jobs/22222222-2222-2222-2222-222222222222">
        <span class="JobTitle">Product Designer</span>
        <div class="JobDescription">Design useful products across several teams.</div>
      </a>
    """
    profile = _infer_html_endpoint_profile(
        endpoint_id="endpoint_anchor_titles",
        entry_url="https://careers.example.com/openings",
        content=html,
        fetch_mode="http",
    )

    assert profile is not None
    assert profile.html is not None
    assert profile.html.fields.title is not None
    assert profile.html.fields.title.selector == '[class*="JobTitle"]'
    assert profile.html.fields.description is not None

    page = asyncio.run(
        CrawlExecutor(_FakeWebSearch(crawl_body=html)).fetch(
            profile,
            initial_page_state(profile),
            allowed_domains=("example.com",),
        )
    )

    assert [item.title for item in page.items] == [
        "Platform Engineer",
        "Product Designer",
    ]


def test_html_anchor_profile_extracts_full_description_and_prefixed_publish_date() -> (
    None
):
    html = """
      <a href="/jobs/11111111-1111-1111-1111-111111111111">
        <span class="title-hashed">Platform Engineer</span>
        <span class="published-at-hashed">发布于 2026-08-25</span>
        <div class="short-description-hashed">Short public summary.</div>
        <div class="job-description-hashed">Full public responsibilities and requirements.</div>
      </a>
      <a href="/jobs/22222222-2222-2222-2222-222222222222">
        <span class="title-hashed">Product Designer</span>
        <span class="published-at-hashed">发布于 2026-08-24</span>
        <div class="short-description-hashed">Another short public summary.</div>
        <div class="job-description-hashed">Full public design ownership and requirements.</div>
      </a>
    """.encode()
    profile = _infer_html_endpoint_profile(
        endpoint_id="endpoint_anchor_metadata",
        entry_url="https://careers.example.com/openings",
        content=html,
        fetch_mode="http",
    )

    assert profile is not None
    assert profile.html is not None
    assert profile.html.fields.description is not None
    assert profile.html.fields.description.selector == '[class*="job-description" i]'
    assert profile.html.fields.date_posted is not None

    page = asyncio.run(
        CrawlExecutor(_FakeWebSearch(crawl_body=html)).fetch(
            profile,
            initial_page_state(profile),
            allowed_domains=("example.com",),
        )
    )

    assert page.items[0].description == "Full public responsibilities and requirements."
    assert page.items[0].date_posted == datetime(2026, 8, 25, tzinfo=UTC)


def _semantic_class_job_html() -> bytes:
    return """
      <div class="style__STListItem-editor__sc-abc-0">
        <div class="style__STJobTitle-editor__sc-abc-4">Engineer (J13390)</div>
        <div class="style__STJobTime-editor__sc-abc-16">2026-07-23 发布</div>
        <div class="style__STDetailPanel-editor__sc-abc-17">
          <div class="style__STDetailDesc-editor__sc-abc-19">
            Build reliable systems and collaborate with the platform team.
            This description is deliberately long enough to validate inline import.
          </div>
        </div>
      </div>
      <div class="style__STListItem-editor__sc-abc-0">
        <div class="style__STJobTitle-editor__sc-abc-4">Designer (J13391)</div>
        <div class="style__STJobTime-editor__sc-abc-16">2026-07-24 发布</div>
        <div class="style__STDetailPanel-editor__sc-abc-17">
          <div class="style__STDetailDesc-editor__sc-abc-19">
            Design useful systems and collaborate with the product team.
            This description is deliberately long enough to validate inline import.
          </div>
        </div>
      </div>
    """.encode()


def test_semantic_class_profile_infers_text_identity_and_inline_import() -> None:
    html = _semantic_class_job_html()
    profile = _infer_html_endpoint_profile(
        endpoint_id="endpoint_semantic_class",
        entry_url="https://jobs.example.com/openings",
        content=html,
        fetch_mode="auto",
    )

    assert profile is not None
    assert profile.html is not None
    assert profile.html.item_selector == '[class*="STListItem-editor"]'
    assert profile.html.fields.external_id is not None
    assert profile.html.fields.external_id.selector == '[class*="JobTitle"]'
    assert profile.html.fields.external_id.regex == (r"\(([A-Za-z][A-Za-z0-9_-]{2,})\)")
    assert profile.html.fields.date_posted is not None
    assert profile.html.fields.description is not None
    assert _html_profile_has_import_path(
        profile,
        html,
        allowed_domains=("example.com",),
    )

    web_search = _FakeWebSearch(crawl_body=html)
    page = asyncio.run(
        CrawlExecutor(web_search).fetch(
            profile,
            initial_page_state(profile),
            allowed_domains=("example.com",),
        )
    )
    assert [item.external_job_id for item in page.items] == ["J13390", "J13391"]
    assert all(item.description for item in page.items)


def test_semantic_post_cards_support_chinese_identity_and_http_first() -> None:
    html = """
      <article class="post-item__alpha">
        <h3 class="post-title-content__alpha">算法工程师（J104894）</h3>
        <div class="post-content__alpha">
          负责算法平台研发、系统稳定性和跨团队交付，并持续改进工程质量。
          这段岗位说明有足够长度，可直接作为导入正文，不依赖详情页补抓。
          需要良好的软件工程基础、问题定位能力和协作意识。
          还需要参与方案评审、性能治理、故障复盘和技术文档建设，推动团队形成可复用的工程实践。
        </div>
      </article>
      <article class="post-item__alpha">
        <h3 class="post-title-content__alpha">产品经理（J104895）</h3>
        <div class="post-content__alpha">
          负责产品规划、需求分析和跨团队交付，并持续跟踪业务效果与用户反馈。
          这段岗位说明同样有足够长度，可直接作为导入正文，不依赖详情页补抓。
          需要良好的结构化思考、沟通推进能力和数据意识。
          还需要参与市场调研、方案评审、上线验收和效果复盘，推动团队形成清晰且可执行的产品决策。
        </div>
      </article>
    """.encode()
    web_search = _FakeWebSearch(crawl_body=html)
    profiler = object.__new__(SourceProfiler)
    profiler._web_search = web_search
    endpoint = EndpointRecord(
        endpoint_id="endpoint_http_first",
        source_id="src_1",
        name="Jobs",
        url="https://jobs.example.com/openings",
        endpoint_type="auto",
        fetch_mode="auto",
        scope_json={},
        priority=100,
        enabled=True,
        endpoint_status="pending",
    )

    response, selected_mode, report = asyncio.run(
        profiler._fetch_profile_source(
            endpoint,
            entry_url=endpoint.url,
            allowed_domains=("example.com",),
        )
    )
    profile = _infer_html_endpoint_profile(
        endpoint_id=endpoint.endpoint_id,
        entry_url=response.final_url,
        content=response.content,
        fetch_mode=selected_mode,
        allowed_domains=("example.com",),
    )

    assert selected_mode == "http"
    assert report["selected_mode"] == "http"
    assert web_search.fetch_calls == [endpoint.url]
    assert web_search.crawl_calls == []
    assert profile is not None
    assert profile.fetch_mode == "http"
    assert profile.html is not None
    assert profile.html.item_selector == ".post-item__alpha"
    assert profile.html.fields.external_id is not None
    assert profile.html.fields.external_id.regex == (r"（([A-Za-z][A-Za-z0-9_-]{2,})）")

    page = asyncio.run(
        CrawlExecutor(web_search).fetch(
            profile,
            initial_page_state(profile),
            allowed_domains=("example.com",),
        )
    )
    assert [item.external_job_id for item in page.items] == ["J104894", "J104895"]
    assert all(item.description and len(item.description) >= 100 for item in page.items)


def test_auto_source_upgrades_javascript_shell_to_browser() -> None:
    web_search = _FakeWebSearch(crawl_body=b"<main>JavaScript application shell</main>")
    profiler = object.__new__(SourceProfiler)
    profiler._web_search = web_search
    endpoint = EndpointRecord(
        endpoint_id="endpoint_browser_fallback",
        source_id="src_1",
        name="Jobs",
        url="https://jobs.example.com/openings",
        endpoint_type="auto",
        fetch_mode="auto",
        scope_json={},
        priority=100,
        enabled=True,
        endpoint_status="pending",
    )

    _response_value, selected_mode, report = asyncio.run(
        profiler._fetch_profile_source(
            endpoint,
            entry_url=endpoint.url,
            allowed_domains=("example.com",),
        )
    )

    assert selected_mode == "browser"
    assert report["http_status"] == "passed"
    assert report["selected_mode"] == "browser"
    assert web_search.fetch_calls == [endpoint.url]
    assert web_search.crawl_calls == [endpoint.url]


def test_html_profile_drops_out_of_scope_detail_links() -> None:
    html = b"""
      <article data-position-id="VAC-101">
        <h3>Engineer</h3><a href="https://outside.example/jobs/101">Details</a>
      </article>
      <article data-position-id="VAC-102">
        <h3>Designer</h3><a href="https://outside.example/jobs/102">Details</a>
      </article>
    """

    profile = _infer_html_endpoint_profile(
        endpoint_id="endpoint_scoped_links",
        entry_url="https://careers.example.com/openings",
        content=html,
        fetch_mode="http",
        allowed_domains=("careers.example.com",),
    )

    assert profile is not None
    assert profile.html is not None
    assert profile.html.fields.external_id is not None
    assert profile.html.fields.detail_url is None
    assert not _html_profile_has_import_path(
        profile,
        html,
        allowed_domains=("careers.example.com",),
    )


def test_profile_sample_rejects_invalid_field_selector() -> None:
    profile = EndpointProfile.model_validate(
        {
            "endpoint_id": "endpoint_invalid_selector",
            "method": "html",
            "fetch_mode": "browser",
            "entry_url": "https://jobs.example.com/openings",
            "html": {
                "item_selector": '[class*="STListItem-editor"]',
                "fields": {
                    "external_id": {"selector": "@data-row-key"},
                    "title": {"selector": '[class*="JobTitle"]'},
                },
            },
        }
    )

    assert not _profile_matches_sample(profile, _semantic_class_job_html())


def test_generic_html_profile_infers_safe_pagination() -> None:
    html = b"""
      <a class="role-card" href="/roles/platform-engineer">Platform Engineer</a>
      <a class="role-card" href="/roles/product-designer">Product Designer</a>
      <a rel="next" href="/openings?cursor=opaque-next">Next</a>
    """
    next_link_profile = _infer_html_endpoint_profile(
        endpoint_id="endpoint_next_link",
        entry_url="https://careers.example.com/openings",
        content=html,
        fetch_mode="auto",
    )
    page_number_profile = _infer_html_endpoint_profile(
        endpoint_id="endpoint_page_number",
        entry_url="https://careers.example.com/openings?pageIndex=1&pageSize=20",
        content=html.replace(
            b'<a rel="next" href="/openings?cursor=opaque-next">Next</a>',
            b"",
        ),
        fetch_mode="auto",
    )

    assert next_link_profile is not None
    assert next_link_profile.pagination.type == "next_link"
    assert next_link_profile.pagination.next_selector == 'a[rel~="next"][href]'
    assert page_number_profile is not None
    assert page_number_profile.pagination.type == "page_number"
    assert page_number_profile.pagination.page_param == "pageIndex"
    assert page_number_profile.pagination.page_size_param == "pageSize"


def test_html_profile_replays_hash_router_button_pagination_until_last_page() -> None:
    def body(page_number: int) -> bytes:
        return f"""
          <a href="#/job/{page_number}0001">
            <span class="title">Platform Engineer {page_number}</span>
            <div class="job-description">Own engineering delivery.</div>
          </a>
          <a href="#/job/{page_number}0002">
            <span class="title">Product Designer {page_number}</span>
            <div class="job-description">Own product delivery.</div>
          </a>
          <div class="Pagination-container">
            <button class="Pagination-backward" disabled></button>
            <button class="Pagination-active">1</button>
            <button>2</button>
            <button>3</button>
            <button class="Pagination-forward"></button>
          </div>
        """.encode()

    profile = _infer_html_endpoint_profile(
        endpoint_id="endpoint_button_pagination",
        entry_url="https://careers.example.com/social#/",
        content=body(1),
        fetch_mode="browser",
    )

    assert profile is not None
    assert profile.pagination.type == "page_number"
    assert profile.pagination.page_param == "page"
    assert profile.pagination.page_size_param == "pageSize"
    assert profile.pagination.page_size == 200
    assert profile.pagination.total_pages == 3
    first_state = initial_page_state(profile)
    assert first_state.url == (
        "https://careers.example.com/social#/?page=1&pageSize=200"
    )

    class _HashRouterSearch(_FakeWebSearch):
        async def crawl_page(self, request, **_kwargs):
            self.crawl_calls.append(request.url)
            fragment = urlsplit(request.url).fragment
            page_number = int(dict(parse_qsl(fragment.partition("?")[2]))["page"])
            return _response(request.url, body=body(page_number))

    async def replay() -> tuple[list[str], int]:
        search = _HashRouterSearch()
        executor = CrawlExecutor(search)
        state = first_state
        identifiers = []
        while state is not None:
            page = await executor.fetch(
                profile, state, allowed_domains=("example.com",)
            )
            if state.page_no == 1:
                adapted = _adapt_replayed_pagination(profile, page, adaptive=True)
                assert adapted.pagination.page_size == 2
                assert adapted.pagination.total_pages == 3
            identifiers.extend(item.external_job_id for item in page.items)
            state = page.next_state
        return identifiers, len(search.crawl_calls)

    identifiers, pages = asyncio.run(replay())
    assert identifiers == ["10001", "10002", "20001", "20002", "30001", "30002"]
    assert pages == 3


def test_generic_schema_org_job_posting_profile() -> None:
    html = b"""
      <section itemtype="https://schema.org/JobPosting">
        <meta itemprop="identifier" content="VAC-ALPHA-101">
        <h2 itemprop="title">Platform Engineer</h2>
        <span itemprop="jobLocation">Remote</span>
        <a href="/vacancies/platform-engineer-101">Details</a>
      </section>
      <section itemtype="https://schema.org/JobPosting">
        <meta itemprop="identifier" content="VAC-BETA-202">
        <h2 itemprop="title">Product Designer</h2>
        <span itemprop="jobLocation">Berlin</span>
        <a href="/vacancies/product-designer-202">Details</a>
      </section>
    """

    profile = _infer_html_endpoint_profile(
        endpoint_id="endpoint_schema_org",
        entry_url="https://careers.example.com/open-roles",
        content=html,
        fetch_mode="auto",
    )

    assert profile is not None
    assert profile.html is not None
    assert profile.html.item_selector == '[itemtype*="JobPosting"]'
    assert profile.html.fields.external_id is not None
    assert profile.html.fields.external_id.attribute == "content"
    assert profile.html.fields.detail_url is not None
    assert profile.html.fields.detail_url.attribute == "href"


def test_html_profile_only_suppresses_api_probe_with_real_import_path() -> None:
    identity_only_html = b"""
      <article data-position-id="VAC-101"><h3>Engineer</h3></article>
      <article data-position-id="VAC-102"><h3>Designer</h3></article>
    """
    linked_html = b"""
      <article data-position-id="VAC-101">
        <h3>Engineer</h3><a href="/roles/VAC-101">Details</a>
      </article>
      <article data-position-id="VAC-102">
        <h3>Designer</h3><a href="/roles/VAC-102">Details</a>
      </article>
    """
    identity_only = _infer_html_endpoint_profile(
        endpoint_id="endpoint_identity_only",
        entry_url="https://careers.example.com/roles",
        content=identity_only_html,
        fetch_mode="auto",
    )
    linked = _infer_html_endpoint_profile(
        endpoint_id="endpoint_linked",
        entry_url="https://careers.example.com/roles",
        content=linked_html,
        fetch_mode="auto",
    )

    assert identity_only is not None
    assert linked is not None
    assert not _html_profile_has_import_path(
        identity_only,
        identity_only_html,
        allowed_domains=("example.com",),
    )
    assert _html_profile_has_import_path(
        linked,
        linked_html,
        allowed_domains=("example.com",),
    )


def test_profile_selection_continues_to_json_when_html_has_identity_only() -> None:
    source_url = "https://careers.example.com/roles"
    api_url = "https://careers.example.com/api/vacancies?batch=1"
    source_response = replace(
        _response(
            source_url,
            body=b"""
          <article data-position-id="VAC-101"><h3>Engineer</h3></article>
          <article data-position-id="VAC-102"><h3>Designer</h3></article>
        """,
        ),
        observed_json_endpoints=(api_url,),
    )
    api_response = _response(
        api_url,
        content_type="application/json",
        body=json.dumps(
            {
                "payload": {
                    "vacancies": [
                        {
                            "vacancyRef": "VAC-101",
                            "vacancyTitle": "Engineer",
                            "summaryText": "Build reliable systems. " * 5,
                        },
                        {
                            "vacancyRef": "VAC-102",
                            "vacancyTitle": "Designer",
                            "summaryText": "Design useful systems. " * 5,
                        },
                    ]
                }
            }
        ).encode(),
    )

    class _MappedWebSearch(_FakeWebSearch):
        async def fetch_page(self, request, **kwargs):
            if request.url == api_url:
                self.fetch_calls.append(request.url)
                return api_response
            return await super().fetch_page(request, **kwargs)

    web_search = _MappedWebSearch()
    profiler = object.__new__(SourceProfiler)
    profiler._web_search = web_search
    profiler._executor = CrawlExecutor(web_search)
    endpoint = EndpointRecord(
        endpoint_id="endpoint_generic",
        source_id="src_1",
        name="Roles",
        url=source_url,
        endpoint_type="auto",
        fetch_mode="auto",
        scope_json={},
        priority=100,
        enabled=True,
        endpoint_status="pending",
    )

    selected, report, browser_response_url, browser_response = asyncio.run(
        profiler._select_profile_response(
            source_response,
            endpoint=endpoint,
            allowed_domains=("example.com",),
        )
    )

    assert selected.final_url == api_url
    assert browser_response_url is None
    assert browser_response is None
    assert report["selected"] is True
    assert report["probed_json_endpoints"] == 1
    assert report["job_shape_score"] >= 9


def test_profile_selection_prefers_captured_jobs_over_rendered_html() -> None:
    source_url = "https://careers.example.com/roles"
    api_url = "https://careers.example.com/api/search/jobs?limit=10&offset=0"
    source_response = replace(
        _response(
            source_url,
            body=(
                b'<article data-position-id="VAC-101"><h3>Engineer</h3>'
                b'<a href="/roles/VAC-101">Details</a></article>'
                b'<article data-position-id="VAC-102"><h3>Designer</h3>'
                b'<a href="/roles/VAC-102">Details</a></article>'
            ),
        ),
        observed_json_responses=(
            ObservedJsonResponse(
                url=api_url,
                request_method="POST",
                status_code=200,
                content_type="application/json",
                content=json.dumps(
                    {
                        "openPositions": [
                            {
                                "id": "VAC-101",
                                "name": "Engineer",
                                "positionDemand": "Build reliable systems. " * 6,
                            },
                            {
                                "id": "VAC-102",
                                "name": "Designer",
                                "positionDemand": "Design useful systems. " * 6,
                            },
                        ]
                    }
                ).encode(),
                content_digest="sha256:captured-jobs",
            ),
        ),
    )
    web_search = _FakeWebSearch()
    profiler = object.__new__(SourceProfiler)
    profiler._web_search = web_search
    profiler._executor = CrawlExecutor(web_search)
    endpoint = EndpointRecord(
        endpoint_id="endpoint_structured_preference",
        source_id="src_1",
        name="Roles",
        url=source_url,
        endpoint_type="auto",
        fetch_mode="auto",
        scope_json={},
        priority=100,
        enabled=True,
        endpoint_status="pending",
    )

    selected, report, browser_response_url, browser_response = asyncio.run(
        profiler._select_profile_response(
            source_response,
            endpoint=endpoint,
            allowed_domains=("example.com",),
        )
    )

    assert selected.final_url == api_url
    assert browser_response_url == api_url
    assert browser_response is source_response.observed_json_responses[0]
    assert report["selection_mode"] == "browser_response"
    assert report["selected_method"] == "POST"


def test_browser_json_profile_replays_bilibili_post_body_pagination() -> None:
    listing_url = "https://jobs.bilibili.com/social/positions"
    api_url = "https://jobs.bilibili.com/api/srs/position/positionList"

    def payload(page_no: int) -> bytes:
        return json.dumps(
            {
                "data": {
                    "list": [
                        {
                            "id": page_no * 100 + index,
                            "positionName": f"Engineer {page_no}-{index}",
                            "positionDescription": "Build reliable systems. " * 6,
                            "workLocation": "上海",
                            "pushTime": "2026-08-24",
                        }
                        for index in (1, 2)
                    ]
                }
            }
        ).encode()

    request_json = {
        "deptCodeList": [],
        "pageNum": 1,
        "pageSize": 10,
        "positionName": "",
        "positionTypeList": ["3"],
        "workLocationList": [],
    }
    profile = _infer_json_endpoint_profile(
        endpoint_id="endpoint_bilibili",
        entry_url=listing_url,
        content=payload(1),
        allowed_domains=("jobs.bilibili.com",),
        fetch_mode="browser",
        resource_url=api_url,
        browser_response_url=api_url,
        browser_response_method="POST",
        browser_request_json=request_json,
    )

    assert profile is not None
    assert profile.json_api is not None
    assert profile.json_api.browser_response_method == "POST"
    assert profile.pagination.type == "page_number"
    assert profile.pagination.page_param is None
    assert profile.pagination.page_body_path == "$.pageNum"
    assert profile.pagination.start_page == 1

    class _BilibiliWebSearch(_FakeWebSearch):
        async def crawl_page(self, request, **_kwargs):
            self.crawl_calls.append(request.url)
            rewrite = request.browser_json_page_rewrite
            page_no = rewrite.page_number if rewrite is not None else 1
            observed = ObservedJsonResponse(
                url=api_url,
                request_method="POST",
                status_code=200,
                content_type="application/json",
                content=payload(page_no),
                content_digest=f"sha256:page-{page_no}",
                request_json={**request_json, "pageNum": page_no},
            )
            return replace(
                _response(request.url, body=b"<main>Rendered positions</main>"),
                observed_json_responses=(observed,),
            )

    web_search = _BilibiliWebSearch()
    executor = CrawlExecutor(web_search)
    first = asyncio.run(
        executor.fetch(
            profile,
            initial_page_state(profile),
            allowed_domains=("jobs.bilibili.com",),
        )
    )
    assert [item.external_job_id for item in first.items] == ["101", "102"]
    assert first.next_state is not None
    assert first.next_state.url == listing_url
    assert first.next_state.page_no == 2

    second = asyncio.run(
        executor.fetch(
            profile,
            first.next_state,
            allowed_domains=("jobs.bilibili.com",),
        )
    )
    assert [item.external_job_id for item in second.items] == ["201", "202"]
    assert web_search.crawl_calls == [listing_url, listing_url]


def test_browser_json_profile_replays_signed_hash_spa_without_credentials() -> None:
    source_url = "https://jobs.example.com/#/official/social/?workLocationCode=domestic"

    def payload(page_no: int) -> bytes:
        return json.dumps(
            {
                "result": {
                    "pageNum": page_no,
                    "list": [
                        {
                            "id": page_no * 100 + index,
                            "name": f"Platform Engineer {page_no}-{index}",
                            "description": "Build reliable platform systems. " * 6,
                            "positionDemand": "Own delivery and quality. " * 6,
                            "positionCategoryCode": "engineering",
                            "workLocationCode": "domestic",
                        }
                        for index in (1, 2)
                    ],
                }
            }
        ).encode()

    def api_url(page_no: int) -> str:
        return (
            "https://jobs.example.com/recruit/e/api/v1/open/positions/simple?"
            f"pageNum={page_no}&pageSize=10&positionNatureCode=C001&"
            "recruitProject=social&workLocationCode=domestic"
        )

    class _SignedBrowserWebSearch(_FakeWebSearch):
        async def fetch_page(self, request, **_kwargs):
            self.fetch_calls.append(request.url)
            if request.url.endswith("/robots.txt"):
                return _response(
                    request.url,
                    body=b"User-agent: *\nAllow: /\n",
                    content_type="text/plain",
                )
            return _response(
                request.url,
                body=b"<main>JavaScript application shell</main>",
            )

        async def crawl_page(self, request, **_kwargs):
            self.crawl_calls.append(request.url)
            if "/recruit/e/api/" in request.url:
                return _response(
                    request.url,
                    body=b'{"code":1,"message":"signature required"}',
                    status_code=400,
                    content_type="application/json",
                )
            fragment_query = urlsplit(request.url).fragment.partition("?")[2]
            query = dict(parse_qsl(fragment_query, keep_blank_values=True))
            page_no = int(query.get("pageNum", "1"))
            body = payload(page_no)
            observed = ObservedJsonResponse(
                url=api_url(page_no),
                request_method="GET",
                status_code=200,
                content_type="application/json",
                content=body,
                content_digest=f"sha256:page-{page_no}",
            )
            rendered_url = request.url
            if "pageNum" not in query:
                rendered_url = (
                    "https://jobs.example.com/#/official/social/?"
                    "workLocationCode=domestic&clientState=expanded"
                )
            return replace(
                _response(
                    rendered_url,
                    body=b"<main>Rendered positions</main>",
                ),
                observed_json_endpoints=(api_url(page_no),),
                observed_json_responses=(observed,),
            )

    class _NeverCalledRuntime:
        model_name = "test/model"

        def __init__(self) -> None:
            self.calls = 0

        async def run(self, **_kwargs):
            self.calls += 1
            raise AssertionError("structured JSON must not need an LLM profile")

    web_search = _SignedBrowserWebSearch()
    runtime = _NeverCalledRuntime()
    profiler = object.__new__(SourceProfiler)
    profiler._runtime = runtime
    profiler._web_search = web_search
    profiler._executor = CrawlExecutor(web_search)
    profiler._retries = 0
    profiler._generation_timeout_seconds = 1
    profiler._model_settings = {"max_tokens": 2000}
    endpoint = EndpointRecord(
        endpoint_id="endpoint_signed_spa",
        source_id="src_1",
        name="Social jobs",
        url=source_url,
        endpoint_type="auto",
        fetch_mode="auto",
        scope_json={},
        priority=100,
        enabled=True,
        endpoint_status="pending",
    )

    profile, confidence, report = asyncio.run(
        profiler._profile_endpoint(endpoint, allowed_domains=("example.com",))
    )

    assert runtime.calls == 0
    assert confidence == 0.85
    assert profile.method == "json_api"
    assert profile.fetch_mode == "browser"
    assert profile.entry_url == source_url
    assert profile.json_api is not None
    assert profile.json_api.items_path == "$.result.list"
    assert profile.json_api.fields.external_id_path == "$.id"
    assert profile.json_api.fields.title_path == "$.name"
    assert profile.json_api.fields.description_path == "$.description"
    assert profile.json_api.browser_response_path == (
        "/recruit/e/api/v1/open/positions/simple"
    )
    assert profile.json_api.browser_response_query == {
        "positionNatureCode": "C001",
        "recruitProject": "social",
        "workLocationCode": "domestic",
    }
    assert profile.pagination.type == "page_number"
    assert profile.pagination.page_param == "pageNum"
    assert profile.pagination.page_size == 200
    assert report["generator"] == "deterministic_browser_json"
    assert report["llm_skipped_reason"] == "browser_json_response"
    assert report["api_probe"]["selection_mode"] == "browser_response"
    assert report["source_url"] == source_url
    assert report["sample_items"] == 2
    assert report["detail_validation"]["mode"] == "inline_description"

    first = asyncio.run(
        profiler._executor.fetch(
            profile,
            initial_page_state(profile),
            allowed_domains=("example.com",),
        )
    )
    assert [item.external_job_id for item in first.items] == ["101", "102"]
    assert first.next_state is not None
    assert "pageNum=2" in first.next_state.url
    second = asyncio.run(
        profiler._executor.fetch(
            profile,
            first.next_state,
            allowed_domains=("example.com",),
        )
    )
    assert [item.external_job_id for item in second.items] == ["201", "202"]


def test_source_profiler_replays_deterministic_html_fallback() -> None:
    class _FailingRuntime:
        model_name = "stealth/ox-alpha"

        async def run(self, **_kwargs):
            raise TimeoutError("provider unavailable")

    html = b"""
        <ul data-ui="list">
          <li data-ui="job" data-id="REQ-1">
            <h3 data-ui="job-title">Engineer</h3>
            <div data-ui="job-location">Remote</div>
          </li>
          <li data-ui="job" data-id="REQ-2">
            <h3 data-ui="job-title">Designer</h3>
            <div data-ui="job-location">Paris</div>
          </li>
        </ul>
        <p>
          This bounded fixture supplies enough public job description text to
          validate the candidate import path without depending on a live site.
          It intentionally exceeds the minimum detail sample length.
        </p>
    """
    web_search = _FakeWebSearch(crawl_body=html)
    profiler = object.__new__(SourceProfiler)
    profiler._runtime = _FailingRuntime()
    profiler._web_search = web_search
    profiler._executor = CrawlExecutor(web_search)
    profiler._retries = 0
    profiler._generation_timeout_seconds = 1
    profiler._model_settings = {"max_tokens": 2000}
    endpoint = EndpointRecord(
        endpoint_id="endpoint_html_fallback",
        source_id="src_1",
        name="Jobs",
        url="https://jobs.example.com/openings",
        endpoint_type="auto",
        fetch_mode="auto",
        scope_json={},
        priority=100,
        enabled=True,
        endpoint_status="pending",
    )

    async def run() -> None:
        profile, confidence, report = await profiler._profile_endpoint(
            endpoint,
            allowed_domains=("example.com",),
        )
        assert profile.method == "html"
        assert confidence == 0.75
        assert report["generator"] == "deterministic_html_fallback"
        assert report["sample_items"] == 2
        assert report["importable_items"] == 2
        assert report["detail_validation"]["mode"] == "detail_url"
        assert report["api_probe"]["skipped_reason"] == "complete_html_import_path"
        assert report["llm_usage"]["requests"] is None
        assert profile.detail.url_template == (
            "https://jobs.example.com/openings/j/{external_id}/"
        )

    asyncio.run(run())


def test_source_profiler_falls_back_when_ai_selector_misses_sample() -> None:
    html = _semantic_class_job_html()

    wrong_profile = EndpointProfile.model_validate(
        {
            "endpoint_id": "endpoint_ai_fallback",
            "method": "html",
            "fetch_mode": "browser",
            "entry_url": "https://jobs.example.com/openings",
            "html": {
                "item_selector": ".job-item",
                "fields": {
                    "detail_url": {"selector": "a[href]", "attribute": "href"},
                    "title": {"selector": ".job-title"},
                },
            },
        }
    )

    class _WrongRuntime:
        model_name = "test/model"

        async def run(self, **_kwargs):
            return SimpleNamespace(
                output=SimpleNamespace(
                    profile=wrong_profile,
                    confidence=0.99,
                    rationale="test profile",
                ),
                usage=SimpleNamespace(
                    requests=1,
                    input_tokens=10,
                    output_tokens=10,
                ),
            )

    web_search = _FakeWebSearch(crawl_body=html)
    profiler = object.__new__(SourceProfiler)
    profiler._runtime = _WrongRuntime()
    profiler._web_search = web_search
    profiler._executor = CrawlExecutor(web_search)
    profiler._retries = 0
    profiler._generation_timeout_seconds = 1
    profiler._model_settings = {"max_tokens": 2000}
    endpoint = EndpointRecord(
        endpoint_id="endpoint_ai_fallback",
        source_id="src_1",
        name="Jobs",
        url="https://jobs.example.com/openings",
        endpoint_type="auto",
        fetch_mode="auto",
        scope_json={},
        priority=100,
        enabled=True,
        endpoint_status="pending",
    )

    profile, confidence, report = asyncio.run(
        profiler._profile_endpoint(endpoint, allowed_domains=("example.com",))
    )

    assert profile.html is not None
    assert profile.html.item_selector == '[class*="STListItem-editor"]'
    assert confidence == 0.75
    assert report["generator"] == "deterministic_html_fallback"
    assert report["llm_error"] == "ValueError"
    assert report["sample_items"] == 2


def test_repository_batches_scheduled_crawl_run_inserts() -> None:
    now = datetime(2026, 8, 26, tzinfo=UTC)
    sources = [
        SimpleNamespace(
            workspace_id="ws_1",
            source_id=f"source_{index}",
            active_profile_id=f"profile_{index}",
            crawl_interval_seconds=3600,
            next_discovery_at=now,
        )
        for index in range(2)
    ]
    scheduled_rows = MagicMock()
    scheduled_rows.all.return_value = [
        (sources[0], None),
        (sources[1], now),
    ]
    session = MagicMock()
    session.execute = AsyncMock(side_effect=[scheduled_rows, MagicMock()])

    scheduled = asyncio.run(
        SourceDiscoveryRepository(session).schedule_due_runs(now=now)
    )

    assert scheduled == 2
    assert session.execute.await_count == 2
    assert all(
        source.next_discovery_at == now + timedelta(hours=1) for source in sources
    )
    schedule_query = session.execute.await_args_list[0].args[0]
    schedule_sql = str(schedule_query.compile(dialect=postgresql.dialect()))
    assert "crawl_runs.profile_id" in schedule_sql
    assert "data_sources.active_profile_id" in schedule_sql
    insert = session.execute.await_args_list[1].args[0]
    params = insert.compile(dialect=postgresql.dialect()).params
    assert params["run_type_m0"] == CrawlRunType.FULL.value
    assert params["reason_m0"] == "scheduled_full_reconciliation"
    assert params["run_type_m1"] == CrawlRunType.INCREMENTAL.value
    assert params["reason_m1"] == "scheduled_interval"


def test_repository_schedules_overdue_full_scan_without_delaying_incremental() -> None:
    now = datetime(2026, 8, 26, tzinfo=UTC)
    next_discovery_at = now + timedelta(hours=6)
    source = SimpleNamespace(
        workspace_id="ws_1",
        source_id="source_1",
        active_profile_id="profile_1",
        crawl_interval_seconds=86400,
        next_discovery_at=next_discovery_at,
    )
    scheduled_rows = MagicMock()
    scheduled_rows.all.return_value = [(source, now - timedelta(days=2))]
    session = MagicMock()
    session.execute = AsyncMock(side_effect=[scheduled_rows, MagicMock()])

    scheduled = asyncio.run(
        SourceDiscoveryRepository(session).schedule_due_runs(
            now=now,
            full_scan_interval=timedelta(days=1),
        )
    )

    assert scheduled == 1
    assert source.next_discovery_at == next_discovery_at
    insert = session.execute.await_args_list[1].args[0]
    params = insert.compile(dialect=postgresql.dialect()).params
    assert params["run_type_m0"] == CrawlRunType.FULL.value


def test_repository_packages_source_candidates_with_set_based_statements() -> None:
    now = datetime.now(UTC)
    run = SimpleNamespace(
        run_id="crawl_1",
        workspace_id="ws_1",
        source_id="source_1",
    )
    session = MagicMock()
    session.scalar = AsyncMock(side_effect=[run, "source_1", 51, None, 0])
    aggregate = MagicMock()
    aggregate.one.return_value = (51, 1, "crawl_1")
    session.execute = AsyncMock(
        side_effect=[MagicMock(), MagicMock(), aggregate]
    )
    session.flush = AsyncMock()

    task_ids = asyncio.run(
        SourceDiscoveryRepository(session).package_discovered_candidates(now=now)
    )

    assert len(task_ids) == 1
    task = session.add.call_args.args[0]
    assert isinstance(task, ImportTask)
    assert task.review_status == ImportReviewStatus.PENDING.value
    assert task.discovery_run_count == 1
    assert task.discovery_run_id == "crawl_1"
    assert "51 条岗位发现结果" in task.message
    statements = [call.args[0] for call in session.execute.await_args_list]
    insert_sql = str(statements[0].compile(dialect=postgresql.dialect()))
    candidate_update_sql = str(
        statements[1].compile(dialect=postgresql.dialect())
    )
    assert "INSERT INTO import_task_items" in insert_sql
    assert "SELECT job_candidates.workspace_id" in insert_sql
    assert "job_candidates.workspace_id =" in insert_sql
    assert "crawl_runs.workspace_id =" in insert_sql
    assert "ON CONFLICT ON CONSTRAINT uq_import_task_items_candidate DO NOTHING" in (
        insert_sql
    )
    assert statements[0].get_execution_options()[
        "artifex_skip_workspace_scope"
    ] is True
    assert "UPDATE job_candidates" in candidate_update_sql
    assert "SELECT import_task_items.candidate_id" in candidate_update_sql
    assert session.flush.await_count == 2


def test_repository_appends_new_runs_to_existing_source_review_task() -> None:
    now = datetime.now(UTC)
    run = SimpleNamespace(
        run_id="crawl_2",
        workspace_id="ws_1",
        source_id="source_1",
    )
    task = SimpleNamespace(
        task_id="task_discovery_source_1",
        status=TaskStatus.PENDING.value,
        progress=0,
        finished_at=None,
        locked_by=None,
        locked_until=None,
        discovery_run_id="crawl_1",
        discovery_run_count=1,
        message=None,
        updated_at=now,
    )
    session = MagicMock()
    session.scalar = AsyncMock(side_effect=[run, "source_1", 25, task, 51])
    aggregate = MagicMock()
    aggregate.one.return_value = (76, 2, "crawl_1")
    session.execute = AsyncMock(
        side_effect=[MagicMock(), MagicMock(), aggregate]
    )
    session.flush = AsyncMock()

    task_ids = asyncio.run(
        SourceDiscoveryRepository(session).package_discovered_candidates(now=now)
    )

    assert task_ids == (task.task_id,)
    session.add.assert_not_called()
    assert task.discovery_run_count == 2
    assert task.discovery_run_id is None
    assert "76 条岗位发现结果（2 次运行）" in task.message


def test_repository_review_approves_only_selected_candidates() -> None:
    now = datetime.now(UTC)
    task = SimpleNamespace(
        task_id="task_discovery_1",
        workspace_id="ws_1",
        source_id="source_1",
        origin=ImportTaskOrigin.DISCOVERY.value,
        review_status=ImportReviewStatus.PENDING.value,
        status=TaskStatus.PENDING.value,
        discovery_run_id=None,
        discovery_run_count=2,
        accepted_count=0,
        rejected_count=0,
        reviewed_by_actor_id=None,
        reviewed_at=None,
        updated_at=now,
        progress=0,
        finished_at=None,
        message=None,
    )
    session = MagicMock()
    session.scalar = AsyncMock(side_effect=[task, 2])
    counts = MagicMock()
    counts.one.return_value = (3, 3)
    selected_aggregate = MagicMock()
    selected_aggregate.one.return_value = (2, 1, "crawl_1")
    remaining_aggregate = MagicMock()
    remaining_aggregate.one.return_value = (1, 1, "crawl_2")
    session.execute = AsyncMock(
        side_effect=[
            counts,
            selected_aggregate,
            MagicMock(),
            MagicMock(),
            remaining_aggregate,
        ]
    )
    session.flush = AsyncMock()

    outcome = asyncio.run(
        SourceDiscoveryRepository(session).review_candidate_import_task(
            task_id=task.task_id,
            approve=True,
            selected_item_ids=(1, 3),
            actor_id="actor_admin",
            now=now,
        )
    )

    assert outcome is not None
    assert outcome.selected_count == 2
    assert outcome.rejected_count == 0
    assert outcome.pending_count == 1
    assert outcome.import_task_id is not None
    assert outcome.import_task_id != task.task_id
    assert task.review_status == ImportReviewStatus.PENDING.value
    assert task.status == TaskStatus.PENDING.value
    assert task.reviewed_by_actor_id is None
    assert task.discovery_run_count == 1
    assert task.discovery_run_id == "crawl_2"
    assert "剩余 1 条" in task.message
    selected_task = session.add.call_args.args[0]
    assert selected_task.task_id == outcome.import_task_id
    assert selected_task.review_status == ImportReviewStatus.PREPARING.value
    assert selected_task.accepted_count == 2
    assert selected_task.rejected_count == 0
    assert selected_task.reviewed_by_actor_id == "actor_admin"
    statements = [call.args[0] for call in session.execute.await_args_list]
    sql = [str(statement.compile(dialect=postgresql.dialect())) for statement in statements]
    assert "UPDATE job_candidates" in sql[2]
    assert "UPDATE import_task_items" in sql[3]
    candidate_update = statements[2].compile(dialect=postgresql.dialect())
    moved_item_update = statements[3].compile(dialect=postgresql.dialect())
    assert outcome.import_task_id in candidate_update.params.values()
    assert outcome.import_task_id in moved_item_update.params.values()
    assert "MANUAL_REJECTED" not in moved_item_update.params.values()


def test_repository_review_all_uses_one_set_based_candidate_update() -> None:
    now = datetime.now(UTC)
    task = SimpleNamespace(
        task_id="task_discovery_all",
        origin=ImportTaskOrigin.DISCOVERY.value,
        review_status=ImportReviewStatus.PENDING.value,
        status=TaskStatus.PENDING.value,
        accepted_count=0,
        rejected_count=0,
        reviewed_by_actor_id=None,
        reviewed_at=None,
        updated_at=now,
        progress=0,
        finished_at=None,
        message=None,
    )
    session = MagicMock()
    session.scalar = AsyncMock(return_value=task)
    counts = MagicMock()
    counts.one.return_value = (20_000, 20_000)
    session.execute = AsyncMock(side_effect=[counts, MagicMock()])

    outcome = asyncio.run(
        SourceDiscoveryRepository(session).review_candidate_import_task(
            task_id=task.task_id,
            approve=True,
            select_all=True,
            selected_item_ids=(),
            actor_id="actor_admin",
            now=now,
        )
    )

    assert outcome is not None
    assert outcome.selected_count == 20_000
    assert outcome.rejected_count == 0
    assert outcome.pending_count == 0
    assert outcome.import_task_id == task.task_id
    assert session.scalar.await_count == 1
    assert session.execute.await_count == 2
    update_sql = str(
        session.execute.await_args_list[1].args[0].compile(
            dialect=postgresql.dialect()
        )
    )
    assert "UPDATE job_candidates" in update_sql
    assert "import_task_items.task_id" in update_sql


def test_repository_review_rejects_all_only_when_explicitly_requested() -> None:
    now = datetime.now(UTC)
    task = SimpleNamespace(
        task_id="task_discovery_reject",
        origin=ImportTaskOrigin.DISCOVERY.value,
        review_status=ImportReviewStatus.PENDING.value,
        status=TaskStatus.PENDING.value,
        accepted_count=0,
        rejected_count=0,
        reviewed_by_actor_id=None,
        reviewed_at=None,
        updated_at=now,
        progress=0,
        finished_at=None,
        message=None,
    )
    session = MagicMock()
    session.scalar = AsyncMock(return_value=task)
    counts = MagicMock()
    counts.one.return_value = (3, 3)
    session.execute = AsyncMock(
        side_effect=[counts, MagicMock(), MagicMock()]
    )

    outcome = asyncio.run(
        SourceDiscoveryRepository(session).review_candidate_import_task(
            task_id=task.task_id,
            approve=False,
            selected_item_ids=(),
            actor_id="actor_admin",
            now=now,
        )
    )

    assert outcome is not None
    assert outcome.import_task_id is None
    assert outcome.selected_count == 0
    assert outcome.rejected_count == 3
    assert outcome.pending_count == 0
    assert task.review_status == ImportReviewStatus.REJECTED.value
    assert task.status == TaskStatus.CANCELLED.value
    statements = [call.args[0] for call in session.execute.await_args_list]
    candidate_update = statements[1].compile(dialect=postgresql.dialect())
    item_update = statements[2].compile(dialect=postgresql.dialect())
    assert CandidateStatus.DISMISSED.value in candidate_update.params.values()
    assert "MANUAL_REJECTED" in item_update.params.values()


def test_repository_review_recovers_prematurely_completed_discovery_task() -> None:
    now = datetime.now(UTC)
    task = SimpleNamespace(
        task_id="task_discovery_recoverable",
        origin=ImportTaskOrigin.DISCOVERY.value,
        review_status=ImportReviewStatus.PENDING.value,
        status=TaskStatus.SUCCEEDED.value,
        accepted_count=0,
        rejected_count=0,
        processed_count=0,
        failed_count=0,
        reviewed_by_actor_id=None,
        reviewed_at=None,
        updated_at=now,
        progress=1,
        finished_at=now,
        locked_by="stale-worker",
        locked_until=now,
        message="岗位数据导入完成",
    )
    session = MagicMock()
    session.scalar = AsyncMock(return_value=task)
    counts = MagicMock()
    counts.one.return_value = (1, 1)
    session.execute = AsyncMock(side_effect=[counts, MagicMock()])

    outcome = asyncio.run(
        SourceDiscoveryRepository(session).review_candidate_import_task(
            task_id=task.task_id,
            approve=True,
            select_all=True,
            selected_item_ids=(),
            actor_id="actor_admin",
            now=now,
        )
    )

    assert outcome is not None
    assert outcome.selected_count == 1
    assert task.status == TaskStatus.PENDING.value
    assert task.review_status == ImportReviewStatus.PREPARING.value
    assert task.progress == 0
    assert task.finished_at is None
    assert task.locked_by is None
    assert task.locked_until is None


def test_candidate_claim_requires_a_human_preparing_discovery_task() -> None:
    session = MagicMock()
    query_result = MagicMock()
    query_result.one_or_none.return_value = None
    session.execute = AsyncMock(return_value=query_result)

    claim = asyncio.run(
        SourceDiscoveryRepository(session).claim_next_candidate(
            worker_id="worker_1",
            now=datetime.now(UTC),
            locked_until=datetime.now(UTC),
            max_attempts=3,
        )
    )

    assert claim is None
    statement = session.execute.await_args.args[0]
    sql = str(statement.compile(compile_kwargs={"literal_binds": True}))
    assert "import_tasks.review_status = 'preparing'" in sql
    assert "job_candidates.candidate_status IN ('approved'" in sql
    assert (
        "CASE WHEN (import_tasks.review_status = 'preparing') THEN 0 ELSE 1 END ASC"
        in sql
    )


@pytest.mark.parametrize(
    ("overrides", "expected"),
    [
        ({}, ("endpoint_001",)),
        ({"total_available": None}, ("endpoint_001",)),
        ({"listing_exhausted": False}, ()),
        ({"stopped_by_known_streak": True}, ()),
        ({"repeated_page": True}, ()),
        ({"invalid_items": 1}, ()),
        ({"items": 9}, ()),
        ({"status": "failed"}, ()),
    ],
)
def test_only_exhaustive_successful_listing_scan_can_invalidate_jobs(
    overrides: dict[str, object],
    expected: tuple[str, ...],
) -> None:
    endpoint: dict[str, object] = {
        "endpoint_id": "endpoint_001",
        "status": "succeeded",
        "listing_exhausted": True,
        "stopped_by_known_streak": False,
        "repeated_page": False,
        "invalid_items": 0,
        "items": 10,
        "total_available": 10,
    }
    endpoint.update(overrides)

    assert _fully_scanned_endpoint_ids({"endpoints": [endpoint]}) == expected


def test_listing_status_candidates_are_restricted_to_discovery_imports() -> None:
    rows = MagicMock()
    rows.all.return_value = [
        SimpleNamespace(
            external_id="src_001:external_id:REQ-1",
            raw_posting_id="raw_job_001",
        )
    ]
    session = MagicMock()
    session.execute = AsyncMock(return_value=rows)

    result = asyncio.run(
        SourceDiscoveryRepository(session)._discovery_postings_by_source_key(
            source_id="src_001",
            source_job_keys=("src_001:external_id:REQ-1",),
        )
    )

    assert result == {"src_001:external_id:REQ-1": "raw_job_001"}
    sql = str(
        session.execute.await_args.args[0].compile(
            compile_kwargs={"literal_binds": True}
        )
    )
    assert "import_tasks.origin = 'discovery'" in sql
    assert "import_task_items.status = 'succeeded'" in sql
    assert "import_task_items.candidate_id IS NOT NULL" in sql


def test_listing_absence_query_excludes_manual_and_rediscovered_postings() -> None:
    rows = MagicMock()
    rows.all.return_value = []
    session = MagicMock()
    session.execute = AsyncMock(return_value=rows)
    claim = CrawlRunClaim(
        run_id="crawl_001",
        workspace_id="ws_default",
        source_id="src_001",
        run_type="incremental",
        worker_id="worker_001",
        attempt_count=1,
        reclaimed=False,
    )

    count = asyncio.run(
        SourceDiscoveryRepository(session)._record_missing_discovery_postings(
            claim=claim,
            endpoint_ids=("endpoint_001",),
            now=datetime.now(UTC),
        )
    )

    assert count == 0
    sql = str(
        session.execute.await_args.args[0].compile(
            compile_kwargs={"literal_binds": True}
        )
    )
    assert "import_tasks.origin = 'discovery'" in sql
    assert "NOT (EXISTS (SELECT job_discovery_occurrences.occurrence_id" in sql
    assert "job_discovery_occurrences.crawl_run_id = 'crawl_001'" in sql
    assert "job_candidates.endpoint_id IN ('endpoint_001')" in sql


def test_discovery_run_cancels_crawl_after_lease_ownership_is_lost(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    async def exercise() -> None:
        lease_checked = asyncio.Event()
        crawl_started = asyncio.Event()
        crawl_cancelled = asyncio.Event()

        class FakeSession:
            def __init__(self) -> None:
                self.info: dict[str, object] = {}
                self.commit = AsyncMock()
                self.rollback = AsyncMock()

            async def __aenter__(self) -> "FakeSession":
                return self

            async def __aexit__(self, *_args: object) -> None:
                return None

        class LosingLeaseRepository:
            def __init__(self, _session: FakeSession) -> None:
                return None

            async def renew_run_claim(self, *_args: object, **_kwargs: object) -> bool:
                lease_checked.set()
                return False

        monkeypatch.setattr(
            "artifex.ingestion.source_discovery.worker.SourceDiscoveryRepository",
            LosingLeaseRepository,
        )
        worker = object.__new__(SourceDiscoveryWorker)
        worker._worker_id = "discovery-worker"
        worker._lease_duration = timedelta(seconds=1)
        worker._lease_renew_interval = 0.01
        worker._session_factory = lambda: FakeSession()
        worker._load_run_context = AsyncMock(
            return_value=SimpleNamespace(active_profile_id="profile_001")
        )
        worker._fail_run = AsyncMock()
        worker._release_run = AsyncMock()

        async def block_crawl(*_args: object) -> None:
            crawl_started.set()
            try:
                await asyncio.Event().wait()
            except asyncio.CancelledError:
                crawl_cancelled.set()
                raise

        worker._discover_source = block_crawl  # type: ignore[method-assign]
        claim = CrawlRunClaim(
            run_id="crawl_001",
            workspace_id="ws_default",
            source_id="src_001",
            run_type=CrawlRunType.INCREMENTAL.value,
            worker_id="discovery-worker",
            attempt_count=1,
            reclaimed=False,
        )

        task = asyncio.create_task(worker._process_run_with_lease(claim))
        await asyncio.wait_for(crawl_started.wait(), timeout=1)
        await asyncio.wait_for(lease_checked.wait(), timeout=1)

        await asyncio.wait_for(task, timeout=0.5)

        assert crawl_cancelled.is_set()
        worker._fail_run.assert_not_awaited()
        worker._release_run.assert_not_awaited()

    asyncio.run(exercise())


def test_discovery_candidate_cancels_fetch_after_lease_ownership_is_lost(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    async def exercise() -> None:
        lease_checked = asyncio.Event()
        fetch_started = asyncio.Event()
        fetch_cancelled = asyncio.Event()

        class FakeSession:
            def __init__(self) -> None:
                self.info: dict[str, object] = {}
                self.commit = AsyncMock()
                self.rollback = AsyncMock()

            async def __aenter__(self) -> "FakeSession":
                return self

            async def __aexit__(self, *_args: object) -> None:
                return None

        class LosingLeaseRepository:
            def __init__(self, _session: FakeSession) -> None:
                return None

            async def renew_candidate_claim(
                self,
                *_args: object,
                **_kwargs: object,
            ) -> bool:
                lease_checked.set()
                return False

        monkeypatch.setattr(
            "artifex.ingestion.source_discovery.worker.SourceDiscoveryRepository",
            LosingLeaseRepository,
        )
        worker = object.__new__(SourceDiscoveryWorker)
        worker._worker_id = "discovery-worker"
        worker._lease_duration = timedelta(seconds=1)
        worker._lease_renew_interval = 0.01
        worker._session_factory = lambda: FakeSession()
        worker._fail_candidate = AsyncMock()
        worker._release_candidate = AsyncMock()

        async def block_fetch(_claim: object) -> None:
            fetch_started.set()
            try:
                await asyncio.Event().wait()
            except asyncio.CancelledError:
                fetch_cancelled.set()
                raise

        worker._queue_candidate_import = block_fetch  # type: ignore[method-assign]
        claim = SimpleNamespace(
            candidate_id="candidate_001",
            workspace_id="ws_default",
            previous_status=CandidateStatus.APPROVED.value,
            worker_id="discovery-worker",
            attempt_count=1,
        )

        task = asyncio.create_task(
            worker._process_candidate_with_lease(claim)  # type: ignore[arg-type]
        )
        await asyncio.wait_for(fetch_started.wait(), timeout=1)
        await asyncio.wait_for(lease_checked.wait(), timeout=1)

        await asyncio.wait_for(task, timeout=0.5)

        assert fetch_cancelled.is_set()
        worker._fail_candidate.assert_not_awaited()
        worker._release_candidate.assert_not_awaited()

    asyncio.run(exercise())


@pytest.mark.parametrize("queued", [True, False])
def test_initial_discovery_status_uses_listing_time_and_import_transaction(
    monkeypatch: pytest.MonkeyPatch,
    queued: bool,
) -> None:
    observed_at = datetime(2026, 8, 25, 9, 30, tzinfo=UTC)
    session = MagicMock()
    session.info = {}
    session.commit = AsyncMock()
    session.rollback = AsyncMock()
    context = MagicMock()
    context.__aenter__ = AsyncMock(return_value=session)
    context.__aexit__ = AsyncMock(return_value=False)

    import_service = MagicMock()
    import_service.stage_discovered_candidate_in_transaction = AsyncMock(
        return_value="raw_discovered_001"
    )
    status_repository = MagicMock()
    status_repository.record_discovery_observations = AsyncMock(return_value=1)
    discovery_repository = MagicMock()
    discovery_repository.queue_candidate_import = AsyncMock(return_value=queued)
    monkeypatch.setattr(
        "artifex.ingestion.source_discovery.worker.ImportService",
        MagicMock(return_value=import_service),
    )
    monkeypatch.setattr(
        "artifex.ingestion.source_discovery.worker.JobStatusRepository",
        MagicMock(return_value=status_repository),
    )
    monkeypatch.setattr(
        "artifex.ingestion.source_discovery.worker.SourceDiscoveryRepository",
        MagicMock(return_value=discovery_repository),
    )

    worker = object.__new__(SourceDiscoveryWorker)
    worker._session_factory = MagicMock(return_value=context)
    worker._cleaner = MagicMock()
    worker._import_check_after = timedelta(seconds=30)
    worker._candidate_content = AsyncMock(  # type: ignore[method-assign]
        return_value=(
            "可靠的岗位职责描述。" * 20,
            "https://jobs.example.com/jobs/REQ-1",
            "后端工程师",
        )
    )
    claim = CandidateClaim(
        candidate_id="candidate_001",
        workspace_id="ws_default",
        source_id="src_001",
        endpoint_id="endpoint_001",
        crawl_run_id="crawl_001",
        source_job_key="src_001:external_id:REQ-1",
        identity_kind="external_id",
        external_job_id="REQ-1",
        detail_url="https://jobs.example.com/jobs/REQ-1",
        title="后端工程师",
        location="上海",
        date_posted=None,
        discovery_context_json={
            "listing_url": "https://jobs.example.com/openings?page=1"
        },
        allowed_domains=("example.com",),
        source_name="示例科技",
        profile_json=None,
        previous_status=CandidateStatus.APPROVED.value,
        import_task_id="task_discovery_001",
        worker_id="discovery-worker",
        attempt_count=1,
        listing_observed_at=observed_at,
    )

    asyncio.run(worker._queue_candidate_import(claim))

    assert session.info["artifex_workspace_id"] == "ws_default"
    status_call = status_repository.record_discovery_observations.await_args.kwargs
    assert status_call["workspace_id"] == "ws_default"
    observation = status_call["observations"][0]
    assert observation.raw_posting_id == "raw_discovered_001"
    assert observation.observed_status == "active"
    assert observation.observed_at == observed_at
    assert observation.crawl_run_id == "crawl_001"
    assert observation.listing_url == "https://jobs.example.com/openings?page=1"
    if queued:
        session.commit.assert_awaited_once()
        session.rollback.assert_not_awaited()
    else:
        session.commit.assert_not_awaited()
        session.rollback.assert_awaited_once()


def test_candidate_locators_are_upserted_in_one_batch() -> None:
    session = MagicMock()
    detail_url = "https://jobs.example.com/jobs/REQ-42"
    listing_url = "https://jobs.example.com/openings?page=1"
    detail_fingerprint = _locator_fingerprint(
        {"url": detail_url, "normalized_url": detail_url}
    )
    listing_fingerprint = _locator_fingerprint(
        {
            "endpoint_id": "endpoint_1",
            "listing_url": listing_url,
            "filters": {},
            "page_no": 1,
            "cursor_token": None,
            "item_index": 0,
            "item_key": "source_1:external_id:REQ-42",
            "page_param": None,
            "cursor_param": None,
        }
    )
    detail_locator = JobLocator(
        locator_id="locator_detail",
        binding_id="binding_1",
        locator_type=LocatorType.DETAIL_URL.value,
        locator_fingerprint=detail_fingerprint,
        priority=10,
    )
    listing_locator = JobLocator(
        locator_id="locator_listing",
        binding_id="binding_1",
        locator_type=LocatorType.LISTING_POSITION.value,
        locator_fingerprint=listing_fingerprint,
        priority=60,
    )
    session.scalars = AsyncMock(
        return_value=MagicMock(
            all=MagicMock(return_value=[listing_locator, detail_locator])
        )
    )
    binding = SimpleNamespace(binding_id="binding_1", current_locator_id=None)
    candidate = SimpleNamespace(
        workspace_id="ws_1",
        source_job_key="source_1:external_id:REQ-42",
        identity_kind="external_id",
        external_job_id="REQ-42",
        observed_detail_url=detail_url,
        observed_title="AI Engineer",
        observed_location="Shanghai",
        observed_date_posted=None,
        endpoint_id="endpoint_1",
        discovery_context_json={"listing_url": listing_url},
    )

    locator_ids = asyncio.run(
        SourceDiscoveryRepository(session)._upsert_candidate_locators(
            candidate=candidate,
            binding=binding,
            now=datetime.now(UTC),
        )
    )

    assert locator_ids == ["locator_detail", "locator_listing"]
    assert binding.current_locator_id == "locator_detail"
    session.scalars.assert_awaited_once()
    assert "ON CONFLICT" in str(session.scalars.await_args.args[0])
    session.scalar.assert_not_called()
    session.flush.assert_not_called()


def test_candidate_browser_detail_waits_for_rendered_text() -> None:
    class _RecordingWebSearch(_FakeWebSearch):
        def __init__(self) -> None:
            super().__init__(
                crawl_body=(b"<main>" + b"Rendered job description. " * 20 + b"</main>")
            )
            self.requests = []

        async def crawl_page(self, request, **kwargs):
            self.requests.append(request)
            return await super().crawl_page(request, **kwargs)

    web_search = _RecordingWebSearch()
    worker = object.__new__(SourceDiscoveryWorker)
    worker._web_search = web_search
    claim = CandidateClaim(
        candidate_id="candidate_1",
        workspace_id="ws_1",
        source_id="source_1",
        endpoint_id="endpoint_1",
        crawl_run_id="run_1",
        source_job_key="source_1:external_id:REQ-1",
        identity_kind="external_id",
        external_job_id="REQ-1",
        detail_url="https://jobs.example.com/j/REQ-1/",
        title="Engineer",
        location="Remote",
        date_posted=None,
        discovery_context_json={},
        allowed_domains=("example.com",),
        source_name="Example Jobs",
        profile_json={
            "schema_version": "source-crawl-profile/1.0",
            "endpoints": [
                {
                    "endpoint_id": "endpoint_1",
                    "method": "html",
                    "fetch_mode": "browser",
                    "entry_url": "https://jobs.example.com/openings",
                    "html": {
                        "item_selector": "[data-ui=job]",
                        "fields": {
                            "external_id": {"attribute": "data-id"},
                        },
                    },
                    "detail": {
                        "fetch_mode": "browser",
                    },
                }
            ],
        },
        previous_status="ready",
        import_task_id=None,
        worker_id="worker_1",
        attempt_count=1,
    )

    raw_text, final_url, title = asyncio.run(worker._candidate_content(claim))

    assert len(raw_text) >= 100
    assert final_url == claim.detail_url
    assert title == "Engineer"
    assert len(web_search.requests) == 1
    request = web_search.requests[0]
    assert request.render_javascript is True
    assert request.wait_for_selector is None
    assert request.wait_for_min_text_chars == 300


def test_locator_browser_validation_waits_for_rendered_text() -> None:
    class _RecordingWebSearch(_FakeWebSearch):
        def __init__(self) -> None:
            super().__init__(
                crawl_body=(
                    b"<main>REQ-42 " + b"Rendered job description. " * 20 + b"</main>"
                )
            )
            self.requests = []

        async def crawl_page(self, request, **kwargs):
            self.requests.append(request)
            return await super().crawl_page(request, **kwargs)

    web_search = _RecordingWebSearch()
    service = object.__new__(JobLocatorService)
    service._web_search = web_search
    service._executor = CrawlExecutor(web_search)
    context = BindingLocatorContext(
        workspace_id="ws_1",
        binding_id="binding_1",
        job_id="job_1",
        source_id="source_1",
        source_job_key="source_1:external_id:REQ-42",
        external_job_id="REQ-42",
        job_title="Engineer",
        allowed_domains=("example.com",),
        source_status="active",
        active_profile_id="profile_1",
        locators=(),
    )

    resolved = asyncio.run(
        service._validate_detail_url(
            context,
            "https://jobs.example.com/jobs/REQ-42",
            render_javascript=True,
        )
    )

    assert resolved == "https://jobs.example.com/jobs/REQ-42"
    request = web_search.requests[0]
    assert request.render_javascript is True
    assert request.wait_for_min_text_chars == 300


def test_locator_resolves_exact_id_from_json_listing_without_promoting_detail() -> None:
    web_search = _FakeWebSearch(
        crawl_body=json.dumps(
            {
                "Data": {
                    "Posts": [
                        {
                            "PostId": "2090911850916130816",
                            "RecruitPostName": "Producer",
                        }
                    ]
                }
            }
        ).encode(),
        content_type="application/json",
    )
    service = object.__new__(JobLocatorService)
    service._web_search = web_search
    service._executor = CrawlExecutor(web_search)
    context = BindingLocatorContext(
        workspace_id="ws_1",
        binding_id="binding_1",
        job_id="job_1",
        source_id="source_1",
        source_job_key="source_1:external_id:2090911850916130816",
        external_job_id="2090911850916130816",
        job_title="Producer",
        allowed_domains=("careers.tencent.com",),
        source_status="active",
        active_profile_id="profile_1",
        locators=(),
    )
    locator = LocatorRecord(
        locator_id="locator_1",
        locator_type="listing_position",
        locator_json={
            "listing_url": (
                "https://careers.tencent.com/tencentcareer/api/post/Query?"
                "pageIndex=3&pageSize=10"
            ),
            "page_no": 3,
        },
        priority=60,
        health_score=0.7,
        locator_status="healthy",
        profile_id="profile_1",
        last_success_at=None,
        last_failure_at=None,
        consecutive_failures=0,
    )

    attempt = asyncio.run(
        service._scan_listing_locator(
            context,
            locator,
            render_javascript=False,
        )
    )

    assert attempt.success is True
    assert attempt.path == "json_listing_scan"
    assert attempt.record_resolved_url is False
    assert attempt.resolved_url == locator.locator_json["listing_url"]
    assert _replace_page_number(attempt.resolved_url, 5).endswith(
        "pageSize=10&pageIndex=5"
    )
    assert _replace_page_number(
        "https://jobs.example.com/feed?batch=1&window=20",
        7,
        parameter="batch",
    ).endswith("window=20&batch=7")


def test_external_id_matching_rejects_substrings() -> None:
    assert _contains_identifier("REQ-42", "/jobs/REQ-42?lang=zh")
    assert _contains_identifier("42", "job_id=42")
    assert not _contains_identifier("42", "job_id=1420")


def test_oldest_first_checkpoint_replays_page_overlap() -> None:
    profile = EndpointProfile.model_validate(
        {
            "endpoint_id": "endpoint_1",
            "method": "json_api",
            "ordering": "oldest_first",
            "entry_url": "https://jobs.example.com/api/jobs",
            "json_api": {
                "items_path": "$.items",
                "fields": {"external_id_path": "$.id"},
            },
            "pagination": {
                "type": "page_number",
                "page_param": "page",
                "start_page": 1,
            },
            "incremental": {"overlap_pages": 2},
        }
    )

    resumed = initial_page_state(
        profile,
        {"last_scanned_page": 10},
    )

    assert resumed.page_no == 9
    assert resumed.url == "https://jobs.example.com/api/jobs?page=9"


def test_reprofile_is_queued_and_publishes_transactional_event() -> None:
    repository = MagicMock(spec=SourceDiscoveryRepository)
    outbox = MagicMock(spec=OutboxRepository)
    source = SimpleNamespace(
        source_id="src_1",
        workspace_id="ws_1",
        status=DataSourceStatus.ACTIVE.value,
        active_profile_id="profile_1",
    )
    endpoint = EndpointRecord(
        endpoint_id="endpoint_1",
        source_id="src_1",
        name="Jobs",
        url="https://jobs.example.com/openings",
        endpoint_type="listing",
        fetch_mode="browser",
        scope_json={},
        priority=10,
        enabled=True,
        endpoint_status="active",
    )
    repository.get_source.return_value = source
    repository.list_endpoints.return_value = (endpoint,)
    repository.create_run.return_value = SimpleNamespace(
        run_id="crawl_1",
        status="pending",
    )

    accepted = asyncio.run(
        SourceDiscoveryService(repository, outbox).start_reprofile("src_1")
    )

    assert accepted.run_id == "crawl_1"
    assert accepted.status == "pending"
    assert source.status == DataSourceStatus.PENDING_PROBE.value
    create_call = repository.create_run.await_args.kwargs
    assert create_call["run_type"] == CrawlRunType.REPROFILE
    assert create_call["profile_id"] == "profile_1"
    event_call = outbox.enqueue.call_args.kwargs
    assert event_call["event_type"] == OutboxEventType.SOURCE_REPROFILE_REQUESTED
    assert event_call["payload"]["crawl_run_id"] == "crawl_1"
