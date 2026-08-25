"""Agent adapter for the code-callable :mod:`artifex.websearch` service.

The Agent contract intentionally remains metadata-only: it can search a
configured public source, but it does not expose page bodies or cleaning
results. Other backend code should depend on ``WebSearchService`` directly.
"""

from __future__ import annotations

import ipaddress
from typing import Annotated
from urllib.parse import urlsplit

from pydantic import Field, StringConstraints, field_validator

from artifex.agent.contracts import (
    IdempotencyStrategy,
    RedactionPolicy,
    ReconciliationStrategy,
    RiskLevel,
    SideEffectKind,
    StrictContract,
    SupervisionMode,
    ToolConcurrency,
)
from artifex.agent.tools.spec import (
    DeclaredRiskClassifier,
    RegisteredTool,
    build_tool_spec,
)
from artifex.identity.permissions import Permission
from artifex.websearch import SearchHit, WebSearchService


BoundedQuery = Annotated[
    str,
    StringConstraints(strip_whitespace=True, min_length=2, max_length=300),
]
BoundedTitle = Annotated[
    str,
    StringConstraints(strip_whitespace=True, min_length=1, max_length=300),
]
BoundedUrl = Annotated[str, StringConstraints(strip_whitespace=True, max_length=2_048)]
BoundedSnippet = Annotated[
    str,
    StringConstraints(strip_whitespace=True, min_length=1, max_length=500),
]
BoundedSource = Annotated[
    str,
    StringConstraints(strip_whitespace=True, min_length=1, max_length=100),
]
BoundedProvider = Annotated[
    str,
    StringConstraints(strip_whitespace=True, min_length=1, max_length=50),
]
BoundedNotice = Annotated[
    str | None,
    StringConstraints(strip_whitespace=True, min_length=1, max_length=300),
]


class WebSearchResult(StrictContract):
    """Single bounded result exposed to the Agent runtime."""

    title: BoundedTitle
    url: BoundedUrl
    snippet: BoundedSnippet
    source: BoundedSource
    rank: int = Field(ge=1)

    @field_validator("url")
    @classmethod
    def _reject_unsafe_url(cls, value: str) -> str:
        parsed = urlsplit(value.strip())
        if parsed.scheme not in ("http", "https") or not parsed.hostname:
            raise ValueError("url must be an absolute http(s) URL")
        if parsed.username is not None or parsed.password is not None:
            raise ValueError("url must not embed credentials")
        try:
            address = ipaddress.ip_address(parsed.hostname)
        except ValueError:
            return value
        if (
            address.is_loopback
            or address.is_private
            or address.is_link_local
            or address.is_multicast
            or address.is_reserved
            or address.is_unspecified
        ):
            raise ValueError("url must not target a non-public address")
        return value


class WebSearchToolInput(StrictContract):
    """Agent search input; page fetching remains a service-only operation."""

    query: BoundedQuery = Field(
        description=(
            "需要从公开网页搜索的简短关键词；用于新闻、公开趋势和外部资料，"
            "不要包含内部 ID、候选人隐私、凭据或简历原文。"
        ),
        examples=["AI Agent 招聘趋势", "机器学习工程师 技能要求"],
    )
    max_results: int = Field(
        default=8,
        ge=1,
        le=10,
        description="返回公开搜索结果的数量，默认 8，最多 10。",
    )


class WebSearchToolOutput(StrictContract):
    """Safe metadata projection; no raw HTML, cleaning output, or hidden notes."""

    results: tuple[WebSearchResult, ...] = Field(max_length=10)
    provider: BoundedProvider
    result_count: int = Field(ge=0)
    truncated: bool
    notice: BoundedNotice = None


class _UnboundWebSearchHandler:
    async def invoke(self, value, *, context):  # pragma: no cover - tripwire
        del value, context
        raise RuntimeError(
            "web.search@1 requires its server-owned WebSearchService binding"
        )


WEB_SEARCH_TOOL = RegisteredTool(
    spec=build_tool_spec(
        name="web.search",
        version="1",
        description=(
            "Search a configured read-only web metadata source for the current "
            "Workspace question. Returns bounded title/url/snippet/source "
            "projections and never fetches page bodies, never follows links, "
            "and never exposes private or unrelated Workspace content. The "
            "default data source is offline and reproducible."
        ),
        input_model=WebSearchToolInput,
        output_model=WebSearchToolOutput,
        required_permissions=(Permission.DATA_READ,),
        allowed_modes=(SupervisionMode.ASK_ME,),
        allowed_decision_sources=(),
        # Keep the executable tool contract aligned with the safety manifest:
        # web.search is an external network read and therefore R1.
        risk_level=RiskLevel.R1,
        impact_class="web_search_read",
        side_effect_kind=SideEffectKind.NONE,
        idempotency=IdempotencyStrategy.NONE,
        provider_idempotency_required=False,
        reconciliation=ReconciliationStrategy.NONE,
        concurrency=ToolConcurrency.PARALLEL_READ,
        timeout_seconds=10,
        max_calls_per_run=20,
        redaction_policy=RedactionPolicy.SAFE_PROJECTION_V1,
    ),
    handler=_UnboundWebSearchHandler(),
    risk_classifier=DeclaredRiskClassifier(),
)


class WebSearchHandler:
    def __init__(self, service: WebSearchService) -> None:
        self._service = service

    async def invoke(
        self,
        value: WebSearchToolInput,
        *,
        context,
    ) -> WebSearchToolOutput:
        del context
        result = await self._service.search(
            value.query,
            max_results=value.max_results,
        )
        return WebSearchToolOutput(
            results=tuple(_to_agent_result(item) for item in result.results),
            provider=result.provider,
            result_count=len(result.results),
            truncated=result.truncated,
            notice=result.notice,
        )


def bind_web_search_tool(
    service: WebSearchService,
) -> RegisteredTool[WebSearchToolInput, WebSearchToolOutput]:
    """Bind the server-owned service while keeping the ToolSpec immutable."""

    return RegisteredTool(
        spec=WEB_SEARCH_TOOL.spec,
        handler=WebSearchHandler(service),
        risk_classifier=DeclaredRiskClassifier(),
    )


def _to_agent_result(value: SearchHit) -> WebSearchResult:
    return WebSearchResult(
        title=value.title,
        url=value.url,
        snippet=value.snippet,
        source=value.source,
        rank=value.rank,
    )


__all__ = [
    "WEB_SEARCH_TOOL",
    "WebSearchHandler",
    "WebSearchResult",
    "WebSearchToolInput",
    "WebSearchToolOutput",
    "bind_web_search_tool",
]
