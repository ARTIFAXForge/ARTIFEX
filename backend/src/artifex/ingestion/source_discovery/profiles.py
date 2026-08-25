from __future__ import annotations

from typing import Any, Literal, Self

from pydantic import BaseModel, ConfigDict, Field, StringConstraints, model_validator
from typing_extensions import Annotated


NonEmpty = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1)]
JsonObjectPath = Annotated[
    str,
    StringConstraints(
        strip_whitespace=True,
        min_length=3,
        max_length=500,
        pattern=r"^\$\.[A-Za-z0-9_:-]+(?:\.[A-Za-z0-9_:-]+)*$",
    ),
]


class _StrictModel(BaseModel):
    model_config = ConfigDict(extra="forbid")


class HtmlValueSelector(_StrictModel):
    selector: NonEmpty | None = None
    attribute: NonEmpty | None = None
    regex: Annotated[str | None, StringConstraints(max_length=500)] = None


class HtmlFieldMapping(_StrictModel):
    external_id: HtmlValueSelector | None = None
    detail_url: HtmlValueSelector | None = None
    title: HtmlValueSelector | None = None
    location: HtmlValueSelector | None = None
    date_posted: HtmlValueSelector | None = None
    api_resource_url: HtmlValueSelector | None = None
    description: HtmlValueSelector | None = None


class HtmlDiscoveryProfile(_StrictModel):
    item_selector: NonEmpty
    fields: HtmlFieldMapping

    @model_validator(mode="after")
    def require_stable_identity_hint(self) -> Self:
        if self.fields.external_id is None and self.fields.detail_url is None:
            raise ValueError("HTML Profile 必须提供 external_id 或 detail_url")
        return self


class JsonFieldMapping(_StrictModel):
    external_id_path: NonEmpty | None = None
    detail_url_path: NonEmpty | None = None
    title_path: NonEmpty | None = None
    location_path: NonEmpty | None = None
    date_posted_path: NonEmpty | None = None
    api_resource_url_path: NonEmpty | None = None
    description_path: NonEmpty | None = None
    description_paths: list[NonEmpty] = Field(default_factory=list, max_length=4)


class JsonRequestProfile(_StrictModel):
    method: Literal["GET", "POST"] = "GET"
    encoding: Literal["json", "form"] = "json"
    body: dict[str, Any] = Field(default_factory=dict, max_length=50)
    referer: NonEmpty | None = None

    @model_validator(mode="after")
    def validate_request(self) -> Self:
        if self.method == "GET" and self.body:
            raise ValueError("GET 招聘接口不能配置请求正文")
        if self.referer is not None and self.method != "POST":
            raise ValueError("referer 只适用于显式 POST 招聘接口")
        return self


class JsonDiscoveryProfile(_StrictModel):
    items_path: NonEmpty
    fields: JsonFieldMapping
    request: JsonRequestProfile = Field(default_factory=JsonRequestProfile)
    browser_response_path: NonEmpty | None = None
    browser_response_method: Literal["GET", "POST"] | None = None
    browser_response_query: dict[str, str] = Field(
        default_factory=dict,
        max_length=20,
    )

    @model_validator(mode="after")
    def require_stable_identity_hint(self) -> Self:
        if (
            self.fields.external_id_path is None
            and self.fields.detail_url_path is None
            and self.fields.api_resource_url_path is None
        ):
            raise ValueError("JSON Profile 必须提供岗位编号、详情 URL 或 API 资源键")
        if self.browser_response_query and self.browser_response_path is None:
            raise ValueError("browser_response_query 必须配合 browser_response_path")
        if (
            self.browser_response_method is not None
            and self.browser_response_path is None
        ):
            raise ValueError("browser_response_method 必须配合 browser_response_path")
        if self.browser_response_path is not None:
            path = self.browser_response_path
            if not path.startswith("/") or "?" in path or "#" in path:
                raise ValueError("browser_response_path 必须是无查询参数的绝对路径")
            if any(
                not key.strip() or len(key) > 100 or len(value) > 500
                for key, value in self.browser_response_query.items()
            ):
                raise ValueError("browser_response_query 包含非法键值")
        return self


class SitemapDiscoveryProfile(_StrictModel):
    include_pattern: Annotated[str | None, StringConstraints(max_length=500)] = None


class PaginationProfile(_StrictModel):
    type: Literal["none", "page_number", "offset", "next_link", "cursor"] = "none"
    page_param: NonEmpty | None = None
    page_body_path: JsonObjectPath | None = None
    start_page: int = Field(default=1, ge=0)
    offset_param: NonEmpty | None = None
    offset_body_path: JsonObjectPath | None = None
    start_offset: int = Field(default=0, ge=0)
    page_size_param: NonEmpty | None = None
    page_size_body_path: JsonObjectPath | None = None
    page_size: int | None = Field(default=None, ge=1, le=500)
    response_page_size_path: JsonObjectPath | None = None
    total_items_path: JsonObjectPath | None = None
    total_pages_path: JsonObjectPath | None = None
    total_pages: int | None = Field(default=None, ge=1, le=500)
    has_next_path: JsonObjectPath | None = None
    next_selector: NonEmpty | None = None
    cursor_path: NonEmpty | None = None
    cursor_param: NonEmpty | None = None
    cursor_body_path: JsonObjectPath | None = None

    @model_validator(mode="after")
    def validate_strategy(self) -> Self:
        if self.type == "page_number" and (
            self.page_param is None and self.page_body_path is None
        ):
            raise ValueError("page_number 分页必须提供 page_param 或 page_body_path")
        if self.type != "page_number" and self.page_body_path is not None:
            raise ValueError("page_body_path 只适用于 page_number 分页")
        if self.type == "offset" and (
            self.offset_param is None and self.offset_body_path is None
        ):
            raise ValueError("offset 分页必须提供 offset_param 或 offset_body_path")
        if self.type != "offset" and (
            self.offset_param is not None or self.offset_body_path is not None
        ):
            raise ValueError("offset 参数只适用于 offset 分页")
        if self.page_size_body_path is not None and self.page_size is None:
            raise ValueError("page_size_body_path 必须配合 page_size")
        if self.type == "next_link" and self.next_selector is None:
            raise ValueError("next_link 分页必须提供 next_selector")
        if self.type == "cursor" and (
            self.cursor_path is None
            or (self.cursor_param is None and self.cursor_body_path is None)
        ):
            raise ValueError("cursor 分页必须提供 cursor_path 和 cursor 参数")
        if self.type != "cursor" and self.cursor_body_path is not None:
            raise ValueError("cursor_body_path 只适用于 cursor 分页")
        return self


