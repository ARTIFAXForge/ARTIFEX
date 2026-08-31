from __future__ import annotations

import asyncio
from collections.abc import Sequence
from copy import deepcopy
from dataclasses import dataclass
import json
import re
from typing import Any
from urllib.parse import parse_qsl, urlencode, urljoin, urlsplit, urlunsplit

from bs4 import BeautifulSoup, Comment, Tag

from artifex.core.settings import LLMProfileSettings, Settings
from artifex.ingestion.source_discovery.identity import validate_allowed_url
from artifex.ingestion.source_discovery.parser import (
    CrawlParseError,
    CrawlExecutor,
    DiscoveryPage,
    RobotsDisallowedError,
    initial_page_state,
)
from artifex.ingestion.source_discovery.profiles import (
    CrawlProfileSpec,
    EndpointProfile,
    JsonRequestProfile,
    LLMEndpointProfile,
)
from artifex.llm import StructuredLLMRuntime
from artifex.llm.model import (
    build_llm_model_settings,
    llm_request_max_output_tokens,
    resolve_llm_profile,
)
from artifex.llm.prompts.source_crawl_profile import (
    SOURCE_CRAWL_PROFILE_INSTRUCTIONS,
    SOURCE_CRAWL_PROFILE_PROMPT_VERSION,
    render_source_crawl_profile_prompt,
)
from artifex.storage.postgres.source_discovery import (
    DiscoveryRunContext,
    EndpointRecord,
)
from artifex.websearch import (
    ObservedJsonResponse,
    WebCrawlRequest,
    WebFetchError,
    WebFetchRequest,
    WebFetchResponse,
    WebSearchService,
)


_MAX_PROFILE_SAMPLE_CHARS = 30_000
_MAX_PROFILE_JSON_ITEMS = 5
_MAX_PROFILE_JSON_STRING_CHARS = 500
_MAX_PROFILE_OUTPUT_TOKENS = 2_000
_MAX_DISCOVERED_API_CANDIDATES = 6
_VOLATILE_QUERY_KEYS = frozenset(
    {"_", "cachebust", "cachebuster", "cache_buster", "timestamp"}
)
_JOB_IDENTITY_KEYS = frozenset(
    {
        "id",
        "jobadid",
        "jobcode",
        "jdid",
        "jobid",
        "openingid",
        "positionid",
        "postingid",
        "postid",
        "recruitpostid",
        "reqid",
        "requisitionid",
        "requisitionnumber",
    }
)
_JOB_TITLE_KEYS = frozenset(
    {
        "jobname",
        "jobadname",
        "jobtitle",
        "positionname",
        "positiontitle",
        "postingtitle",
        "postname",
        "recruitpostname",
        "requisitiontitle",
        "title",
    }
)
_JOB_URL_KEYS = frozenset({"applyurl", "detailurl", "joburl", "postingurl", "url"})
_JOB_LOCATION_KEYS = frozenset(
    {
        "city",
        "citylist",
        "cityname",
        "citynames",
        "location",
        "locationname",
        "locnames",
        "workcities",
        "workplace",
    }
)
_JOB_DESCRIPTION_KEYS = frozenset(
    {
        "desc",
        "description",
        "duties",
        "duty",
        "jobdescription",
        "jobdesc",
        "jobduty",
        "jobqualification",
        "jobrequirement",
        "positiondescription",
        "require",
        "requirement",
        "requirements",
        "responsibilities",
        "responsibility",
        "servicecondition",
        "workcontent",
    }
)
_EXTERNAL_ID_PREFERENCES = (
    "requisitionid",
    "jobadid",
    "jdid",
    "jobid",
    "positionid",
    "postingid",
    "postid",
    "recruitpostid",
    "requisitionnumber",
    "jobcode",
    "reqid",
    "openingid",
    "id",
)
_TITLE_PREFERENCES = (
    "jobtitle",
    "jobadname",
    "positiontitle",
    "positionname",
    "postingtitle",
    "postname",
    "recruitpostname",
    "requisitiontitle",
    "jobname",
    "title",
)
_DETAIL_URL_PREFERENCES = ("detailurl", "joburl", "postingurl", "applyurl", "url")
_API_URL_PREFERENCES = ("apiresourceurl", "resourceurl", "apiurl")
_LOCATION_PREFERENCES = (
    "location",
    "locationname",
    "city",
    "cityname",
    "citynames",
    "cityzhnames",
    "citylist",
    "jobaddress",
    "jobarea",
    "jobcity",
    "locnames",
    "workcities",
    "workplace",
)
_DATE_PREFERENCES = (
    "dateposted",
    "posteddate",
    "postdate",
    "releasedate",
    "publishdate",
    "publishtime",
    "lastupdatetime",
    "createdat",
    "updatedat",
)
_DESCRIPTION_PREFERENCES = (
    "description",
    "jobdescription",
    "jobdesc",
    "positiondescription",
    "workcontent",
    "responsibility",
    "responsibilities",
    "jobduty",
    "jobqualification",
    "duty",
    "duties",
    "mainbusiness",
    "mostlyduty",
    "jobrequire",
    "jobrequirement",
    "servicecondition",
    "requirement",
    "requirements",
    "require",
    "desc",
)
_PAGE_PARAMETER_PREFERENCES = (
    "page",
    "pageindex",
    "pageno",
    "pagenum",
    "pagenumber",
    "curpage",
    "currentpage",
)
_OFFSET_PARAMETER_PREFERENCES = ("offset", "start", "startrow", "skip")
_PAGE_SIZE_PARAMETER_PREFERENCES = (
    "pagesize",
    "limit",
    "maxresults",
    "perpage",
    "size",
    "rows",
)
_TOTAL_ITEMS_PREFERENCES = (
    "totalcount",
    "totalrows",
    "totalrecords",
    "totalitems",
    "total",
    "count",
)
_TOTAL_PAGES_PREFERENCES = (
    "totalpages",
    "totalpage",
    "pagetotal",
    "pagecount",
    "pages",
)
_HAS_NEXT_PREFERENCES = ("hasnextpage", "hasnext", "hasmore")
_TARGET_PAGE_SIZE = 200
_SECRET_FIELD_RE = re.compile(
    r"cookie|authorization|token|secret|password|api[_-]?key|"
    r"signature|credential|jwt|session",
    re.IGNORECASE,
)
_SAFE_CLASS_TOKEN_RE = re.compile(r"[A-Za-z_][A-Za-z0-9_-]{0,100}")
_SEMANTIC_ITEM_CLASS_SIGNALS = (
    "job",
    "post",
    "position",
    "posting",
    "opening",
    "vacancy",
    "requisition",
    "role",
    "listitem",
)
_SEMANTIC_ITEM_CLASS_EXCLUDES = (
    "content",
    "title",
    "location",
    "label",
    "time",
    "detail",
    "footer",
    "header",
    "section",
    "icon",
)
_SEMANTIC_TITLE_SELECTORS = (
    '[class*="JobTitle"]',
    '[class*="PositionTitle"]',
    '[class*="PostingTitle"]',
    '[class*="post-title" i]',
    '[class*="RoleTitle"]',
    '[class*="role-title" i]',
    '[class*="vacancy-title" i]',
    '[class*="requisition-title" i]',
    '[class*="job-title" i]',
    '[class*="position-title" i]',
    "h1, h2, h3, h4",
)
_SEMANTIC_LOCATION_SELECTORS = (
    '[class*="JobLocation"]',
    '[class*="PositionLocation"]',
    '[class*="WorkLocation"]',
    '[class*="job-location" i]',
    '[class*="location" i]',
)
_SEMANTIC_DATE_SELECTORS = (
    '[class*="JobTime"]',
    '[class*="post-time" i]',
    '[class*="post-date" i]',
    '[class*="Posted"]',
    '[class*="Publish"]',
    '[class*="published" i]',
    '[class*="Date"]',
    "time[datetime]",
)
_SEMANTIC_DESCRIPTION_SELECTORS = (
    '[class*="DetailPanel"]',
    '[class*="JobDescription"]',
    '[class*="job-description" i]',
    '[class*="post-content" i]',
    '[class*="post-description" i]',
    '[class*="Description"]',
    '[class*="short-description" i]',
    '[class*="description" i]',
    '[class*="JobContent"]',
    '[class*="DetailDesc"]',
)
_TEXT_IDENTITY_PATTERNS = (
    r"（([A-Za-z][A-Za-z0-9_-]{2,})）",
    r"【([A-Za-z][A-Za-z0-9_-]{2,})】",
    r"\(([A-Za-z][A-Za-z0-9_-]{2,})\)",
    r"\[([A-Za-z][A-Za-z0-9_-]{2,})\]",
    r"(?<![A-Za-z0-9])([A-Z][A-Za-z0-9_-]{2,})(?![A-Za-z0-9])",
)


class SourceProfileError(RuntimeError):
    def __init__(
        self,
        code: str,
        message: str,
        *,
        source_status: str = "degraded",
        retryable: bool = False,
        endpoint_reports: Sequence[dict[str, Any]] = (),
    ) -> None:
        super().__init__(message)
        self.code = code
        self.source_status = source_status
        self.retryable = retryable
        self.endpoint_reports = tuple(deepcopy(report) for report in endpoint_reports)


@dataclass(frozen=True, slots=True)
class GeneratedSourceProfile:
    profile: CrawlProfileSpec
    confidence: float
    report: dict[str, Any]
    active_endpoint_ids: tuple[str, ...]
    created_by: str


@dataclass(frozen=True, slots=True)
class _JsonJobShape:
    score: int
    items_path: str
    records: tuple[dict[str, Any], ...]
    key_map: dict[str, str]


