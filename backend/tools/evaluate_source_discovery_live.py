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
from artifex.ingestion.source_discovery.profiler import (
    SourceProfiler,
    _infer_html_endpoint_profile,
)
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
    api_url: str | None = None
    request: dict[str, object] | None = None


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
    pagination_type: str | None = None
    configured_page_size: int | None = None
    total_available: int | None = None
    total_pages_available: int | None = None
    pages_fetched: int = 0
    items_fetched: int = 0
    unique_items: int = 0
    page_item_counts: tuple[int, ...] = ()
    page_timings_seconds: tuple[float, ...] = ()
    pagination_complete: bool = False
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
    LiveTarget(
        name="tencent-campus",
        url="https://join.qq.com/post.html?query=p_1",
        allowed_domains=("qq.com",),
        expected_json_path="/api/v1/position/searchPosition",
    ),
    LiveTarget(
        name="iflytek-campus",
        url="https://iflytek.zhiye.com/campus/jobs",
        allowed_domains=("zhiye.com",),
        expected_json_path="/api/Jobad/GetJobAdPageList",
    ),
    LiveTarget(
        name="iflytek-social",
        url="https://iflytek.zhiye.com/social/jobs",
        allowed_domains=("zhiye.com",),
        expected_json_path="/api/Jobad/GetJobAdPageList",
    ),
    LiveTarget(
        name="baidu-campus",
        url="https://talent.baidu.com/jobs/list",
        allowed_domains=("baidu.com",),
        api_url="https://talent.baidu.com/httservice/getPostListNew",
        request={
            "method": "POST",
            "encoding": "form",
            "referer": "https://talent.baidu.com/jobs/list",
            "body": {
                "recruitType": "GRADUATE",
                "workPlace": [],
                "pageSize": 20,
                "keyWord": "",
                "postType": [],
                "curPage": 1,
                "projectType": "",
            },
        },
    ),
    LiveTarget(
        name="bytedance-experienced",
        url="https://jobs.bytedance.com/experienced/position",
        allowed_domains=("bytedance.com",),
        expected_json_path="/api/v1/search/job/posts",
    ),
    LiveTarget(
        name="xiaomi-opportunities",
        url="https://hr.xiaomi.com/website/opportunities.html",
        allowed_domains=("xiaomi.com",),
        expected_json_path="/website/api/agent/searchJobPage",
    ),
    LiveTarget(
        name="meituan-positions",
        url="https://career.meituan.com/web/position",
        allowed_domains=("meituan.com",),
        expected_json_path="/api/official/job/getJobList",
    ),
    LiveTarget(
        name="huawei-social",
        url="https://career.huawei.com/reccampportal/portal5/social-recruitment.html",
        allowed_domains=("huawei.com",),
        expected_json_path="/reccampportal/services/portal/portalpub/getJob/newHr/page/10/1",
    ),
    LiveTarget(
        name="jd-social",
        url="https://zhaopin.jd.com/web/job/job_info_list/3",
        allowed_domains=("jd.com",),
    ),
    LiveTarget(
        name="vivo-social",
        url="https://hr.vivo.com/jobs",
        allowed_domains=("vivo.com",),
    ),
    LiveTarget(
        name="oppo-social",
        url=(
            "https://career.oppo.com/official/oppo/recruitment/post"
            "?recruitType=SOCIAL-RECRUITMENT"
        ),
        allowed_domains=("oppo.com",),
    ),
    LiveTarget(
        name="didi-social",
        url="https://talent.didiglobal.com/social",
        allowed_domains=("didiglobal.com",),
    ),
    LiveTarget(
        name="bilibili-social",
        url="https://jobs.bilibili.com/social/positions",
        allowed_domains=("bilibili.com",),
        expected_json_path="/api/srs/position/positionList",
    ),
    LiveTarget(
        name="kuaishou-social",
        url=(
            "https://zhaopin.kuaishou.cn/recruit/e/"
            "#/official/social/?workLocationCode=domestic"
        ),
        allowed_domains=("kuaishou.cn",),
        expected_json_path="/recruit/e/api/v1/open/positions/simple",
    ),
    LiveTarget(
        name="alibaba-campus",
        url="https://campus-talent.alibaba.com/campus/position",
        allowed_domains=("alibaba.com",),
    ),
    LiveTarget(
        name="xiaohongshu-social",
        url="https://job.xiaohongshu.com/",
        allowed_domains=("xiaohongshu.com",),
    ),
    LiveTarget(
        name="mihoyo-social",
        url="https://jobs.mihoyo.com/",
        allowed_domains=("mihoyo.com",),
    ),
    LiveTarget(
        name="netease-social",
        url="https://hr.163.com/",
        allowed_domains=("163.com",),
    ),
    LiveTarget(
        name="greenhouse-cloudflare",
        url="https://job-boards.greenhouse.io/cloudflare",
        allowed_domains=("greenhouse.io",),
    ),
    LiveTarget(
        name="greenhouse-figma",
        url="https://job-boards.greenhouse.io/figma",
        allowed_domains=("greenhouse.io",),
    ),
    LiveTarget(
        name="ashby-notion",
        url="https://jobs.ashbyhq.com/notion",
        allowed_domains=("ashbyhq.com",),
    ),
    LiveTarget(
        name="sensetime-social",
        url="https://hr-jobs.sensetime.com/exp/position/list",
        allowed_domains=("sensetime.com",),
    ),
    LiveTarget(
        name="pdd-social",
        url="https://careers.pddglobalhr.com/jobs",
        allowed_domains=("pddglobalhr.com",),
    ),
    LiveTarget(
        name="catl-social",
        url="https://talent.catl.com/social-recruitment/catlhr/98098",
        allowed_domains=("catl.com",),
    ),
    LiveTarget(
        name="xpeng-social",
        url="https://xiaopeng.jobs.feishu.cn/index/position/list",
        allowed_domains=("xiaopeng.jobs.feishu.cn",),
    ),
    LiveTarget(
        name="dewu-social",
        url="https://poizon.jobs.feishu.cn/index/position/list",
        allowed_domains=("poizon.jobs.feishu.cn",),
    ),
    LiveTarget(
        name="lixiang-campus",
        url="https://www.lixiang.com/employ/campus/list.html",
        allowed_domains=("lixiang.com",),
    ),
    LiveTarget(
        name="sf-social",
        url="https://crs-pub.sf-express.com/recruitcenter/?role=3",
        allowed_domains=("sf-express.com",),
    ),
    LiveTarget(
        name="wps-social",
        url="https://join.wps.cn/",
        allowed_domains=("wps.cn",),
    ),
    LiveTarget(
        name="trip-social",
        url="https://careers.trip.com/",
        allowed_domains=("trip.com",),
    ),
    LiveTarget(
        name="mobile-social",
        url="https://job.10086.cn/personal/society/society_job_list.html?cId=83",
        allowed_domains=("10086.cn",),
    ),
    LiveTarget(
        name="midea-social",
        url="https://recruit.midea.com/",
        allowed_domains=("midea.com",),
    ),
    LiveTarget(
        name="cmb-campus",
        url="https://career.cmbchina.com/campus/home",
        allowed_domains=("cmbchina.com",),
    ),
    LiveTarget(
        name="yonda-social",
        url="https://yonda1.zhiye.com/social/jobs",
        allowed_domains=("yonda1.zhiye.com",),
    ),
    LiveTarget(
        name="cmsk-social",
        url="https://cmsk1979.zhiye.com/social/jobs",
        allowed_domains=("cmsk1979.zhiye.com",),
    ),
    LiveTarget(
        name="longshine-social",
        url="https://longshine1.zhiye.com/social/jobs",
        allowed_domains=("longshine1.zhiye.com",),
    ),
    LiveTarget(
        name="jingjia-social",
        url="https://jingjiamicro1.zhiye.com/social/jobs",
        allowed_domains=("jingjiamicro1.zhiye.com",),
    ),
    LiveTarget(
        name="bingchuan-social",
        url="https://bingchuan1.zhiye.com/social/jobs",
        allowed_domains=("bingchuan1.zhiye.com",),
    ),
    LiveTarget(
        name="junhai-social",
        url="https://jhzp.zhiye.com/social/jobs",
        allowed_domains=("jhzp.zhiye.com",),
    ),
    LiveTarget(
        name="boe-social",
        url="https://career.boe.com/social/?PageIndex=1",
        allowed_domains=("boe.com",),
    ),
    LiveTarget(
        name="dji-social",
        url="https://apply.careers.dji.com/social-recruitment/dji/170070",
        allowed_domains=("dji.com",),
    ),
    LiveTarget(
        name="ewan-social",
        url="https://ewan.zhiye.com/social/jobs",
        allowed_domains=("ewan.zhiye.com",),
    ),
    LiveTarget(
        name="centurygame-social",
        url="https://centurygame.zhiye.com/social/jobs",
        allowed_domains=("centurygame.zhiye.com",),
    ),
    LiveTarget(
        name="netdragon-social",
        url="https://nd.zhiye.com/social/jobs",
        allowed_domains=("nd.zhiye.com",),
    ),
    LiveTarget(
        name="kingdom-social",
        url="https://szkingdom.zhiye.com/social/jobs",
        allowed_domains=("szkingdom.zhiye.com",),
    ),
    LiveTarget(
        name="game9377-social",
        url="https://9377.zhiye.com/social/jobs",
        allowed_domains=("9377.zhiye.com",),
    ),
    LiveTarget(
        name="wepie-social",
        url="https://wepie.jobs.feishu.cn/index/position/list",
        allowed_domains=("wepie.jobs.feishu.cn",),
    ),
    LiveTarget(
        name="01ai-social",
        url="https://01ai.jobs.feishu.cn/index/position/list",
        allowed_domains=("01ai.jobs.feishu.cn",),
    ),
    LiveTarget(
        name="minimax-social",
        url="https://vrfi1sk8a0.jobs.feishu.cn/index/position/list",
        allowed_domains=("vrfi1sk8a0.jobs.feishu.cn",),
    ),
    LiveTarget(
        name="moonshot-social",
        url="https://moonshot.jobs.feishu.cn/index/position/list",
        allowed_domains=("moonshot.jobs.feishu.cn",),
    ),
    LiveTarget(
        name="kimi-social",
        url="https://careers.kimi.com/social",
        allowed_domains=("kimi.com",),
    ),
    LiveTarget(
        name="stepfun-campus",
        url="https://app.mokahr.com/campus-recruitment/step/141903#/jobs",
        allowed_domains=("app.mokahr.com",),
    ),
    LiveTarget(
        name="rastar-social",
        url="https://app.mokahr.com/social-recruitment/rastar/96228#/jobs",
        allowed_domains=("app.mokahr.com",),
    ),
    LiveTarget(
        name="galasports-social",
        url="https://app.mokahr.com/social-recruitment/galasports/98033#/jobs",
        allowed_domains=("app.mokahr.com",),
    ),
    LiveTarget(
        name="papergames-social",
        url="https://papergames.jobs.feishu.cn/social/position/list",
        allowed_domains=("papergames.jobs.feishu.cn",),
    ),
    LiveTarget(
        name="lilith-social",
        url="https://lilithgames.jobs.feishu.cn/career/position/list",
        allowed_domains=("lilithgames.jobs.feishu.cn",),
    ),
    LiveTarget(
        name="kurogame-social",
        url="https://kurogame.jobs.feishu.cn/index/position/list",
        allowed_domains=("kurogame.jobs.feishu.cn",),
    ),
    LiveTarget(
        name="manjuu-social",
        url="https://ooia5293gn.jobs.feishu.cn/index/position/list",
        allowed_domains=("ooia5293gn.jobs.feishu.cn",),
    ),
    LiveTarget(
        name="boke-social",
        url="https://boke.jobs.feishu.cn/index/position/list",
        allowed_domains=("boke.jobs.feishu.cn",),
    ),
    LiveTarget(
        name="tanwan-social",
        url="https://lx3qcyzne8.jobs.feishu.cn/index/position/list",
        allowed_domains=("lx3qcyzne8.jobs.feishu.cn",),
    ),
    LiveTarget(
        name="learnings-social",
        url="https://learnings.jobs.feishu.cn/index/position/list",
        allowed_domains=("learnings.jobs.feishu.cn",),
    ),
    LiveTarget(
        name="micoworld-social",
        url="https://micoworld.jobs.feishu.cn/index/position/list",
        allowed_domains=("micoworld.jobs.feishu.cn",),
    ),
    LiveTarget(
        name="huayugames-social",
        url="https://huayugames.jobs.feishu.cn/210512/position/list",
        allowed_domains=("huayugames.jobs.feishu.cn",),
    ),
    LiveTarget(
        name="boomingtech-social",
        url="https://boomingtech.jobs.feishu.cn/index/position/list",
        allowed_domains=("boomingtech.jobs.feishu.cn",),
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
                capture_json_responses=True,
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
    inferred = _infer_html_endpoint_profile(
        endpoint_id=f"live_{target.name}",
        entry_url=response.final_url,
        content=response.content,
        fetch_mode="browser",
        allowed_domains=target.allowed_domains,
    )
    inferred_job_nodes = (
        len(soup.select(inferred.html.item_selector))
        if inferred is not None and inferred.html is not None
        else 0
    )
    stable_job_identity_hints = max(
        stable_job_links + stable_job_nodes,
        inferred_job_nodes,
    )
    observed = tuple(
        dict.fromkeys(
            _remove_volatile_query(url)
            for url in (
                *response.observed_json_endpoints,
                *(item.url for item in response.observed_json_responses),
            )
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
    *,
    max_pages: int = 3,
) -> ProfileLiveResult:
    """Exercise generic profile inference, multi-page replay, and import paths."""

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
        url=target.api_url or target.url,
        endpoint_type=(
            "api"
            if target.request is not None
            else "search"
            if target.name == "tencent-search"
            else "auto"
        ),
        fetch_mode="http" if target.request is not None else "auto",
        scope_json={"request": target.request} if target.request is not None else {},
        priority=100,
        enabled=True,
        endpoint_status="pending",
    )
    try:
        profile, confidence, report = await profiler._profile_endpoint(
            endpoint,
            allowed_domains=target.allowed_domains,
        )
        pages = []
        page_timings = []
        state = initial_page_state(profile)
        while state is not None and len(pages) < max_pages:
            page_started = monotonic()
            page = await executor.fetch(
                profile,
                state,
                allowed_domains=target.allowed_domains,
                check_robots=False,
            )
            pages.append(page)
            page_timings.append(round(monotonic() - page_started, 3))
            state = page.next_state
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
    first_page = pages[0]
    all_items = tuple(item for page in pages for item in page.items)
    unique_identities = {
        item.external_job_id or item.detail_url or item.api_resource_url
        for item in all_items
        if item.external_job_id or item.detail_url or item.api_resource_url
    }
    advanced = (
        max_pages <= 1
        or first_page.next_state is None
        or (len(pages) > 1 and len(unique_identities) > len(first_page.items))
    )
    samples = tuple(
        {
            "external_job_id": item.external_job_id,
            "title": item.title,
            "location": item.location,
            "date_posted": (
                item.date_posted.isoformat() if item.date_posted is not None else None
            ),
        }
        for item in first_page.items[:3]
    )
    return ProfileLiveResult(
        name=target.name,
        url=target.url,
        passed=bool(first_page.items) and advanced,
        elapsed_seconds=round(monotonic() - started, 3),
        method=profile.method,
        fetch_mode=profile.fetch_mode,
        generator=str(report.get("generator") or "") or None,
        confidence=round(confidence, 3),
        sample_items=int(report.get("sample_items") or 0),
        importable_items=int(report.get("importable_items") or 0),
        first_page_items=len(first_page.items),
        detail_mode=str(detail_validation.get("mode") or "") or None,
        detail_content_chars=(
            int(detail_validation["content_chars"])
            if detail_validation.get("content_chars") is not None
            else None
        ),
        selected_public_json=bool((report.get("api_probe") or {}).get("selected")),
        samples=samples,
        pagination_type=profile.pagination.type,
        configured_page_size=profile.pagination.page_size,
        total_available=first_page.total_items,
        total_pages_available=first_page.total_pages,
        pages_fetched=len(pages),
        items_fetched=len(all_items),
        unique_items=len(unique_identities),
        page_item_counts=tuple(len(page.items) for page in pages),
        page_timings_seconds=tuple(page_timings),
        pagination_complete=state is None,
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
                results.append(
                    await evaluate_profile_target(service, target, max_pages=args.pages)
                )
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
        "--pages",
        type=int,
        default=3,
        help="Maximum real listing pages fetched per target in profile mode.",
    )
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
    arguments = parser.parse_args()
    if not 1 <= arguments.pages <= 500:
        parser.error("--pages must be between 1 and 500")
    return arguments


def main() -> None:
    results = asyncio.run(run(parse_args()))
    print(
        json.dumps([asdict(result) for result in results], ensure_ascii=False, indent=2)
    )
    if not results or any(not result.passed for result in results):
        raise SystemExit(1)


if __name__ == "__main__":
    main()