class DetailProfile(_StrictModel):
    url_template: NonEmpty | None = None
    fetch_mode: Literal["http", "browser"] = "http"
    content_selector: NonEmpty | None = None

    @model_validator(mode="after")
    def validate_url_template(self) -> Self:
        if self.url_template is None:
            return self
        remainder = self.url_template.replace("{external_id}", "", 1)
        if (
            self.url_template.count("{external_id}") != 1
            or "{" in remainder
            or "}" in remainder
        ):
            raise ValueError(
                "detail.url_template 必须且只能包含一个 {external_id} 占位符"
            )
        return self


class IncrementalProfile(_StrictModel):
    minimum_pages: int = Field(default=2, ge=1, le=10)
    stop_after_known_pages: int = Field(default=2, ge=1, le=10)
    maximum_pages: int = Field(default=100, ge=1, le=500)
    overlap_pages: int = Field(default=2, ge=0, le=10)

    @model_validator(mode="after")
    def validate_page_bounds(self) -> Self:
        if self.minimum_pages > self.maximum_pages:
            raise ValueError("minimum_pages 不能大于 maximum_pages")
        return self


class EndpointProfile(_StrictModel):
    endpoint_id: NonEmpty
    method: Literal["html", "json_api", "sitemap"]
    fetch_mode: Literal["http", "browser"] = "http"
    ordering: Literal["newest_first", "oldest_first", "unstable"] = "newest_first"
    entry_url: NonEmpty
    html: HtmlDiscoveryProfile | None = None
    json_api: JsonDiscoveryProfile | None = None
    sitemap: SitemapDiscoveryProfile | None = None
    pagination: PaginationProfile = Field(default_factory=PaginationProfile)
    detail: DetailProfile = Field(default_factory=DetailProfile)
    incremental: IncrementalProfile = Field(default_factory=IncrementalProfile)

    @model_validator(mode="after")
    def validate_method_payload(self) -> Self:
        expected = {
            "html": self.html,
            "json_api": self.json_api,
            "sitemap": self.sitemap,
        }
        if expected[self.method] is None:
            raise ValueError(f"{self.method} Profile 缺少对应配置")
        populated = sum(value is not None for value in expected.values())
        if populated != 1:
            raise ValueError("每个 Endpoint Profile 只能配置一种发现方法")
        if self.method == "sitemap" and self.pagination.type != "none":
            raise ValueError("Sitemap 不支持额外分页")
        if (
            self.json_api is not None
            and self.json_api.browser_response_path is not None
            and self.fetch_mode != "browser"
        ):
            raise ValueError("浏览器 JSON 响应 Profile 必须使用 browser fetch_mode")
        body_pagination = any(
            path is not None
            for path in (
                self.pagination.page_body_path,
                self.pagination.offset_body_path,
                self.pagination.page_size_body_path,
                self.pagination.cursor_body_path,
            )
        )
        if body_pagination and (
            self.json_api is None
            or not (
                (
                    self.fetch_mode == "browser"
                    and self.json_api.browser_response_path is not None
                    and self.json_api.browser_response_method == "POST"
                )
                or (
                    self.fetch_mode == "http" and self.json_api.request.method == "POST"
                )
            )
        ):
            raise ValueError("请求体分页必须绑定已验证的浏览器或显式 HTTP POST")
        return self


class CrawlProfileSpec(_StrictModel):
    schema_version: Literal["source-crawl-profile/1.0"] = "source-crawl-profile/1.0"
    endpoints: list[EndpointProfile] = Field(min_length=1, max_length=50)

    @model_validator(mode="after")
    def unique_endpoints(self) -> Self:
        endpoint_ids = [profile.endpoint_id for profile in self.endpoints]
        if len(endpoint_ids) != len(set(endpoint_ids)):
            raise ValueError("Profile 中 endpoint_id 不能重复")
        return self


class LLMEndpointProfile(_StrictModel):
    profile: EndpointProfile
    confidence: float = Field(ge=0, le=1)
    rationale: Annotated[
        str, StringConstraints(strip_whitespace=True, min_length=1, max_length=1000)
    ]


__all__ = [
    "CrawlProfileSpec",
    "DetailProfile",
    "EndpointProfile",
    "HtmlDiscoveryProfile",
    "HtmlFieldMapping",
    "HtmlValueSelector",
    "IncrementalProfile",
    "JsonDiscoveryProfile",
    "JsonFieldMapping",
    "JsonRequestProfile",
    "LLMEndpointProfile",
    "PaginationProfile",
    "SitemapDiscoveryProfile",
]
