from __future__ import annotations

import asyncio
from dataclasses import replace
from datetime import UTC, datetime
import json
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock
from urllib.parse import parse_qsl, urlsplit

import pytest

from artifex.core.settings import LLMProfileSettings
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
    CrawlExecutor,
    _parse_datetime,
    initial_page_state,
)
from artifex.ingestion.source_discovery.profiles import EndpointProfile
from artifex.ingestion.source_discovery.profiler import (
    SourceProfileError,
    SourceProfiler,
    _effective_profile_fetch_mode,
    _html_profile_has_import_path,
    _infer_html_endpoint_profile,
    _infer_json_endpoint_profile,
    _job_json_score,
    _remove_volatile_query,
    _sanitize_sample,
    _profile_matches_sample,
)
from artifex.ingestion.source_discovery.service import SourceDiscoveryService
from artifex.ingestion.source_discovery.worker import SourceDiscoveryWorker
from artifex.models.data_source import DataSourceStatus
from artifex.models.outbox import OutboxEventType
from artifex.models.import_task import (
    ImportItemStatus,
    ImportReviewStatus,
    ImportTask,
    ImportTaskOrigin,
    TaskStatus,
)
from artifex.models.source_discovery import CandidateStatus, CrawlRunType
from artifex.storage.postgres.outbox import OutboxRepository
from artifex.storage.postgres.source_discovery import (
    BindingLocatorContext,
    CandidateClaim,
    EndpointRecord,
    LocatorRecord,
    SourceDiscoveryRepository,
)
from artifex.websearch import (
    InvalidWebUrlError,
    ObservedJsonResponse,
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
        "pageSize": "10",
        "positionNatureCode": "C001",
        "recruitProject": "social",
        "workLocationCode": "domestic",
    }
    assert profile.pagination.type == "page_number"
    assert profile.pagination.page_param == "pageNum"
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


def test_repository_packages_all_candidates_from_one_run_in_one_task() -> None:
    now = datetime.now(UTC)
    candidates = [
        SimpleNamespace(
            candidate_id=f"candidate_{index:03d}",
            workspace_id="ws_1",
            source_id="source_1",
            crawl_run_id="crawl_1",
            source_job_key=f"source_1:external:{index:03d}",
            import_task_id=None,
            candidate_status=CandidateStatus.DISCOVERED.value,
            attempt_count=2,
            next_retry_at=now,
            locked_by="old-worker",
            locked_until=now,
            updated_at=now,
        )
        for index in range(51)
    ]
    session = MagicMock()
    session.scalar = AsyncMock(
        return_value=SimpleNamespace(
            run_id="crawl_1",
            workspace_id="ws_1",
            source_id="source_1",
        )
    )
    scalar_result = MagicMock()
    scalar_result.all.return_value = candidates
    session.scalars = AsyncMock(return_value=scalar_result)
    session.flush = AsyncMock()

    task_ids = asyncio.run(
        SourceDiscoveryRepository(session).package_discovered_candidates(now=now)
    )

    assert len(task_ids) == 1
    tasks = [call.args[0] for call in session.add.call_args_list]
    assert all(isinstance(task, ImportTask) for task in tasks)
    assert [task.review_status for task in tasks] == [
        ImportReviewStatus.PENDING.value,
    ]
    assert [task.accepted_count for task in tasks] == [0]
    item_batches = [call.args[0] for call in session.add_all.call_args_list]
    assert [len(batch) for batch in item_batches] == [51]
    assert all(
        item.status == ImportItemStatus.PENDING_REVIEW.value
        for batch in item_batches
        for item in batch
    )
    assert all(
        candidate.candidate_status == CandidateStatus.PENDING_REVIEW.value
        and candidate.import_task_id in task_ids
        and candidate.locked_by is None
        and candidate.locked_until is None
        for candidate in candidates
    )
    session.flush.assert_awaited_once_with()


def test_repository_review_approves_only_selected_candidates() -> None:
    now = datetime.now(UTC)
    task = SimpleNamespace(
        task_id="task_discovery_1",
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
    items = [
        SimpleNamespace(
            item_id=index,
            status=ImportItemStatus.PENDING_REVIEW.value,
            error_code=None,
            error_message=None,
            updated_at=now,
        )
        for index in (1, 2, 3)
    ]
    candidates = [
        SimpleNamespace(
            candidate_status=CandidateStatus.PENDING_REVIEW.value,
            attempt_count=1,
            next_retry_at=now,
            last_error="old error",
            updated_at=now,
        )
        for _index in items
    ]
    session = MagicMock()
    session.scalar = AsyncMock(return_value=task)
    row_result = MagicMock()
    row_result.all.return_value = list(zip(items, candidates, strict=True))
    session.execute = AsyncMock(return_value=row_result)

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
    assert outcome.rejected_count == 1
    assert task.review_status == ImportReviewStatus.PREPARING.value
    assert task.status == TaskStatus.PENDING.value
    assert task.reviewed_by_actor_id == "actor_admin"
    assert candidates[0].candidate_status == CandidateStatus.APPROVED.value
    assert candidates[2].candidate_status == CandidateStatus.APPROVED.value
    assert items[0].status == ImportItemStatus.PENDING_REVIEW.value
    assert items[2].status == ImportItemStatus.PENDING_REVIEW.value
    assert candidates[1].candidate_status == CandidateStatus.DISMISSED.value
    assert items[1].status == ImportItemStatus.REJECTED.value
    assert items[1].error_code == "MANUAL_NOT_SELECTED"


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
    item = SimpleNamespace(
        item_id=1,
        status=ImportItemStatus.PENDING_REVIEW.value,
        error_code=None,
        error_message=None,
        updated_at=now,
    )
    candidate = SimpleNamespace(
        candidate_status=CandidateStatus.PENDING_REVIEW.value,
        attempt_count=1,
        next_retry_at=now,
        last_error="old error",
        updated_at=now,
    )
    session = MagicMock()
    session.scalar = AsyncMock(return_value=task)
    row_result = MagicMock()
    row_result.all.return_value = [(item, candidate)]
    session.execute = AsyncMock(return_value=row_result)

    outcome = asyncio.run(
        SourceDiscoveryRepository(session).review_candidate_import_task(
            task_id=task.task_id,
            approve=True,
            selected_item_ids=(1,),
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
    assert candidate.candidate_status == CandidateStatus.APPROVED.value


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