class SourceProfiler:
    """Generate and replay schema-bound profiles from bounded public samples."""

    def __init__(
        self,
        runtime: StructuredLLMRuntime,
        web_search: WebSearchService,
        executor: CrawlExecutor,
        settings: Settings | LLMProfileSettings,
    ) -> None:
        self._runtime = runtime
        self._web_search = web_search
        self._executor = executor
        profile_settings = resolve_llm_profile(settings, "source_profile")
        self._retries = profile_settings.max_retries
        self._generation_timeout_seconds = profile_settings.timeout_seconds * max(
            profile_settings.max_retries + 1,
            1,
        )
        self._model_settings = build_llm_model_settings(profile_settings)
        self._model_settings["max_tokens"] = llm_request_max_output_tokens(
            profile_settings,
            _MAX_PROFILE_OUTPUT_TOKENS,
        )

    async def generate(self, context: DiscoveryRunContext) -> GeneratedSourceProfile:
        if not context.endpoints:
            raise SourceProfileError(
                "SOURCE_ENDPOINTS_MISSING",
                "DataSource 没有启用的招聘入口",
                source_status="unsupported",
            )
        profiles: list[EndpointProfile] = []
        confidences: list[float] = []
        reports: list[dict[str, Any]] = []
        for endpoint in context.endpoints:
            try:
                profile, confidence, report = await self._profile_endpoint(
                    endpoint,
                    allowed_domains=context.allowed_domains,
                )
            except SourceProfileError as error:
                reports.append(
                    {
                        "endpoint_id": endpoint.endpoint_id,
                        "status": "failed",
                        "error_code": error.code,
                        "message": str(error),
                        "retryable": error.retryable,
                    }
                )
                continue
            profiles.append(profile)
            confidences.append(confidence)
            reports.append(report)
        if not profiles:
            retryable_failure = any(
                report.get("retryable") is True for report in reports
            )
            authorization_failure = any(
                report.get("error_code")
                in {"SOURCE_AUTHORIZATION_REQUIRED", "ROBOTS_DISALLOWED"}
                for report in reports
            )
            raise SourceProfileError(
                "SOURCE_PROFILE_REPLAY_FAILED",
                "所有招聘入口均未通过 Profile 回放",
                source_status=(
                    "degraded"
                    if retryable_failure
                    else "authorization_required"
                    if authorization_failure
                    else "unsupported"
                ),
                retryable=retryable_failure,
                endpoint_reports=reports,
            )
        source_profile = CrawlProfileSpec(endpoints=profiles)
        created_by = (
            "hybrid"
            if any(
                str(report.get("generator") or "").startswith("deterministic_")
                for report in reports
            )
            else "ai"
        )
        return GeneratedSourceProfile(
            profile=source_profile,
            confidence=sum(confidences) / len(confidences),
            report={
                "prompt_version": SOURCE_CRAWL_PROFILE_PROMPT_VERSION,
                "model_name": self._runtime.model_name,
                "endpoints": reports,
            },
            active_endpoint_ids=tuple(profile.endpoint_id for profile in profiles),
            created_by=created_by,
        )

    async def _profile_endpoint(
        self,
        endpoint: EndpointRecord,
        *,
        allowed_domains: tuple[str, ...],
    ) -> tuple[EndpointProfile, float, dict[str, Any]]:
        configured_request = _configured_http_request(endpoint)
        explicit_request = configured_request is not None
        entry_url = validate_allowed_url(
            endpoint.url,
            allowed_domains,
            preserve_fragment=endpoint.fetch_mode != "http",
        )
        try:
            await self._executor.ensure_robots_allowed(
                entry_url,
                allowed_domains=allowed_domains,
            )
        except RobotsDisallowedError as error:
            raise SourceProfileError("ROBOTS_DISALLOWED", str(error)) from error
        except (CrawlParseError, WebFetchError) as error:
            raise SourceProfileError(
                "ROBOTS_CHECK_FAILED",
                "robots.txt 校验暂时失败",
                retryable=_is_retryable_profile_error(error),
            ) from error
        except Exception as error:
            raise SourceProfileError(
                "ROBOTS_CHECK_FAILED",
                f"robots.txt 校验失败：{type(error).__name__}",
            ) from error
        try:
            (
                source_response,
                source_fetch_mode,
                source_fetch_report,
            ) = await self._fetch_profile_source(
                endpoint,
                entry_url=entry_url,
                allowed_domains=allowed_domains,
            )
        except WebFetchError as error:
            raise SourceProfileError(
                (
                    "SOURCE_TEMPORARILY_UNAVAILABLE"
                    if error.retryable
                    else "SOURCE_HTTP_UNSUPPORTED"
                ),
                f"招聘入口抓取失败：{error.code}",
                source_status=("degraded" if error.retryable else "unsupported"),
                retryable=error.retryable,
            ) from error
        (
            response,
            api_probe_report,
            browser_response_url,
            browser_response,
        ) = await self._select_profile_response(
            source_response,
            endpoint=endpoint,
            allowed_domains=allowed_domains,
        )
        if (
            not explicit_request
            and endpoint.fetch_mode != "browser"
            and browser_response is not None
            and browser_response.request_method == "POST"
        ):
            public_post = await self._probe_public_browser_post(
                browser_response,
                listing_url=entry_url,
                endpoint_id=endpoint.endpoint_id,
                allowed_domains=allowed_domains,
            )
            if public_post is not None:
                response, configured_request = public_post
                browser_response_url = None
                browser_response = None
                api_probe_report.update(
                    {
                        "selection_mode": "credential_free_http_post",
                        "selected_url": response.final_url,
                        "selected_method": "POST",
                    }
                )
        profile_fetch_mode = (
            "browser"
            if browser_response_url is not None
            else _effective_profile_fetch_mode(
                endpoint_fetch_mode=endpoint.fetch_mode,
                source_fetch_mode=source_fetch_mode,
                source_response=source_response,
                selected_response=response,
            )
        )
        if response.status_code in {401, 403, 407}:
            raise SourceProfileError(
                "SOURCE_AUTHORIZATION_REQUIRED",
                f"招聘入口返回 HTTP {response.status_code}",
                source_status="authorization_required",
            )
        if response.status_code == 429 or 500 <= response.status_code <= 599:
            raise SourceProfileError(
                "SOURCE_TEMPORARILY_UNAVAILABLE",
                f"招聘入口暂时不可用（HTTP {response.status_code}）",
                retryable=True,
            )
        if not 200 <= response.status_code < 300:
            raise SourceProfileError(
                "SOURCE_HTTP_UNSUPPORTED",
                f"招聘入口返回 HTTP {response.status_code}",
                source_status="unsupported",
            )
        final_url = validate_allowed_url(
            (entry_url if browser_response_url is not None else response.final_url),
            allowed_domains,
            preserve_fragment=profile_fetch_mode == "browser",
        )
        content_type = response.content_type or response.headers.get("content-type")
        sample = _sanitize_sample(response.content, content_type)

        def validate_output(output: LLMEndpointProfile) -> LLMEndpointProfile:
            profile = output.profile
            if profile.endpoint_id != endpoint.endpoint_id:
                raise ValueError("模型不得修改 endpoint_id")
            normalized_profile_url = validate_allowed_url(
                profile.entry_url,
                allowed_domains,
                preserve_fragment=profile.fetch_mode == "browser",
            )
            if normalized_profile_url != final_url:
                raise ValueError("模型不得修改已验证的 entry_url")
            expected_method = {
                "sitemap": "sitemap",
                "api": "json_api",
            }.get(endpoint.endpoint_type)
            if expected_method is not None and profile.method != expected_method:
                raise ValueError("Profile 方法与显式 endpoint_type 不一致")
            if (
                endpoint.fetch_mode in {"http", "browser"}
                and profile.fetch_mode != profile_fetch_mode
            ):
                raise ValueError("Profile 抓取模式与显式 fetch_mode 不一致")
            if profile.detail.url_template is not None:
                template_probe = profile.detail.url_template.replace(
                    "{external_id}", "probe"
                )
                validate_allowed_url(template_probe, allowed_domains)
            return output

        deterministic_profile = _infer_deterministic_profile(
            endpoint_id=endpoint.endpoint_id,
            entry_url=final_url,
            content=response.content,
            allowed_domains=allowed_domains,
            fetch_mode=profile_fetch_mode,
            resource_url=response.final_url,
            browser_response_url=browser_response_url,
            browser_response_method=(
                browser_response.request_method
                if browser_response is not None
                else None
            ),
            browser_request_json=(
                browser_response.request_json
                if browser_response is not None
                else configured_request.body
                if configured_request is not None
                else None
            ),
            http_request=configured_request,
            optimize_request_page_size=not explicit_request,
            listing_url=entry_url if not explicit_request else None,
            listing_content=source_response.content if not explicit_request else None,
        )
        generator = "ai"
        generation_error: Exception | None = None
        llm_skipped_reason: str | None = None
        if browser_response_url is not None or configured_request is not None:
            generation_error = ValueError("已验证的招聘请求使用确定性 Profile")
            llm_skipped_reason = (
                "browser_json_response"
                if browser_response_url is not None
                else "configured_http_request"
                if explicit_request
                else "verified_public_http_post"
            )
        else:
            try:
                async with asyncio.timeout(self._generation_timeout_seconds):
                    generated = await self._runtime.run(
                        output_type=LLMEndpointProfile,
                        instructions=SOURCE_CRAWL_PROFILE_INSTRUCTIONS,
                        prompt=render_source_crawl_profile_prompt(
                            endpoint_id=endpoint.endpoint_id,
                            entry_url=final_url,
                            endpoint_type=endpoint.endpoint_type,
                            fetch_mode=profile_fetch_mode,
                            allowed_domains=allowed_domains,
                            content_type=content_type,
                            sample=sample,
                        ),
                        output_validator=validate_output,
                        retries=self._retries,
                        model_settings=self._model_settings,
                    )
            except TimeoutError as error:
                generation_error = error
            except Exception as error:
                generation_error = error
        if generation_error is None:
            profile = generated.output.profile
            confidence = generated.output.confidence
            rationale = generated.output.rationale
            llm_usage = {
                "requests": generated.usage.requests,
                "input_tokens": generated.usage.input_tokens,
                "output_tokens": generated.usage.output_tokens,
                "complete": True,
            }
            if not _profile_matches_sample(profile, response.content):
                generation_error = ValueError(
                    "AI Profile 选择器无法匹配已抓取的页面样例"
                )
        if generation_error is not None:
            profile = deterministic_profile
            if profile is None:
                if isinstance(generation_error, TimeoutError):
                    raise SourceProfileError(
                        "SOURCE_PROFILE_GENERATION_TIMEOUT",
                        "AI Profile 生成超过总超时限制",
                        retryable=True,
                    ) from generation_error
                raise SourceProfileError(
                    "SOURCE_PROFILE_GENERATION_FAILED",
                    f"AI Profile 生成失败：{type(generation_error).__name__}",
                    retryable=_is_retryable_profile_error(generation_error),
                ) from generation_error
            if llm_skipped_reason is not None:
                generator = (
                    "deterministic_browser_json"
                    if browser_response_url is not None
                    else "deterministic_public_json"
                )
                confidence = 0.85
                rationale = (
                    (
                        "岗位数据来自页面自身发起的有界浏览器 JSON 响应；使用确定性"
                        "字段映射和响应选择规则，避免持久化 Cookie、签名或临时请求头。"
                    )
                    if browser_response_url is not None
                    else (
                        "岗位数据来自显式声明且真实回放成功的公开 HTTP 请求；使用确定性"
                        "字段映射，不接受 Cookie、签名、凭据或任意请求头。"
                    )
                )
                llm_usage = {
                    "requests": 0,
                    "input_tokens": 0,
                    "output_tokens": 0,
                    "complete": True,
                }
            else:
                fallback_kind = "json" if profile.method == "json_api" else "html"
                generator = f"deterministic_{fallback_kind}_fallback"
                confidence = 0.8 if profile.method == "json_api" else 0.75
                rationale = (
                    "AI Profile 未通过页面样例校验；根据已验证页面中的稳定岗位身份提示"
                    "生成声明式回退 Profile，并继续执行真实回放。"
                )
                failed_usage = getattr(generation_error, "usage", None)
                llm_usage = {
                    "requests": getattr(failed_usage, "requests", None),
                    "input_tokens": getattr(failed_usage, "input_tokens", 0),
                    "output_tokens": getattr(failed_usage, "output_tokens", 0),
                    "complete": False,
                }

        async def replay_and_validate(
            candidate: EndpointProfile,
        ) -> tuple[Any, list[Any], list[Any], dict[str, Any]]:
            try:
                candidate_replay = await self._executor.fetch(
                    candidate,
                    initial_page_state(candidate),
                    allowed_domains=allowed_domains,
                    check_robots=False,
                )
            except Exception as error:
                raise SourceProfileError(
                    "SOURCE_PROFILE_REPLAY_FAILED",
                    f"Profile 回放失败：{type(error).__name__}",
                    retryable=_is_retryable_profile_error(error),
                ) from error
            candidate_usable = [
                item
                for item in candidate_replay.items
                if item.external_job_id or item.detail_url or item.api_resource_url
            ]
            if not candidate_usable:
                raise SourceProfileError(
                    "SOURCE_PROFILE_REPLAY_EMPTY",
                    "Profile 回放没有提取出带稳定身份提示的岗位",
                )
            candidate_importable = [
                item
                for item in candidate_usable
                if (
                    item.description is not None
                    and len(item.description.strip()) >= 100
                )
                or item.detail_url
                or item.api_resource_url
            ]
            minimum_importable = max(1, (len(candidate_usable) * 4 + 4) // 5)
            if len(candidate_importable) < minimum_importable:
                raise SourceProfileError(
                    "SOURCE_PROFILE_IMPORT_PATH_MISSING",
                    "Profile 回放岗位缺少可导入正文或详情定位",
                )
            candidate_detail_validation = await self._validate_import_path(
                candidate,
                candidate_importable,
                allowed_domains=allowed_domains,
            )
            return (
                candidate_replay,
                candidate_usable,
                candidate_importable,
                candidate_detail_validation,
            )

        replay_fallback_error: Exception | None = None
        base_candidates = [(profile, False)]
        if deterministic_profile is not None and deterministic_profile.model_dump(
            mode="json"
        ) != profile.model_dump(mode="json"):
            base_candidates.append((deterministic_profile, True))
        observed_page_size = _body_page_size(
            browser_response.request_json
            if browser_response is not None
            else configured_request.body
            if configured_request is not None
            else None
        ) or _observed_query_page_size(response.final_url)
        candidates = [
            (variant, used_replay_fallback)
            for candidate, used_replay_fallback in base_candidates
            for variant in _pagination_capacity_variants(
                candidate,
                observed_page_size=observed_page_size,
                adaptive=not explicit_request,
            )
        ]
        attempted_page_sizes: list[int] = []
        last_replay_error: SourceProfileError | None = None
        for candidate, used_replay_fallback in candidates:
            if candidate.pagination.page_size is not None:
                attempted_page_sizes.append(candidate.pagination.page_size)
            try:
                (
                    replay,
                    usable,
                    importable,
                    detail_validation,
                ) = await replay_and_validate(candidate)
            except SourceProfileError as error:
                last_replay_error = error
                if not used_replay_fallback:
                    replay_fallback_error = error
                continue
            profile = _adapt_replayed_pagination(
                candidate,
                replay,
                adaptive=not explicit_request,
            )
            if used_replay_fallback:
                fallback_kind = "json" if profile.method == "json_api" else "html"
                generator = f"deterministic_{fallback_kind}_replay_fallback"
                confidence = 0.8 if profile.method == "json_api" else 0.75
                rationale = (
                    "AI Profile 回放未通过；根据已验证页面中的稳定岗位身份提示"
                    "切换到声明式回退 Profile，并完成真实回放。"
                )
            break
        else:
            if last_replay_error is not None:
                raise last_replay_error
            raise SourceProfileError(
                "SOURCE_PROFILE_REPLAY_FAILED",
                "Profile 回放没有可用候选",
            )
        return (
            profile,
            confidence,
            {
                "endpoint_id": endpoint.endpoint_id,
                "status": "passed",
                "method": profile.method,
                "fetch_mode": profile.fetch_mode,
                "sample_items": len(usable),
                "importable_items": len(importable),
                "pagination": {
                    "type": profile.pagination.type,
                    "page_size": profile.pagination.page_size,
                    "observed_page_size": observed_page_size,
                    "response_page_size": replay.response_page_size,
                    "attempted_page_sizes": attempted_page_sizes,
                    "total_available": replay.total_items,
                    "total_pages": replay.total_pages,
                },
                "detail_validation": detail_validation,
                "final_url": final_url,
                "source_url": entry_url,
                "content_digest": response.content_digest,
                "api_probe": api_probe_report,
                "source_fetch": source_fetch_report,
                "generator": generator,
                "llm_error": (
                    type(generation_error).__name__
                    if generation_error is not None and llm_skipped_reason is None
                    else None
                ),
                "llm_skipped_reason": llm_skipped_reason,
                "profile_replay_fallback": (
                    type(replay_fallback_error).__name__
                    if replay_fallback_error is not None
                    else None
                ),
                "llm_usage": llm_usage,
                "rationale": rationale,
            },
        )

    async def _fetch_profile_source(
        self,
        endpoint: EndpointRecord,
        *,
        entry_url: str,
        allowed_domains: tuple[str, ...],
    ) -> tuple[WebFetchResponse, str, dict[str, Any]]:
        """Use cheap public HTTP first and upgrade auto endpoints to a browser."""

        configured_request = _configured_http_request(endpoint)
        if configured_request is not None and configured_request.referer is not None:
            validate_allowed_url(configured_request.referer, allowed_domains)
        if endpoint.fetch_mode != "browser":
            try:
                response = await self._web_search.fetch_page(
                    WebFetchRequest(
                        url=entry_url,
                        method=(
                            configured_request.method
                            if configured_request is not None
                            else "GET"
                        ),
                        body=(
                            configured_request.body
                            if configured_request is not None
                            and configured_request.method == "POST"
                            else None
                        ),
                        body_encoding=(
                            configured_request.encoding
                            if configured_request is not None
                            else "json"
                        ),
                        referer=(
                            configured_request.referer
                            if configured_request is not None
                            else None
                        ),
                        allowed_ports=frozenset({80, 443}),
                        max_redirects=3,
                        max_response_bytes=2 * 1024 * 1024,
                        total_timeout_seconds=12,
                        accepted_content_kinds=frozenset(
                            {
                                "json"
                                if endpoint.endpoint_type == "api"
                                else "xml"
                                if endpoint.endpoint_type == "sitemap"
                                else "html"
                            }
                        ),
                    ),
                    allowed_domains=allowed_domains,
                )
            except WebFetchError as error:
                if endpoint.fetch_mode == "http":
                    raise
                http_report: dict[str, Any] = {
                    "http_status": "failed",
                    "http_error": error.code,
                }
            else:
                http_report = {
                    "http_status": "passed",
                    "http_status_code": response.status_code,
                }
                if endpoint.fetch_mode == "http" or _http_sample_is_replayable(
                    endpoint,
                    response,
                    allowed_domains=allowed_domains,
                ):
                    return (
                        response,
                        "http",
                        {**http_report, "selected_mode": "http"},
                    )
                if not 200 <= response.status_code < 300:
                    return (
                        response,
                        "http",
                        {**http_report, "selected_mode": "http"},
                    )
        else:
            http_report = {"http_status": "skipped_explicit_browser"}

        response = await self._web_search.crawl_page(
            WebCrawlRequest(
                url=entry_url,
                allowed_ports=frozenset({80, 443}),
                max_response_bytes=2 * 1024 * 1024,
                total_timeout_seconds=20,
                render_javascript=True,
                wait_for_min_text_chars=500,
                discover_json_endpoints=endpoint.endpoint_type
                in {"auto", "listing", "search"},
                capture_json_responses=endpoint.endpoint_type
                in {"auto", "listing", "search"},
            ),
            allowed_domains=allowed_domains,
        )
        return (
            response,
            "browser",
            {**http_report, "selected_mode": "browser"},
        )

    async def _probe_public_browser_post(
        self,
        observed: ObservedJsonResponse,
        *,
        listing_url: str,
        endpoint_id: str,
        allowed_domains: tuple[str, ...],
    ) -> tuple[WebFetchResponse, JsonRequestProfile] | None:
        """Promote credential-free public JSON POSTs to fast bounded HTTP."""

        if observed.request_json is None:
            return None
        target = urlsplit(observed.url)
        listing = urlsplit(listing_url)
        referer = (
            urlunsplit((listing.scheme, listing.netloc, listing.path or "/", "", ""))
            if (target.scheme, target.hostname, target.port)
            == (listing.scheme, listing.hostname, listing.port)
            else None
        )
        try:
            _validate_public_request_body(observed.request_json)
            request = JsonRequestProfile.model_validate(
                {
                    "method": "POST",
                    "encoding": "json",
                    "body": deepcopy(observed.request_json),
                    "referer": referer,
                }
            )
            request_url = validate_allowed_url(observed.url, allowed_domains)
            await self._executor.ensure_robots_allowed(
                request_url,
                allowed_domains=allowed_domains,
            )
            response = await self._web_search.fetch_page(
                WebFetchRequest(
                    url=request_url,
                    method="POST",
                    body=request.body,
                    body_encoding="json",
                    referer=request.referer,
                    allowed_ports=frozenset({80, 443}),
                    max_redirects=3,
                    max_response_bytes=2 * 1024 * 1024,
                    total_timeout_seconds=12,
                    accepted_content_kinds=frozenset({"json"}),
                ),
                allowed_domains=allowed_domains,
            )
            if not 200 <= response.status_code < 300:
                return None
            preview = _infer_json_endpoint_profile(
                endpoint_id=endpoint_id,
                entry_url=response.final_url,
                content=response.content,
                allowed_domains=allowed_domains,
                fetch_mode="http",
                browser_request_json=request.body,
                http_request=request,
                optimize_request_page_size=True,
                listing_url=listing_url,
            )
            fields = preview.json_api.fields if preview and preview.json_api else None
            if fields is None or not (
                fields.description_path
                or fields.detail_url_path
                or fields.api_resource_url_path
                or (preview is not None and preview.detail.url_template is not None)
            ):
                return None
            return response, request
        except (CrawlParseError, ValueError, WebFetchError):
            return None

    async def _validate_import_path(
        self,
        profile: EndpointProfile,
        items: list[Any],
        *,
        allowed_domains: tuple[str, ...],
    ) -> dict[str, Any]:
        inline = next(
            (
                item
                for item in items
                if item.description is not None and len(item.description.strip()) >= 100
            ),
            None,
        )
        if inline is not None:
            return {
                "mode": "inline_description",
                "content_chars": len(inline.description.strip()),
            }
        target_item = next(
            (item for item in items if item.detail_url or item.api_resource_url),
            None,
        )
        if target_item is None:
            raise SourceProfileError(
                "SOURCE_PROFILE_IMPORT_PATH_MISSING",
                "Profile 没有可验证的岗位详情定位",
            )
        target_url = target_item.detail_url or target_item.api_resource_url
        if target_url is None:
            raise SourceProfileError(
                "SOURCE_PROFILE_IMPORT_PATH_MISSING",
                "Profile 没有可验证的岗位详情定位",
            )
        try:
            await self._executor.ensure_robots_allowed(
                target_url,
                allowed_domains=allowed_domains,
            )
            response = await self._web_search.crawl_page(
                WebCrawlRequest(
                    url=target_url,
                    render_javascript=profile.detail.fetch_mode == "browser",
                    wait_for_selector=profile.detail.content_selector,
                    wait_for_min_text_chars=(
                        300
                        if profile.detail.fetch_mode == "browser"
                        and profile.detail.content_selector is None
                        else None
                    ),
                    check_robots_txt=False,
                    allowed_ports=frozenset({80, 443}),
                    max_response_bytes=2 * 1024 * 1024,
                    total_timeout_seconds=20,
                ),
                allowed_domains=allowed_domains,
            )
        except Exception as error:
            raise SourceProfileError(
                "SOURCE_PROFILE_DETAIL_REPLAY_FAILED",
                f"岗位详情样本回放失败：{type(error).__name__}",
                retryable=_is_retryable_profile_error(error),
            ) from error
        if not 200 <= response.status_code < 300:
            raise SourceProfileError(
                "SOURCE_PROFILE_DETAIL_REPLAY_FAILED",
                f"岗位详情样本返回 HTTP {response.status_code}",
            )
        content = response.content.decode("utf-8", errors="replace")
        if "json" in (response.content_type or "").casefold():
            content_chars = len(content.strip())
            visible_text = content
        else:
            visible_text = BeautifulSoup(content, "html.parser").get_text(
                " ", strip=True
            )
            content_chars = len(visible_text)
        if content_chars < 100:
            raise SourceProfileError(
                "SOURCE_PROFILE_DETAIL_REPLAY_EMPTY",
                "岗位详情样本没有足够的可导入正文",
            )
        identity_evidence = _detail_identity_evidence(
            external_job_id=target_item.external_job_id,
            title=target_item.title,
            final_url=response.final_url,
            content=content,
            visible_text=visible_text,
        )
        if identity_evidence is None:
            raise SourceProfileError(
                "SOURCE_PROFILE_DETAIL_IDENTITY_MISMATCH",
                "岗位详情样本无法证明与列表候选是同一岗位",
            )
        return {
            "mode": "detail_url",
            "status_code": response.status_code,
            "content_chars": content_chars,
            "final_url": response.final_url,
            "identity_evidence": identity_evidence,
        }

    async def _select_profile_response(
        self,
        source_response: WebFetchResponse,
        *,
        endpoint: EndpointRecord,
        allowed_domains: tuple[str, ...],
    ) -> tuple[
        WebFetchResponse,
        dict[str, Any],
        str | None,
        ObservedJsonResponse | None,
    ]:
        observed = tuple(
            dict.fromkeys(
                _remove_volatile_query(candidate)
                for candidate in source_response.observed_json_endpoints
            )
        )
        report: dict[str, Any] = {
            "observed_json_endpoints": len(observed),
            "captured_json_responses": len(source_response.observed_json_responses),
            "probed_json_endpoints": 0,
            "selected": False,
        }
        if endpoint.endpoint_type not in {"auto", "listing", "search"}:
            return source_response, report, None, None
        captured = _best_captured_job_response(source_response.observed_json_responses)
        html_profile = _infer_html_endpoint_profile(
            endpoint_id=endpoint.endpoint_id,
            entry_url=source_response.final_url,
            content=source_response.content,
            fetch_mode=endpoint.fetch_mode,
            allowed_domains=allowed_domains,
        )
        if (
            captured is None
            and html_profile is not None
            and _html_profile_has_import_path(
                html_profile,
                source_response.content,
                allowed_domains=allowed_domains,
            )
        ):
            report["skipped_reason"] = "complete_html_import_path"
            return source_response, report, None, None
        ranked = sorted(observed, key=_api_url_priority, reverse=True)[
            :_MAX_DISCOVERED_API_CANDIDATES
        ]
        best: tuple[int, WebFetchResponse] | None = None
        for candidate_url in ranked:
            if candidate_url == source_response.final_url:
                continue
            try:
                candidate_url = validate_allowed_url(candidate_url, allowed_domains)
                await self._executor.ensure_robots_allowed(
                    candidate_url,
                    allowed_domains=allowed_domains,
                )
                candidate_response = await self._web_search.fetch_page(
                    WebFetchRequest(
                        url=candidate_url,
                        allowed_ports=frozenset({80, 443}),
                        max_redirects=3,
                        max_response_bytes=2 * 1024 * 1024,
                        total_timeout_seconds=12,
                        accepted_content_kinds=frozenset({"json"}),
                    ),
                    allowed_domains=allowed_domains,
                )
            except (CrawlParseError, ValueError, WebFetchError):
                continue
            report["probed_json_endpoints"] += 1
            if not 200 <= candidate_response.status_code < 300:
                continue
            score = _job_json_score(candidate_response.content)
            if score < 9:
                continue
            if best is None or _job_response_priority(
                candidate_response.content,
                candidate_response.final_url,
            ) > _job_response_priority(best[1].content, best[1].final_url):
                best = (score, candidate_response)
        if captured is not None and (
            best is None
            or _job_response_priority(
                captured[1].content,
                captured[1].url,
            )
            > _job_response_priority(best[1].content, best[1].final_url)
        ):
            score, observed_response = captured
            selected = _captured_json_fetch_response(
                source_response,
                observed_response,
            )
            report.update(
                {
                    "selected": True,
                    "selection_mode": "browser_response",
                    "selected_url": observed_response.url,
                    "selected_method": observed_response.request_method,
                    "job_shape_score": score,
                }
            )
            return selected, report, observed_response.url, observed_response
        if best is None:
            return source_response, report, None, None
        score, selected = best
        report.update(
            {
                "selected": True,
                "selection_mode": "credential_free_http",
                "selected_url": selected.final_url,
                "job_shape_score": score,
            }
        )
        return selected, report, None, None


def _best_captured_job_response(
    responses: tuple[ObservedJsonResponse, ...],
) -> tuple[int, ObservedJsonResponse] | None:
    candidates: list[
        tuple[tuple[int, int, int, int, int, int, int], ObservedJsonResponse]
    ] = []
    for response in responses:
        priority = _job_response_priority(response.content, response.url)
        if priority[2] < 9:
            continue
        candidates.append((priority, response))
    if not candidates:
        return None
    _, selected = max(candidates, key=lambda item: item[0])
    return _job_json_score(selected.content), selected


def _job_response_priority(
    content: bytes,
    url: str,
) -> tuple[int, int, int, int, int, int, int]:
    shape = _find_job_json_shape(content)
    if shape is None:
        return (0, 0, 0, 0, 0, 0, 0)
    description_keys = _description_keys(shape.records, shape.key_map)
    has_job_collection = _path_has_job_collection_context(shape.items_path)
    api_keyword_score, _ = _api_url_priority(url)
    total_path = _response_pagination_metadata(content, shape).get("total_items_path")
    total_items = len(shape.records)
    if total_path is not None:
        try:
            value: object = json.loads(content.decode("utf-8", errors="strict"))
            for token in total_path.removeprefix("$.").split("."):
                if not isinstance(value, dict):
                    break
                value = value.get(token)
            observed_total = _metadata_integer(value)
            if observed_total is not None:
                total_items = max(total_items, observed_total)
        except (UnicodeDecodeError, json.JSONDecodeError):
            pass
    taxonomy_markers = (
        "categor",
        "dictionary",
        "facet",
        "families",
        "family",
        "filter",
        "function",
        "label",
    )
    path_segments = (
        _normalize_json_key(segment)
        for segment in urlsplit(url).path.split("/")
        if segment
    )
    taxonomy_response = any(
        marker in segment for segment in path_segments for marker in taxonomy_markers
    )
    return (
        int(not taxonomy_response),
        int(has_job_collection),
        shape.score,
        int(bool(description_keys)),
        api_keyword_score,
        total_items,
        len(shape.records),
    )


def _captured_json_fetch_response(
    source_response: WebFetchResponse,
    response: ObservedJsonResponse,
) -> WebFetchResponse:
    """Project a browser response body without retaining request credentials."""

    return WebFetchResponse(
        requested_url=response.url,
        final_url=response.url,
        fetched_at=source_response.fetched_at,
        status_code=response.status_code,
        content_type=response.content_type,
        headers={"content-type": response.content_type},
        content=response.content,
        content_digest=response.content_digest,
        etag=None,
        last_modified=None,
        redirect_chain=(),
        outcome="success",
    )


def _remove_volatile_query(url: str) -> str:
    parsed = urlsplit(url)
    query = urlencode(
        [
            (key, value)
            for key, value in parse_qsl(parsed.query, keep_blank_values=True)
            if key.casefold() not in _VOLATILE_QUERY_KEYS
            and not _is_sensitive_query_key(key)
        ],
        doseq=True,
    )
    return urlunsplit((parsed.scheme, parsed.netloc, parsed.path, query, ""))


def _is_sensitive_query_key(key: str) -> bool:
    normalized = key.strip().casefold()
    return bool(
        _SECRET_FIELD_RE.search(normalized)
        or "signature" in normalized
        or "credential" in normalized
        or normalized.startswith(("x-amz-", "x-goog-"))
        or normalized in {"auth", "jwt", "session", "sessionid", "sig"}
    )


def _html_profile_has_import_path(
    profile: EndpointProfile,
    content: bytes,
    *,
    allowed_domains: tuple[str, ...],
) -> bool:
    """Return whether inferred HTML can import most candidates on its own."""

    if profile.detail.url_template is not None:
        return True
    config = profile.html
    if config is None:
        return False
    soup = BeautifulSoup(content.decode("utf-8", errors="replace"), "html.parser")
    roots = [
        node for node in soup.select(config.item_selector) if isinstance(node, Tag)
    ]
    if not roots:
        return False
    usable = 0
    for root in roots:
        description = _profile_html_value(
            root,
            (
                config.fields.description.model_dump(exclude_none=True)
                if config.fields.description is not None
                else None
            ),
        )
        if description is not None and len(description.strip()) >= 100:
            usable += 1
            continue
        url_selectors = (
            config.fields.detail_url,
            config.fields.api_resource_url,
        )
        for selector in url_selectors:
            if selector is None:
                continue
            value = _profile_html_value(root, selector.model_dump(exclude_none=True))
            if value is None:
                continue
            try:
                validate_allowed_url(urljoin(profile.entry_url, value), allowed_domains)
            except ValueError:
                continue
            usable += 1
            break
    required = max(1, (len(roots) * 4 + 4) // 5)
    return usable >= required


def _detail_identity_evidence(
    *,
    external_job_id: str | None,
    title: str | None,
    final_url: str,
    content: str,
    visible_text: str,
) -> str | None:
    identifier = (external_job_id or "").strip()
    if identifier:
        pattern = rf"(?<![A-Za-z0-9]){re.escape(identifier)}(?![A-Za-z0-9])"
        if re.search(pattern, f"{final_url}\n{content}", flags=re.IGNORECASE):
            return "external_job_id"
    normalized_title = " ".join((title or "").split()).casefold()
    normalized_text = " ".join(visible_text.split()).casefold()
    if len(normalized_title) >= 3 and normalized_title in normalized_text:
        return "title"
    return None


def _effective_profile_fetch_mode(
    *,
    endpoint_fetch_mode: str,
    source_fetch_mode: str | None = None,
    source_response: WebFetchResponse,
    selected_response: WebFetchResponse,
) -> str:
    """Avoid carrying SPA rendering onto a discovered public JSON endpoint."""

    content_type = selected_response.content_type or selected_response.headers.get(
        "content-type"
    )
    if (
        selected_response is not source_response
        and "json" in (content_type or "").casefold()
    ):
        return "http"
    if source_fetch_mode is not None:
        return source_fetch_mode
    return "browser" if endpoint_fetch_mode == "browser" else "http"


def _http_sample_is_replayable(
    endpoint: EndpointRecord,
    response: WebFetchResponse,
    *,
    allowed_domains: tuple[str, ...],
) -> bool:
    if not 200 <= response.status_code < 300:
        return False
    if endpoint.endpoint_type in {"api", "sitemap"}:
        return True
    if _job_json_score(response.content) >= 9:
        return True
    profile = _infer_html_endpoint_profile(
        endpoint_id=endpoint.endpoint_id,
        entry_url=response.final_url,
        content=response.content,
        fetch_mode="http",
        allowed_domains=allowed_domains,
    )
    return profile is not None and _html_profile_has_import_path(
        profile,
        response.content,
        allowed_domains=allowed_domains,
    )


def _configured_http_request(endpoint: EndpointRecord) -> JsonRequestProfile | None:
    value = endpoint.scope_json.get("request")
    if value is None:
        return None
    if not isinstance(value, dict):
        raise SourceProfileError(
            "SOURCE_REQUEST_CONFIG_INVALID",
            "招聘入口 request 配置必须是对象",
            source_status="unsupported",
        )
    try:
        request = JsonRequestProfile.model_validate(value)
        WebFetchRequest(
            url=endpoint.url,
            method=request.method,
            body=request.body if request.method == "POST" else None,
            body_encoding=request.encoding,
            referer=request.referer,
            accepted_content_kinds=frozenset({"json"}),
        )
        _validate_public_request_body(request.body)
    except ValueError as error:
        raise SourceProfileError(
            "SOURCE_REQUEST_CONFIG_INVALID",
            f"招聘入口 request 配置无效：{error}",
            source_status="unsupported",
        ) from error
    return request


def _validate_public_request_body(value: object, *, depth: int = 0) -> None:
    if depth > 6:
        raise ValueError("公开招聘请求正文嵌套过深")
    if isinstance(value, dict):
        if len(value) > 50:
            raise ValueError("公开招聘请求正文字段过多")
        for key, item in value.items():
            name = str(key)
            if len(name) > 100 or _SECRET_FIELD_RE.search(name):
                raise ValueError("公开招聘请求正文不得包含凭据或敏感字段")
            _validate_public_request_body(item, depth=depth + 1)
    elif isinstance(value, list):
        if len(value) > 100:
            raise ValueError("公开招聘请求正文数组过长")
        for item in value:
            _validate_public_request_body(item, depth=depth + 1)
    elif value is not None and not isinstance(value, str | int | float | bool):
        raise ValueError("公开招聘请求正文包含不支持的数据类型")


def _infer_deterministic_profile(
    *,
    endpoint_id: str,
    entry_url: str,
    content: bytes,
    allowed_domains: tuple[str, ...],
    fetch_mode: str,
    resource_url: str | None = None,
    browser_response_url: str | None = None,
    browser_response_method: str | None = None,
    browser_request_json: dict[str, object] | None = None,
    http_request: JsonRequestProfile | None = None,
    optimize_request_page_size: bool = False,
    listing_url: str | None = None,
    listing_content: bytes | None = None,
) -> EndpointProfile | None:
    profile = _infer_json_endpoint_profile(
        endpoint_id=endpoint_id,
        entry_url=entry_url,
        content=content,
        allowed_domains=allowed_domains,
        fetch_mode=fetch_mode,
        resource_url=resource_url,
        browser_response_url=browser_response_url,
        browser_response_method=browser_response_method,
        browser_request_json=browser_request_json,
        http_request=http_request,
        optimize_request_page_size=optimize_request_page_size,
        listing_url=listing_url,
        listing_content=listing_content,
    )
    if profile is not None:
        return profile
    return _infer_html_endpoint_profile(
        endpoint_id=endpoint_id,
        entry_url=entry_url,
        content=content,
        fetch_mode=fetch_mode,
        allowed_domains=allowed_domains,
    )


def _profile_matches_sample(profile: EndpointProfile, content: bytes) -> bool:
    """Reject an AI selector that cannot see the already fetched sample."""

    if profile.method != "html" or profile.html is None:
        return True
    soup = BeautifulSoup(content.decode("utf-8", errors="replace"), "html.parser")
    try:
        roots = [
            node
            for node in soup.select(profile.html.item_selector)
            if isinstance(node, Tag)
        ]
    except Exception:
        return False
    if len(roots) < 2:
        return False
    fields = profile.html.fields
    identity_configs = (
        fields.external_id,
        fields.detail_url,
        fields.api_resource_url,
    )
    required = max(2, (len(roots) * 4 + 4) // 5)
    try:
        identified = sum(
            any(
                config is not None
                and _profile_html_value(root, config.model_dump(exclude_none=True))
                for config in identity_configs
            )
            for root in roots
        )
    except Exception:
        return False
    return identified >= required


def _api_url_priority(url: str) -> tuple[int, int]:
    lowered = url.casefold()
    keyword_score = sum(
        token in lowered
        for token in ("job", "opening", "position", "post", "requisition")
    )
    return keyword_score, -len(url)


def _infer_html_endpoint_profile(
    *,
    endpoint_id: str,
    entry_url: str,
    content: bytes,
    fetch_mode: str,
    allowed_domains: tuple[str, ...] | None = None,
) -> EndpointProfile | None:
    if allowed_domains is None:
        entry_host = (urlsplit(entry_url).hostname or "").casefold().rstrip(".")
        if not entry_host:
            return None
        allowed_domains = (entry_host,)
    soup = BeautifulSoup(content.decode("utf-8", errors="replace"), "html.parser")
    strategies: list[dict[str, Any]] = [
        *_generic_html_strategies(soup, entry_url=entry_url),
        {
            "item_selector": '[data-ui="job"][data-id]',
            "external_id": {"attribute": "data-id"},
            "detail_url": None,
            "title": {"selector": '[data-ui="job-title"]'},
            "location": {"selector": '[data-ui="job-location"]'},
            "detail_url_suffix": "j/{external_id}/",
        },
    ]
    best: tuple[int, int, EndpointProfile] | None = None
    for strategy_index, strategy in enumerate(strategies):
        item_selector = str(strategy["item_selector"])
        roots = [node for node in soup.select(item_selector) if isinstance(node, Tag)]
        if not 2 <= len(roots) <= 500:
            continue
        title_config = strategy["title"]
        title_values = [_profile_html_value(node, title_config) for node in roots]
        titled = sum(bool(value) for value in title_values)
        external_config = strategy["external_id"]
        external_values = [_profile_html_value(node, external_config) for node in roots]
        detail_config = strategy["detail_url"]
        detail_values = (
            [_profile_html_value(node, detail_config) for node in roots]
            if detail_config is not None
            else []
        )
        required = max(2, (len(roots) * 4 + 4) // 5)
        populated_external_ids = [
            value.strip().casefold() for value in external_values if value
        ]
        if len(populated_external_ids) >= 2:
            required_unique_external_ids = max(
                2,
                (len(populated_external_ids) * 4 + 4) // 5,
            )
            if len(set(populated_external_ids)) < required_unique_external_ids:
                continue
        if detail_config is not None:
            detail_values = [
                value
                if value is not None
                and _is_allowed_profile_url(
                    entry_url=entry_url,
                    value=value,
                    allowed_domains=allowed_domains,
                )
                else None
                for value in detail_values
            ]
            if sum(bool(value) for value in detail_values) < required:
                detail_config = None
                detail_values = []
        identity_values = max(
            (external_values, detail_values),
            key=lambda values: sum(bool(value) for value in values),
        )
        identified = sum(bool(value) for value in identity_values)
        unique_identities = {
            value.strip().casefold() for value in identity_values if value
        }
        if (
            titled < required
            or identified < required
            or len(unique_identities) < required
        ):
            continue
        detail_url_suffix = strategy.get("detail_url_suffix")
        detail = {"fetch_mode": "browser"}
        if detail_url_suffix is not None:
            detail["url_template"] = urljoin(
                f"{entry_url.rstrip('/')}/",
                str(detail_url_suffix),
            )
        fields = {
            "external_id": external_config,
            "detail_url": detail_config,
            "title": title_config,
            "location": strategy.get("location"),
            "date_posted": strategy.get("date_posted"),
            "description": strategy.get("description"),
        }
        profile = EndpointProfile.model_validate(
            {
                "endpoint_id": endpoint_id,
                "method": "html",
                "fetch_mode": "http" if fetch_mode == "http" else "browser",
                "ordering": "unstable",
                "entry_url": entry_url,
                "html": {
                    "item_selector": item_selector,
                    "fields": fields,
                },
                "pagination": _infer_html_pagination(
                    entry_url,
                    soup,
                    item_count=len(roots),
                ),
                "detail": detail,
            }
        )
        optional_coverage = sum(
            sum(bool(_profile_html_value(node, strategy.get(field))) for node in roots)
            for field in ("location", "date_posted", "description")
            if strategy.get(field) is not None
        )
        quality = titled * 4 + identified * 4 + optional_coverage
        if (
            sum(bool(value) for value in detail_values) >= required
            or detail_url_suffix is not None
        ):
            quality += len(roots) * 2
        candidate = (quality, -strategy_index, profile)
        if best is None or candidate[:2] > best[:2]:
            best = candidate
    return best[2] if best is not None else None


def _is_allowed_profile_url(
    *,
    entry_url: str,
    value: str,
    allowed_domains: tuple[str, ...],
) -> bool:
    try:
        validate_allowed_url(urljoin(entry_url, value), allowed_domains)
    except ValueError:
        return False
    return True


def _generic_html_strategies(
    soup: BeautifulSoup,
    *,
    entry_url: str,
) -> tuple[dict[str, Any], ...]:
    strategies: list[dict[str, Any]] = [
        {
            "item_selector": '[itemtype*="JobPosting"]',
            "external_id": {
                "selector": '[itemprop="identifier"]',
                "attribute": "content",
            },
            "detail_url": {"selector": "a[href]", "attribute": "href"},
            "title": {
                "selector": '[itemprop="title"], [data-job-title], h1, h2, h3, h4'
            },
            "location": {
                "selector": (
                    '[itemprop="jobLocation"], [itemprop="addressLocality"], '
                    '[data-job-location], [class*="location"]'
                )
            },
            "date_posted": {"selector": '[itemprop="datePosted"], time[datetime]'},
            "description": {"selector": '[itemprop="description"]'},
            "detail_url_suffix": None,
        }
    ]
    title_selectors = (
        '[itemprop="title"]',
        "[data-job-title]",
        '[data-ui="job-title"]',
        '[class*="job-title"]',
        '[class*="position-title"]',
        "h1, h2, h3, h4",
        "a[href]",
    )
    location_selectors = (
        '[itemprop="jobLocation"]',
        '[itemprop="addressLocality"]',
        "[data-job-location]",
        '[data-ui="job-location"]',
        '[class*="location"]',
    )
    for attribute in (
        "data-job-id",
        "data-position-id",
        "data-requisition-id",
        "data-job-key",
        "data-id",
    ):
        selector = f"[{attribute}]"
        roots = [node for node in soup.select(selector) if isinstance(node, Tag)]
        if not 2 <= len(roots) <= 500:
            continue
        title = _best_profile_selector(roots, title_selectors)
        if title is None:
            continue
        detail_url = (
            {"attribute": "href"}
            if _selector_coverage(roots, None, attribute="href") >= 0.8
            else {"selector": "a[href]", "attribute": "href"}
        )
        strategies.append(
            {
                "item_selector": selector,
                "external_id": {"attribute": attribute},
                "detail_url": detail_url,
                "title": title,
                "location": _best_profile_selector(roots, location_selectors),
                "detail_url_suffix": None,
            }
        )

    semantic_selector = ", ".join(
        f'a[href*="/{token}/"]'
        for token in (
            "job",
            "jobs",
            "position",
            "positions",
            "opening",
            "openings",
            "vacancy",
            "vacancies",
            "requisition",
            "requisitions",
        )
    )
    strategies.extend(_query_identity_anchor_strategies(soup, entry_url=entry_url))
    semantic_roots = [
        node for node in soup.select(semantic_selector) if isinstance(node, Tag)
    ]
    strategies.append(_anchor_strategy(semantic_selector, semantic_roots))

    entry_host = (urlsplit(entry_url).hostname or "").casefold()
    selector_groups: dict[str, list[Tag]] = {}
    for anchor in soup.select("a[href]"):
        if not isinstance(anchor, Tag):
            continue
        href = str(anchor.get("href") or "").strip()
        text = " ".join(anchor.get_text(" ", strip=True).split())
        absolute = urljoin(entry_url, href)
        own_classes = {str(item) for item in anchor.get("class") or ()}
        descendant_classes = {
            str(item)
            for node in anchor.select("[class]")
            for item in node.get("class") or ()
        }
        if (
            not href
            or not 2 <= len(text) <= 300
            or (urlsplit(absolute).hostname or "").casefold() != entry_host
            or not (
                _stable_path_identity(urlsplit(absolute).path)
                or _has_job_anchor_context(
                    anchor,
                    path=urlsplit(absolute).path,
                    class_tokens=own_classes | descendant_classes,
                )
            )
        ):
            continue
        for token in own_classes | descendant_classes:
            if re.fullmatch(r"[A-Za-z_][A-Za-z0-9_-]{0,100}", token):
                selector = (
                    f"a.{token}[href]"
                    if token in own_classes
                    else f"a:has(.{token})[href]"
                )
                selector_groups.setdefault(selector, []).append(anchor)
    ranked_selectors = sorted(
        (
            (selector, len({str(node.get("href")) for node in nodes}))
            for selector, nodes in selector_groups.items()
            if 2 <= len(nodes) <= 500
            and len(soup.select(selector))
            <= max(2, len({str(node.get("href")) for node in nodes}) * 2)
        ),
        key=lambda item: (-item[1], item[0]),
    )[:20]
    strategies.extend(
        _anchor_strategy(
            selector,
            [node for node in soup.select(selector) if isinstance(node, Tag)],
        )
        for selector, _ in ranked_selectors
    )
    strategies.extend(_semantic_class_strategies(soup))
    return tuple(strategies)


def _query_identity_anchor_strategies(
    soup: BeautifulSoup,
    *,
    entry_url: str,
) -> tuple[dict[str, Any], ...]:
    entry_host = (urlsplit(entry_url).hostname or "").casefold()
    identity_groups: dict[tuple[str, str], list[tuple[Tag, str]]] = {}
    for anchor in soup.select("a[href]"):
        if not isinstance(anchor, Tag):
            continue
        href = str(anchor.get("href") or "").strip()
        parsed = urlsplit(urljoin(entry_url, href))
        if (
            not href
            or (parsed.hostname or "").casefold() != entry_host
            or re.fullmatch(r"/[A-Za-z0-9_./~-]+", parsed.path) is None
        ):
            continue
        class_tokens = {str(item) for item in anchor.get("class") or ()}
        class_tokens.update(
            str(item)
            for node in anchor.select("[class]")
            for item in node.get("class") or ()
        )
        if not _has_job_anchor_context(
            anchor,
            path=parsed.path,
            class_tokens=class_tokens,
        ):
            continue
        for key, value in parse_qsl(parsed.query, keep_blank_values=False):
            if (
                _normalize_json_key(key) not in _JOB_IDENTITY_KEYS
                or re.fullmatch(r"[A-Za-z_][A-Za-z0-9_-]*", key) is None
                or not _stable_path_identity(f"/{value}")
            ):
                continue
            identity_groups.setdefault((parsed.path, key), []).append((anchor, value))

    strategies: list[dict[str, Any]] = []
    ranked_groups = sorted(
        identity_groups.items(),
        key=lambda item: (-len(item[1]), item[0]),
    )[:20]
    for (path, key), grouped in ranked_groups:
        if not 2 <= len(grouped) <= 500:
            continue
        required = max(2, (len(grouped) * 4 + 4) // 5)
        if len({value.casefold() for _, value in grouped}) < required:
            continue
        selector = f'a[href*="{path}?{key}="], a[href*="{path}?"][href*="&{key}="]'
        roots = [node for node in soup.select(selector) if isinstance(node, Tag)]
        strategies.append(
            _anchor_strategy(
                selector,
                roots,
                external_id_regex=rf"(?:[?&]){re.escape(key)}=([^&#]+)",
            )
        )
    return tuple(strategies)


def _anchor_strategy(
    selector: str,
    roots: list[Tag],
    *,
    external_id_regex: str = r"/([^/?#]+)(?:[?#].*)?$",
) -> dict[str, Any]:
    title_selectors = (
        *_SEMANTIC_TITLE_SELECTORS,
        '[class*="title" i]',
        '[class*="name" i]',
        '[class~="job"]',
        "strong",
    )
    title = _best_profile_selector(roots, title_selectors) if roots else None
    location = _best_profile_selector(roots, _SEMANTIC_LOCATION_SELECTORS)
    date_posted = _best_profile_selector(roots, _SEMANTIC_DATE_SELECTORS)
    description = _best_profile_selector(roots, _SEMANTIC_DESCRIPTION_SELECTORS)
    return {
        "item_selector": selector,
        "external_id": {
            "attribute": "href",
            "regex": external_id_regex,
        },
        "detail_url": {"attribute": "href"},
        "title": title or {},
        "location": location if location and location.get("selector") else None,
        "date_posted": (
            date_posted if date_posted and date_posted.get("selector") else None
        ),
        "description": (
            description if description and description.get("selector") else None
        ),
        "detail_url_suffix": None,
    }


def _semantic_class_strategies(soup: BeautifulSoup) -> tuple[dict[str, Any], ...]:
    """Infer job cards whose identity is embedded in visible title text.

    Some recruitment portals render each posting as a ``div`` with generated
    CSS classes and expose neither ``data-*`` identity attributes nor detail
    anchors.  A repeated semantic class plus a repeated identifier in the
    title is still a bounded, replayable identity signal.
    """

    selectors = {
        selector
        for node in soup.select("[class]")
        if isinstance(node, Tag)
        for token in node.get("class") or ()
        if (selector := _semantic_item_class_selector(str(token))) is not None
    }
    strategies: list[dict[str, Any]] = []
    for selector in sorted(selectors):
        roots = [node for node in soup.select(selector) if isinstance(node, Tag)]
        if not 2 <= len(roots) <= 500:
            continue
        title = _best_profile_selector(roots, _SEMANTIC_TITLE_SELECTORS)
        if title is None:
            continue
        identity_regex = _infer_text_identity_regex(roots, title)
        if identity_regex is None:
            continue
        external_id = {
            **title,
            "regex": identity_regex,
        }
        detail_url = (
            {"selector": "a[href]", "attribute": "href"}
            if _selector_coverage(roots, "a[href]", attribute="href") >= 0.8
            else None
        )
        fields = {
            "external_id": external_id,
            "detail_url": detail_url,
            "title": title,
            "location": _best_profile_selector(roots, _SEMANTIC_LOCATION_SELECTORS),
            "date_posted": _best_profile_selector(roots, _SEMANTIC_DATE_SELECTORS),
            "description": _best_profile_selector(
                roots, _SEMANTIC_DESCRIPTION_SELECTORS
            ),
        }
        strategies.append(
            {
                "item_selector": selector,
                "external_id": external_id,
                "detail_url": detail_url,
                "title": title,
                "location": fields["location"],
                "date_posted": fields["date_posted"],
                "description": fields["description"],
                "detail_url_suffix": None,
            }
        )
    return tuple(strategies)


def _semantic_item_class_selector(token: str) -> str | None:
    normalized = re.sub(r"[^a-z0-9]", "", token.casefold())
    if (
        _SAFE_CLASS_TOKEN_RE.fullmatch(token) is None
        or "item" not in normalized
        or not any(signal in normalized for signal in _SEMANTIC_ITEM_CLASS_SIGNALS)
        or any(excluded in normalized for excluded in _SEMANTIC_ITEM_CLASS_EXCLUDES)
    ):
        return None
    for fragment in token.split("__"):
        fragment_normalized = re.sub(r"[^a-z0-9]", "", fragment.casefold())
        if (
            _SAFE_CLASS_TOKEN_RE.fullmatch(fragment) is not None
            and fragment.casefold().endswith("-editor")
            and "item" in fragment_normalized
        ):
            return f'[class*="{fragment}"]'
    return f".{token}"


def _infer_text_identity_regex(
    roots: list[Tag], title_config: dict[str, Any]
) -> str | None:
    required = max(2, (len(roots) * 4 + 4) // 5)
    title_values = [_profile_html_value(root, title_config) for root in roots]
    for pattern in _TEXT_IDENTITY_PATTERNS:
        identities: list[str] = []
        for value in title_values:
            if value is None:
                continue
            match = re.search(pattern, value)
            if match is None:
                continue
            candidate = match.group(1).strip()
            if len(candidate) < 4 or not re.search(r"\d", candidate):
                continue
            identities.append(candidate)
        if len(identities) >= required and len(set(identities)) >= required:
            return pattern
    return None


def _best_profile_selector(
    roots: list[Tag],
    selectors: tuple[str, ...],
) -> dict[str, str] | None:
    required = max(2, (len(roots) * 4 + 4) // 5)
    for selector in selectors:
        values = [_profile_html_value(root, {"selector": selector}) for root in roots]
        if sum(bool(value) for value in values) >= required:
            return {"selector": selector}
    if all(root.name == "a" for root in roots):
        return {}
    return None


def _selector_coverage(
    roots: list[Tag],
    selector: str | None,
    *,
    attribute: str | None = None,
) -> float:
    if not roots:
        return 0.0
    config: dict[str, str] = {}
    if selector is not None:
        config["selector"] = selector
    if attribute is not None:
        config["attribute"] = attribute
    return sum(bool(_profile_html_value(root, config)) for root in roots) / len(roots)


def _profile_html_value(root: Tag, config: dict[str, Any] | None) -> str | None:
    if config is None:
        return None
    selector = config.get("selector")
    target = root.select_one(str(selector)) if selector else root
    if not isinstance(target, Tag):
        return None
    attribute = config.get("attribute")
    if attribute:
        raw = target.get(str(attribute))
        if isinstance(raw, list):
            value = " ".join(str(item) for item in raw)
        else:
            value = str(raw or "")
    else:
        value = target.get_text(" ", strip=True)
    value = " ".join(value.split())
    regex = config.get("regex")
    if regex and value:
        match = re.search(str(regex), value)
        if match is None:
            return None
        value = match.group(1) if match.groups() else match.group(0)
    return value or None


def _stable_path_identity(path: str) -> bool:
    segment = next((part for part in reversed(path.split("/")) if part), "")
    if re.fullmatch(
        r"[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-"
        r"[0-9a-fA-F]{4}-[0-9a-fA-F]{12}",
        segment,
    ):
        return True
    if re.fullmatch(r"\d{4,}", segment):
        return True
    return (
        len(segment) >= 6
        and re.search(r"[A-Za-z]", segment) is not None
        and re.search(r"\d", segment) is not None
    )


def _has_job_anchor_context(
    anchor: Tag,
    *,
    path: str,
    class_tokens: set[str],
) -> bool:
    signals = (
        "job",
        "position",
        "posting",
        "opening",
        "vacancy",
        "requisition",
        "role",
    )
    semantic_values = [
        *class_tokens,
        str(anchor.get("data-ui") or ""),
        str(anchor.get("itemprop") or ""),
        *[segment for segment in path.split("/") if segment],
    ]
    return any(
        signal in re.sub(r"[^a-z0-9]", "", value.casefold())
        for value in semantic_values
        for signal in signals
    )


def _infer_html_pagination(
    entry_url: str,
    soup: BeautifulSoup,
    *,
    item_count: int,
) -> dict[str, Any]:
    selectors = (
        ('a[rel~="next"][href]', True),
        ('a[aria-label*="next" i][href]', True),
        ('a[title*="next" i][href]', True),
        ('a[aria-label*="下一页"][href]', True),
        ('a[title*="下一页"][href]', True),
        ('a[class*="next" i][href]', False),
    )
    entry_host = (urlsplit(entry_url).hostname or "").casefold()
    next_labels = {"next", "next page", "下一页", "下页", "›", ">", "→"}
    for selector, semantic_attribute in selectors:
        candidates: list[str] = []
        for node in soup.select(selector):
            if not isinstance(node, Tag):
                continue
            href = str(node.get("href") or "").strip()
            candidate = urljoin(entry_url, href)
            if (
                not href
                or candidate == entry_url
                or (urlsplit(candidate).hostname or "").casefold() != entry_host
            ):
                continue
            label = " ".join(node.get_text(" ", strip=True).split()).casefold()
            if not semantic_attribute and label not in next_labels:
                continue
            candidates.append(candidate)
        if len(set(candidates)) == 1:
            return {"type": "next_link", "next_selector": selector}
    existing_pagination = _page_number_pagination(entry_url)
    if existing_pagination.get("type") != "none":
        return existing_pagination
    containers = soup.select(
        '[class*="pagination" i], [class*="pager" i], nav[aria-label*="page" i]'
    )
    for container in containers:
        if not isinstance(container, Tag):
            continue
        controls = [
            node
            for node in container.select('button, [role="button"]')
            if isinstance(node, Tag)
        ]
        if len(controls) < 3:
            continue
        page_numbers: list[int] = []
        current_page: int | None = None
        forward_control = False
        for control in controls:
            label = " ".join(control.get_text(" ", strip=True).split())
            class_tokens = tuple(
                str(item).casefold() for item in control.get("class") or ()
            )
            semantics = " ".join(
                (
                    *class_tokens,
                    str(control.get("aria-label") or "").casefold(),
                    str(control.get("title") or "").casefold(),
                )
            )
            if any(marker in semantics for marker in ("next", "forward", "下一页")):
                forward_control = True
            if not label.isdecimal():
                continue
            page_number = int(label)
            if not 1 <= page_number <= 500:
                continue
            page_numbers.append(page_number)
            if str(control.get("aria-current") or "").casefold() in {
                "page",
                "true",
            } or any(
                marker in token
                for token in class_tokens
                for marker in ("active", "current", "selected")
            ):
                current_page = page_number
        if not forward_control or current_page is None or len(set(page_numbers)) < 2:
            continue
        last_page = max(page_numbers)
        if last_page <= current_page:
            continue
        return {
            "type": "page_number",
            "page_param": "page",
            "start_page": current_page,
            "page_size_param": "pageSize",
            "page_size": max(min(item_count, 500), _TARGET_PAGE_SIZE),
            "total_pages": last_page,
        }
    return existing_pagination


def _infer_json_endpoint_profile(
    *,
    endpoint_id: str,
    entry_url: str,
    content: bytes,
    allowed_domains: tuple[str, ...],
    fetch_mode: str,
    resource_url: str | None = None,
    browser_response_url: str | None = None,
    browser_response_method: str | None = None,
    browser_request_json: dict[str, object] | None = None,
    http_request: JsonRequestProfile | None = None,
    optimize_request_page_size: bool = False,
    listing_url: str | None = None,
    listing_content: bytes | None = None,
) -> EndpointProfile | None:
    shape = _find_job_json_shape(content)
    if shape is None or shape.score < 9:
        return None
    external_id_key = _preferred_populated_key(
        shape.records,
        shape.key_map,
        _EXTERNAL_ID_PREFERENCES,
    ) or _generic_identity_key(shape.records, shape.key_map)
    json_resource_url = resource_url or entry_url
    detail_url_key = _safe_url_key(
        shape,
        _DETAIL_URL_PREFERENCES,
        entry_url=json_resource_url,
        allowed_domains=allowed_domains,
    )
    if detail_url_key is None:
        detail_url_key = _safe_url_key(
            shape,
            _generic_url_preferences(shape.key_map),
            entry_url=json_resource_url,
            allowed_domains=allowed_domains,
        )
    api_url_key = _safe_url_key(
        shape,
        _API_URL_PREFERENCES,
        entry_url=json_resource_url,
        allowed_domains=allowed_domains,
    )
    if external_id_key is None and detail_url_key is None and api_url_key is None:
        return None
    description_keys = _description_keys(shape.records, shape.key_map)
    description_key = description_keys[0] if description_keys else None
    fields = {
        "external_id_path": _field_path(external_id_key),
        "detail_url_path": _field_path(detail_url_key),
        "api_resource_url_path": _field_path(api_url_key),
        "title_path": _field_path(
            _preferred_populated_key(shape.records, shape.key_map, _TITLE_PREFERENCES)
            or _generic_title_key(
                shape.records,
                shape.key_map,
                allow_generic_name=(
                    _path_has_job_collection_context(shape.items_path)
                    or _has_job_record_context(set(shape.key_map))
                ),
            )
        ),
        "location_path": _field_path(
            _preferred_populated_key(
                shape.records,
                shape.key_map,
                _LOCATION_PREFERENCES,
            )
            or _generic_named_key(
                shape.records,
                shape.key_map,
                signals=(
                    "location",
                    "city",
                    "place",
                    "region",
                    "workplace",
                    "address",
                    "area",
                ),
            )
        ),
        "date_posted_path": _field_path(
            _preferred_populated_key(shape.records, shape.key_map, _DATE_PREFERENCES)
            or _generic_named_key(
                shape.records,
                shape.key_map,
                signals=("posted", "published", "created", "updated", "date", "time"),
            )
        ),
        "description_path": _field_path(description_key),
        "description_paths": [
            _field_path(key) for key in description_keys[1:5] if _field_path(key)
        ],
    }
    pagination = _page_number_pagination(json_resource_url)
    request_body_pagination = _request_body_page_number_pagination(
        browser_request_json,
        optimize_page_size=http_request is None or optimize_request_page_size,
    )
    if pagination["type"] == "none":
        pagination = request_body_pagination
    elif pagination["type"] == request_body_pagination["type"]:
        pagination.update(
            {
                key: value
                for key, value in request_body_pagination.items()
                if key not in {"type", "start_page", "start_offset"}
            }
        )
    if (
        http_request is not None
        and http_request.body
        and not optimize_request_page_size
    ):
        observed_size = _body_page_size(browser_request_json)
        if observed_size is not None:
            pagination["page_size"] = observed_size
    pagination.update(_response_pagination_metadata(content, shape))
    browser_response = (
        _browser_response_selector(
            browser_response_url,
            pagination=pagination,
            request_method=browser_response_method,
        )
        if browser_response_url is not None
        else None
    )

    profile_payload: dict[str, Any] = {
        "endpoint_id": endpoint_id,
        "method": "json_api",
        "fetch_mode": (
            "browser"
            if browser_response is not None or fetch_mode == "browser"
            else "http"
        ),
        "ordering": "unstable",
        "entry_url": entry_url,
        "json_api": {
            "items_path": shape.items_path,
            "fields": fields,
            "request": (
                http_request.model_dump(mode="json") if http_request is not None else {}
            ),
            "browser_response_path": (
                browser_response["path"] if browser_response is not None else None
            ),
            "browser_response_method": (
                browser_response["method"] if browser_response is not None else None
            ),
            "browser_response_query": (
                browser_response["query"] if browser_response is not None else {}
            ),
        },
        "pagination": pagination,
    }
    if (
        (browser_response is not None or listing_url is not None)
        and external_id_key is not None
        and detail_url_key is None
        and api_url_key is None
        and description_key is None
    ):
        detail_template = _infer_rendered_detail_template(
            listing_url=listing_url or entry_url,
            listing_content=listing_content,
            records=shape.records,
            external_id_key=external_id_key,
            allowed_domains=allowed_domains,
        ) or _infer_listing_detail_template(listing_url or entry_url, external_id_key)
        if detail_template is not None:
            try:
                validate_allowed_url(
                    detail_template.replace("{external_id}", "probe"),
                    allowed_domains,
                )
            except ValueError:
                pass
            else:
                profile_payload["detail"] = {
                    "url_template": detail_template,
                    "fetch_mode": "browser",
                }
    return EndpointProfile.model_validate(profile_payload)


def _browser_response_selector(
    url: str,
    *,
    pagination: dict[str, Any],
    request_method: str | None,
) -> dict[str, Any]:
    parsed = urlsplit(url)
    mutable_params = {
        str(pagination.get(key) or "")
        for key in ("page_param", "offset_param", "page_size_param")
    }
    query = {
        key: value
        for key, value in parse_qsl(parsed.query, keep_blank_values=True)
        if key not in mutable_params
        and key.casefold() not in _VOLATILE_QUERY_KEYS
        and not _is_sensitive_query_key(key)
    }
    return {
        "path": parsed.path or "/",
        "method": request_method if request_method in {"GET", "POST"} else None,
        "query": query,
    }


def _infer_rendered_detail_template(
    *,
    listing_url: str,
    listing_content: bytes | None,
    records: Sequence[dict[str, Any]],
    external_id_key: str,
    allowed_domains: tuple[str, ...],
) -> str | None:
    if listing_content is None:
        return None
    identities = {
        str(value).strip()
        for record in records
        if isinstance(value := record.get(external_id_key), str | int)
        and not isinstance(value, bool)
        and re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.:-]{2,100}", str(value).strip())
    }
    if not identities:
        return None
    soup = BeautifulSoup(
        listing_content.decode("utf-8", errors="replace"),
        "html.parser",
    )
    candidates: dict[str, set[str]] = {}
    for anchor in soup.select("a[href]")[:500]:
        href = str(anchor.get("href") or "").strip()
        if not href or href.casefold().startswith(("javascript:", "mailto:")):
            continue
        try:
            detail_url = validate_allowed_url(
                urljoin(listing_url, href),
                allowed_domains,
            )
        except ValueError:
            continue
        parsed = urlsplit(detail_url)
        query = parse_qsl(parsed.query, keep_blank_values=True)
        if any(
            _is_sensitive_query_key(key)
            or _normalize_json_key(key) in _VOLATILE_QUERY_KEYS
            for key, _ in query
        ):
            continue
        parts = parsed.path.split("/")
        path_matches = [
            (index, value) for index, value in enumerate(parts) if value in identities
        ]
        query_matches = [
            (index, value)
            for index, (_, value) in enumerate(query)
            if value in identities
        ]
        if len(path_matches) + len(query_matches) != 1:
            continue
        if path_matches:
            index, identity = path_matches[0]
            parts[index] = "{external_id}"
            template = urlunsplit(
                (parsed.scheme, parsed.netloc, "/".join(parts), parsed.query, "")
            )
        else:
            index, identity = query_matches[0]
            key, _ = query[index]
            query[index] = (key, "{external_id}")
            template_query = urlencode(query).replace(
                "%7Bexternal_id%7D",
                "{external_id}",
            )
            template = urlunsplit(
                (parsed.scheme, parsed.netloc, parsed.path, template_query, "")
            )
        candidates.setdefault(template, set()).add(identity)
    if not candidates:
        return None
    template, matched = max(candidates.items(), key=lambda item: len(item[1]))
    minimum_matches = min(2, len(identities))
    return template if len(matched) >= minimum_matches else None


def _infer_listing_detail_template(
    entry_url: str,
    external_id_key: str,
) -> str | None:
    parsed = urlsplit(entry_url)
    filename = parsed.path.rsplit("/", maxsplit=1)[-1]
    match = re.fullmatch(r"(?P<stem>[A-Za-z0-9_-]+)(?P<suffix>\.html?)", filename)
    if match is None:
        return None
    stem = match.group("stem")
    normalized_stem = _normalize_json_key(stem)
    if not any(
        token in normalized_stem
        for token in ("job", "post", "position", "opening", "vacancy", "role")
    ):
        return None
    query_key = _normalize_json_key(external_id_key)
    if query_key == "id":
        query_key = f"{normalized_stem}id"
    if re.fullmatch(r"[a-z][a-z0-9_]{0,49}", query_key) is None:
        return None
    detail_path = f"{stem}_detail{match.group('suffix')}"
    return f"{urljoin(entry_url, detail_path)}?{query_key}={{external_id}}"


def _page_number_pagination(entry_url: str) -> dict[str, Any]:
    query = {
        _normalize_json_key(key): (key, value)
        for key, value in parse_qsl(urlsplit(entry_url).query, keep_blank_values=True)
    }
    page = next(
        (query[key] for key in _PAGE_PARAMETER_PREFERENCES if key in query),
        None,
    )
    offset = next(
        (query[key] for key in _OFFSET_PARAMETER_PREFERENCES if key in query),
        None,
    )
    if page is not None:
        page_name, page_value = page
        try:
            start_page = max(0, int(page_value))
        except ValueError:
            start_page = 1
        pagination: dict[str, Any] = {
            "type": "page_number",
            "page_param": page_name,
            "start_page": start_page,
        }
    elif offset is not None:
        offset_name, offset_value = offset
        try:
            start_offset = max(0, int(offset_value))
        except ValueError:
            start_offset = 0
        pagination = {
            "type": "offset",
            "offset_param": offset_name,
            "start_offset": start_offset,
        }
    else:
        return {"type": "none"}
    page_size = next(
        (query[key] for key in _PAGE_SIZE_PARAMETER_PREFERENCES if key in query),
        None,
    )
    if page_size is not None:
        page_size_name, page_size_value = page_size
        try:
            parsed_page_size = int(page_size_value)
        except ValueError:
            parsed_page_size = 0
        if 1 <= parsed_page_size <= 500:
            pagination.update(
                {
                    "page_size_param": page_size_name,
                    "page_size": max(parsed_page_size, _TARGET_PAGE_SIZE),
                }
            )
    return pagination


def _request_body_page_number_pagination(
    request_json: dict[str, object] | None,
    *,
    optimize_page_size: bool = True,
) -> dict[str, Any]:
    if request_json is None:
        return {"type": "none"}
    page_candidates: list[tuple[int, int, tuple[str, ...], int]] = []
    offset_candidates: list[tuple[int, int, tuple[str, ...], int]] = []
    size_candidates: list[tuple[int, int, tuple[str, ...], int]] = []

    def visit(value: object, path: tuple[str, ...]) -> None:
        if len(path) >= 8 or not isinstance(value, dict):
            return
        for raw_key, item in value.items():
            key = str(raw_key)
            if re.fullmatch(r"[A-Za-z0-9_:-]+", key) is None:
                continue
            next_path = (*path, key)
            normalized = _normalize_json_key(key)
            if (
                normalized
                in (
                    *_PAGE_PARAMETER_PREFERENCES,
                    *_OFFSET_PARAMETER_PREFERENCES,
                    *_PAGE_SIZE_PARAMETER_PREFERENCES,
                )
                and isinstance(item, str | int)
                and not isinstance(item, bool)
            ):
                try:
                    number = int(item)
                except ValueError:
                    pass
                else:
                    if normalized in _PAGE_PARAMETER_PREFERENCES:
                        page_candidates.append(
                            (
                                len(next_path),
                                _PAGE_PARAMETER_PREFERENCES.index(normalized),
                                next_path,
                                max(0, number),
                            )
                        )
                    elif normalized in _OFFSET_PARAMETER_PREFERENCES:
                        offset_candidates.append(
                            (
                                len(next_path),
                                _OFFSET_PARAMETER_PREFERENCES.index(normalized),
                                next_path,
                                max(0, number),
                            )
                        )
                    elif 1 <= number <= 500:
                        size_candidates.append(
                            (
                                len(next_path),
                                _PAGE_SIZE_PARAMETER_PREFERENCES.index(normalized),
                                next_path,
                                number,
                            )
                        )
            if isinstance(item, dict):
                visit(item, next_path)

    visit(request_json, ())
    if page_candidates:
        _, _, page_path, start_page = min(page_candidates)
        pagination: dict[str, Any] = {
            "type": "page_number",
            "page_body_path": f"$.{'.'.join(page_path)}",
            "start_page": start_page,
        }
        parameter_path = page_path
    elif offset_candidates:
        _, _, offset_path, start_offset = min(offset_candidates)
        pagination = {
            "type": "offset",
            "offset_body_path": f"$.{'.'.join(offset_path)}",
            "start_offset": start_offset,
        }
        parameter_path = offset_path
    else:
        return {"type": "none"}
    if size_candidates:
        _, _, size_path, observed_size = min(
            size_candidates,
            key=lambda item: (
                item[2][:-1] != parameter_path[:-1],
                item[0],
                item[1],
            ),
        )
        pagination.update(
            {
                "page_size_body_path": f"$.{'.'.join(size_path)}",
                "page_size": (
                    max(observed_size, _TARGET_PAGE_SIZE)
                    if optimize_page_size
                    else observed_size
                ),
            }
        )
    return pagination


def _body_page_size(request_json: dict[str, object] | None) -> int | None:
    pagination = _request_body_page_number_pagination(
        request_json,
        optimize_page_size=False,
    )
    value = pagination.get("page_size")
    return value if isinstance(value, int) else None


def _observed_query_page_size(url: str) -> int | None:
    parameters = {
        _normalize_json_key(key): value
        for key, value in parse_qsl(urlsplit(url).query, keep_blank_values=True)
    }
    for name in _PAGE_SIZE_PARAMETER_PREFERENCES:
        value = parameters.get(name)
        if value is None:
            continue
        try:
            size = int(value)
        except ValueError:
            continue
        if 1 <= size <= 500:
            return size
    return None


def _pagination_capacity_variants(
    profile: EndpointProfile,
    *,
    observed_page_size: int | None,
    adaptive: bool,
) -> tuple[EndpointProfile, ...]:
    pagination = profile.pagination
    page_size = pagination.page_size
    if (
        not adaptive
        or page_size is None
        or pagination.type not in {"page_number", "offset"}
        or (
            pagination.page_size_param is None
            and pagination.page_size_body_path is None
        )
    ):
        return (profile,)
    alternatives = sorted(
        {
            size
            for size in (page_size, _TARGET_PAGE_SIZE, 100, 50, 20, observed_page_size)
            if isinstance(size, int) and 1 <= size <= page_size
        },
        reverse=True,
    )
    return tuple(
        profile
        if size == page_size
        else profile.model_copy(
            update={"pagination": pagination.model_copy(update={"page_size": size})}
        )
        for size in alternatives
    )


def _adapt_replayed_pagination(
    profile: EndpointProfile,
    replay: DiscoveryPage,
    *,
    adaptive: bool,
) -> EndpointProfile:
    pagination = profile.pagination
    if not adaptive or pagination.type not in {"page_number", "offset"}:
        return profile
    requested_size = pagination.page_size
    returned_size = replay.response_page_size
    pagination_updates: dict[str, Any] = {}
    if (
        requested_size is not None
        and returned_size is not None
        and 1 <= returned_size < requested_size
        and returned_size >= len(replay.items)
        and (
            (replay.total_items is not None and replay.total_items > len(replay.items))
            or (
                profile.method == "html"
                and replay.total_pages is not None
                and replay.total_pages > 1
            )
        )
    ):
        pagination_updates["page_size"] = returned_size
    if (
        pagination.total_pages is not None
        and replay.total_pages is not None
        and replay.total_pages != pagination.total_pages
    ):
        pagination_updates["total_pages"] = replay.total_pages
    if pagination_updates:
        pagination = pagination.model_copy(update=pagination_updates)
        profile = profile.model_copy(update={"pagination": pagination})
    effective_size = pagination.page_size
    if effective_size is None or replay.total_items is None:
        return profile
    required_pages = (replay.total_items + effective_size - 1) // effective_size
    if required_pages <= profile.incremental.maximum_pages:
        return profile
    incremental = profile.incremental.model_copy(
        update={"maximum_pages": min(500, required_pages)}
    )
    return profile.model_copy(update={"incremental": incremental})


def _response_pagination_metadata(
    content: bytes,
    shape: _JsonJobShape,
) -> dict[str, str]:
    try:
        payload = json.loads(content.decode("utf-8", errors="strict"))
    except (UnicodeDecodeError, json.JSONDecodeError):
        return {}
    if not isinstance(payload, dict):
        return {}
    collection_parent = tuple(shape.items_path.removeprefix("$.").split("."))[:-1]
    found: dict[str, list[tuple[int, int, int, str]]] = {
        "response_page_size_path": [],
        "total_items_path": [],
        "total_pages_path": [],
        "has_next_path": [],
    }

    def visit(value: object, path: tuple[str, ...]) -> None:
        if len(path) > 5 or not isinstance(value, dict):
            return
        for key, item in value.items():
            name = str(key)
            if re.fullmatch(r"[A-Za-z0-9_:-]+", name) is None:
                continue
            item_path = (*path, name)
            normalized = _normalize_json_key(name)
            shared = 0
            for left, right in zip(item_path[:-1], collection_parent, strict=False):
                if left != right:
                    break
                shared += 1
            preferences: tuple[str, ...] | None = None
            field: str | None = None
            if (
                normalized in _TOTAL_ITEMS_PREFERENCES
                and _metadata_integer(item) is not None
            ):
                if (_metadata_integer(item) or 0) >= len(shape.records):
                    field = "total_items_path"
                    preferences = _TOTAL_ITEMS_PREFERENCES
            elif (
                normalized in _PAGE_SIZE_PARAMETER_PREFERENCES
                and _metadata_integer(item) is not None
                and 1 <= (_metadata_integer(item) or 0) <= 500
            ):
                field = "response_page_size_path"
                preferences = _PAGE_SIZE_PARAMETER_PREFERENCES
            elif (
                normalized in _TOTAL_PAGES_PREFERENCES
                and _metadata_integer(item) is not None
            ):
                if (_metadata_integer(item) or 0) >= 1:
                    field = "total_pages_path"
                    preferences = _TOTAL_PAGES_PREFERENCES
            elif normalized in _HAS_NEXT_PREFERENCES and isinstance(item, bool):
                field = "has_next_path"
                preferences = _HAS_NEXT_PREFERENCES
            if field is not None and preferences is not None:
                found[field].append(
                    (
                        -shared,
                        preferences.index(normalized),
                        len(item_path),
                        f"$.{'.'.join(item_path)}",
                    )
                )
            if isinstance(item, dict):
                visit(item, item_path)

    visit(payload, ())
    return {key: min(candidates)[-1] for key, candidates in found.items() if candidates}


def _metadata_integer(value: object) -> int | None:
    if isinstance(value, bool):
        return None
    if isinstance(value, int):
        return value
    if isinstance(value, str) and value.isdecimal():
        return int(value)
    return None


def _job_json_score(content: bytes) -> int:
    shape = _find_job_json_shape(content)
    return shape.score if shape is not None else 0


def _find_job_json_shape(content: bytes) -> _JsonJobShape | None:
    try:
        payload = json.loads(content.decode("utf-8", errors="strict"))
    except (UnicodeDecodeError, json.JSONDecodeError):
        return None
    best: _JsonJobShape | None = None
    pending: list[tuple[Any, str, int]] = [(payload, "$", 0)]
    while pending:
        value, path, depth = pending.pop()
        if depth > 6:
            continue
        if isinstance(value, dict):
            pending.extend(
                (item, f"{path}.{key}", depth + 1)
                for key, item in value.items()
                if re.fullmatch(r"[A-Za-z0-9_:-]+", str(key))
            )
            continue
        if not isinstance(value, list):
            continue
        records = [item for item in value[:10] if isinstance(item, dict)]
        if not records:
            pending.extend((item, f"{path}[*]", depth + 1) for item in value[:20])
            continue
        key_map = _populated_json_key_map(records)
        keys = set(key_map)
        score = 0
        if keys & _JOB_IDENTITY_KEYS or _generic_identity_key(records, key_map):
            score += 5
        collection_context = _path_has_job_collection_context(path)
        record_context = _has_job_record_context(keys)
        if keys & _JOB_TITLE_KEYS or _generic_title_key(
            records,
            key_map,
            allow_generic_name=collection_context or record_context,
        ):
            score += 4
        if keys & _JOB_URL_KEYS or _generic_url_preferences(key_map):
            score += 3
        if keys & _JOB_LOCATION_KEYS:
            score += 1
        if keys & _JOB_DESCRIPTION_KEYS:
            score += 1
        if len(records) >= 2:
            score += 1
        if not record_context and not collection_context:
            score = min(score, 8)
        candidate = _JsonJobShape(
            score=score,
            items_path=path,
            records=tuple(records),
            key_map=key_map,
        )
        if best is None or candidate.score > best.score:
            best = candidate
        pending.extend(
            (item, f"{path}[*].{key}", depth + 1)
            for record in records
            for key, item in record.items()
            if re.fullmatch(r"[A-Za-z0-9_:-]+", str(key))
        )
    return best


def _normalize_json_key(value: object) -> str:
    return re.sub(r"[^a-z0-9]", "", str(value).casefold())


def _populated_json_key_map(records: Sequence[dict[str, Any]]) -> dict[str, str]:
    raw_keys = dict.fromkeys(str(key) for record in records for key in record)
    selected: dict[str, tuple[tuple[int, int], str]] = {}
    for key in raw_keys:
        values = [
            value
            for record in records
            if _meaningful_json_value(value := record.get(key))
        ]
        quality = (
            len(values),
            sum(len(value) if isinstance(value, str | list) else 1 for value in values),
        )
        normalized = _normalize_json_key(key)
        existing = selected.get(normalized)
        if existing is None or quality > existing[0]:
            selected[normalized] = (quality, key)
    return {normalized: item[1] for normalized, item in selected.items()}


def _meaningful_json_value(value: Any) -> bool:
    if value is None or isinstance(value, bool):
        return False
    if isinstance(value, str):
        return bool(value.strip())
    if isinstance(value, list):
        return bool(value)
    return not isinstance(value, dict)


def _preferred_key(
    key_map: dict[str, str],
    preferences: tuple[str, ...],
) -> str | None:
    return next((key_map[key] for key in preferences if key in key_map), None)


def _preferred_populated_key(
    records: Sequence[dict[str, Any]],
    key_map: dict[str, str],
    preferences: tuple[str, ...],
) -> str | None:
    for preference in preferences:
        key = key_map.get(preference)
        if key is not None and any(
            _meaningful_json_value(record.get(key)) for record in records
        ):
            return key
    return None


def _generic_identity_key(
    records: Sequence[dict[str, Any]],
    key_map: dict[str, str],
) -> str | None:
    required = max(2, (len(records) * 4 + 4) // 5)
    candidates: list[tuple[int, str]] = []
    blockers = (
        "company",
        "category",
        "country",
        "location",
        "product",
        "source",
        "department",
        "organization",
        "tenant",
        "user",
    )
    context_tokens = (
        "job",
        "position",
        "post",
        "requisition",
        "vacancy",
        "opening",
        "role",
    )
    suffixes = ("id", "uuid", "code", "ref", "reference", "number", "no", "key")
    for normalized, key in key_map.items():
        has_context = any(token in normalized for token in context_tokens)
        if any(token in normalized for token in blockers) and not has_context:
            continue
        if normalized != "id" and not any(
            normalized.endswith(item) for item in suffixes
        ):
            continue
        values = [
            str(record[key]).strip()
            for record in records
            if key in record
            and record[key] is not None
            and not isinstance(record[key], (bool, dict, list))
            and str(record[key]).strip()
        ]
        if (
            len(values) < required
            or len({value.casefold() for value in values}) < required
        ):
            continue
        if any(len(value) > 300 for value in values):
            continue
        score = (10 if has_context else 0) + (5 if normalized == "id" else 0)
        score += max(
            (len(suffix) for suffix in suffixes if normalized.endswith(suffix)),
            default=0,
        )
        candidates.append((score, key))
    return max(candidates)[1] if candidates else None


def _generic_title_key(
    records: Sequence[dict[str, Any]],
    key_map: dict[str, str],
    *,
    allow_generic_name: bool = False,
) -> str | None:
    required = max(2, (len(records) * 4 + 4) // 5)
    context_tokens = (
        "job",
        "position",
        "post",
        "requisition",
        "vacancy",
        "opening",
        "role",
    )
    blockers = ("company", "category", "location", "department", "product")
    candidates: list[tuple[int, str]] = []
    for normalized, key in key_map.items():
        has_context = any(token in normalized for token in context_tokens)
        has_title_signal = "title" in normalized or (
            has_context and any(token in normalized for token in ("name", "label"))
        )
        if allow_generic_name and normalized in {"name", "label"}:
            has_title_signal = True
        if not has_title_signal or any(token in normalized for token in blockers):
            continue
        values = [
            str(record[key]).strip()
            for record in records
            if key in record
            and isinstance(record[key], str)
            and str(record[key]).strip()
        ]
        if len(values) < required or not all(
            2 <= len(value) <= 300 for value in values
        ):
            continue
        score = (10 if has_context else 0) + (5 if "title" in normalized else 0)
        candidates.append((score, key))
    return max(candidates)[1] if candidates else None


def _generic_named_key(
    records: Sequence[dict[str, Any]],
    key_map: dict[str, str],
    *,
    signals: tuple[str, ...],
    minimum_average_length: float = 1,
) -> str | None:
    required = max(1, (len(records) * 3 + 3) // 4)
    candidates: list[tuple[int, str]] = []
    for normalized, key in key_map.items():
        signal_score = sum(signal in normalized for signal in signals)
        if signal_score == 0:
            continue
        values = [
            str(record[key]).strip()
            for record in records
            if key in record
            and record[key] is not None
            and not isinstance(record[key], (bool, dict, list))
            and str(record[key]).strip()
        ]
        if len(values) < required:
            continue
        average_length = sum(len(value) for value in values) / len(values)
        if average_length < minimum_average_length:
            continue
        candidates.append((signal_score * 10 - len(normalized), key))
    return max(candidates)[1] if candidates else None


def _description_keys(
    records: Sequence[dict[str, Any]],
    key_map: dict[str, str],
) -> tuple[str, ...]:
    required = max(1, (len(records) * 2 + 2) // 3)
    signals = (
        "desc",
        "description",
        "summary",
        "responsib",
        "require",
        "qualification",
        "duties",
        "duty",
        "mainbusiness",
        "jobcontent",
        "positioncontent",
        "workcontent",
        "servicecondition",
    )
    ranked: list[tuple[int, float, str]] = []
    for normalized, key in key_map.items():
        if normalized != "desc" and not any(signal in normalized for signal in signals):
            continue
        values = [
            str(record[key]).strip()
            for record in records
            if key in record
            and isinstance(record[key], str)
            and str(record[key]).strip()
        ]
        if len(values) < required:
            continue
        average_length = sum(len(value) for value in values) / len(values)
        if average_length < 40:
            continue
        preference = (
            _DESCRIPTION_PREFERENCES.index(normalized)
            if normalized in _DESCRIPTION_PREFERENCES
            else len(_DESCRIPTION_PREFERENCES)
        )
        ranked.append((preference, -average_length, key))
    ranked.sort()
    return tuple(key for _, _, key in ranked)


def _generic_url_preferences(key_map: dict[str, str]) -> tuple[str, ...]:
    decorative_signals = (
        "avatar",
        "banner",
        "cover",
        "file",
        "icon",
        "image",
        "logo",
        "photo",
        "picture",
        "video",
    )
    job_signals = (
        "apply",
        "detail",
        "job",
        "opening",
        "position",
        "posting",
        "requisition",
        "vacancy",
    )
    candidates = [
        normalized
        for normalized in key_map
        if any(token in normalized for token in ("url", "href", "link"))
        and (
            not any(token in normalized for token in decorative_signals)
            or any(token in normalized for token in job_signals)
        )
    ]
    return tuple(
        sorted(
            candidates,
            key=lambda value: (
                -sum(
                    token in value
                    for token in (
                        "job",
                        "position",
                        "requisition",
                        "vacancy",
                        "opening",
                        "detail",
                    )
                ),
                len(value),
                value,
            ),
        )
    )


def _has_job_record_context(keys: set[str]) -> bool:
    signals = (
        "job",
        "position",
        "requisition",
        "vacancy",
        "opening",
        "career",
        "employment",
        "responsib",
        "qualification",
        "requirement",
        "salary",
        "workyear",
    )
    return any(signal in key for key in keys for signal in signals)


def _path_has_job_collection_context(path: str) -> bool:
    collection = _normalize_json_key(path.rsplit(".", maxsplit=1)[-1])
    signals = (
        "jobs",
        "positions",
        "postings",
        "requisitions",
        "vacancies",
        "openings",
        "openpositions",
        "roles",
    )
    return any(
        collection == signal or collection.endswith(signal) for signal in signals
    )


def _field_path(key: str | None) -> str | None:
    return f"$.{key}" if key is not None else None


def _is_retryable_profile_error(error: BaseException) -> bool:
    seen: set[int] = set()
    current: BaseException | None = error
    while current is not None and id(current) not in seen:
        seen.add(id(current))
        if isinstance(current, TimeoutError) or getattr(current, "retryable", False):
            return True
        status_code = getattr(current, "status_code", None)
        if isinstance(status_code, int) and (
            status_code == 429 or 500 <= status_code <= 599
        ):
            return True
        current = current.__cause__ or current.__context__
    return False


def _safe_url_key(
    shape: _JsonJobShape,
    preferences: tuple[str, ...],
    *,
    entry_url: str,
    allowed_domains: tuple[str, ...],
) -> str | None:
    for normalized in preferences:
        key = shape.key_map.get(normalized)
        if key is None:
            continue
        seen = False
        safe = True
        for record in shape.records:
            raw = record.get(key)
            if raw is None or not str(raw).strip():
                continue
            seen = True
            try:
                validate_allowed_url(urljoin(entry_url, str(raw)), allowed_domains)
            except ValueError:
                safe = False
                break
        if seen and safe:
            return key
    return None


def _sanitize_sample(content: bytes, content_type: str | None) -> str:
    raw = content.decode("utf-8", errors="replace")
    lowered_type = (content_type or "").casefold()
    if "json" in lowered_type or raw.lstrip().startswith(("{", "[")):
        try:
            payload = json.loads(raw)
        except json.JSONDecodeError:
            return raw[:_MAX_PROFILE_SAMPLE_CHARS]
        sanitized = _redact_json(payload)
        return json.dumps(
            sanitized,
            ensure_ascii=False,
            sort_keys=True,
            separators=(",", ":"),
        )[:_MAX_PROFILE_SAMPLE_CHARS]
    soup = BeautifulSoup(raw, "html.parser")
    for node in soup.find_all(["script", "style", "noscript", "iframe", "object"]):
        node.decompose()
    for comment in soup.find_all(string=lambda value: isinstance(value, Comment)):
        comment.extract()
    for node in soup.find_all(True):
        if not isinstance(node, Tag):
            continue
        if node.attrs is None:
            continue
        style = str(node.get("style") or "").casefold().replace(" ", "")
        if (
            node.has_attr("hidden")
            or "display:none" in style
            or "visibility:hidden" in style
        ):
            node.decompose()
            continue
        for attribute in tuple(node.attrs):
            if _SECRET_FIELD_RE.search(attribute):
                node.attrs.pop(attribute, None)
    return str(soup)[:_MAX_PROFILE_SAMPLE_CHARS]


def _redact_json(value: Any) -> Any:
    if isinstance(value, dict):
        return {
            str(key): (
                "[REDACTED]"
                if _SECRET_FIELD_RE.search(str(key))
                else _redact_json(item)
            )
            for key, item in list(value.items())[:200]
        }
    if isinstance(value, list):
        return [_redact_json(item) for item in value[:_MAX_PROFILE_JSON_ITEMS]]
    if isinstance(value, str):
        return value[:_MAX_PROFILE_JSON_STRING_CHARS]
    return deepcopy(value)


__all__ = [
    "GeneratedSourceProfile",
    "SourceProfileError",
    "SourceProfiler",
]
