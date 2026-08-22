"""Agent Tool 包装``网络检索``能力：只读、默认离线、结果不落库。

``web.search@1`` 是 R0 只读 Tool：仅向配置的数据源发起一次元数据检索，返回有界的
``title/url/snippet/source`` 投影，绝不下发页正文、不跟随链接抓取内容、不暴露
Workspace 私有数据，也不会把检索结果落库（它只作为 Agent 单次调用的一次性观测进入
既有 run 事件流，可随聊天回放，但不会单独持久化到业务表）。

数据通道采用可插拔 Provider 接口：

- ``offline``（默认）：确定性离线数据源，无网络、无外部密钥，输入决定输出，
  便于单元测试、演示与竞赛评审离线复现；
- ``duckduckgo``（可选实时源）：带 SSRF 防护的外网检索——仅允许 http/https，
  解析一次并拒绝私网/环回/链路本地/组播/保留地址（含 ``::1``、``fc00::/7``），
  禁止跟随 30x 重定向。

本模块只负责 agent 契约、安全边界与 Provider 抽象；真正的搜索行为在 Provider 内。
"""

from __future__ import annotations

import asyncio
import html as _html
import ipaddress
import re
import socket
import unicodedata
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Annotated, Protocol
from urllib.parse import urlencode, urlsplit

import httpx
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
from artifex.core.settings import Settings
from artifex.identity.permissions import Permission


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

_DUPLICATE_HREF = re.compile(r'class="result__a"\s+href="([^"]+)"[^>]*>(.*?)</a>', re.S)
_DUCKDUCKGO_REDIRECT_PARAM = "uddg="


class WebSearchResult(StrictContract):
    """单条有界安全投影；原始页正文、抓取缓存与内部备注永不下发。"""

    title: BoundedTitle
    url: BoundedUrl
    snippet: BoundedSnippet
    source: BoundedSource
    rank: int = Field(ge=1)

    @field_validator("url")
    @classmethod
    def _reject_non_public_http_url(cls, value: str) -> str:
        parsed = urlsplit(value.strip())
        if parsed.scheme not in ("http", "https") or not parsed.hostname:
            raise ValueError("url must be an absolute http(s) URL")
        if parsed.username is not None or parsed.password is not None:
            raise ValueError("url must not embed credentials")
        return value


class WebSearchToolInput(StrictContract):
    """检索输入本身有界：短查询 + 服务端封顶结果数。"""

    query: BoundedQuery
    max_results: int = Field(default=8, ge=1, le=10)


class WebSearchToolOutput(StrictContract):
    """只读安全投影；原始证据、抓取缓存与内部备注不属于返回契约。"""

    results: tuple[WebSearchResult, ...] = Field(max_length=10)
    provider: BoundedProvider
    result_count: int = Field(ge=0)
    truncated: bool
    notice: BoundedNotice = None


@dataclass(frozen=True, slots=True)
class WebSearchProviderOutput:
    """Provider 的确定性返回：结果 + 是否因上限截断 + 可选的面向用户的提示。"""

    results: tuple[WebSearchResult, ...]
    truncated: bool = False
    notice: str | None = None


class WebSearchProvider(Protocol):
    """可插拔数据通道：未来接入新搜索源只需实现本协议。"""

    name: str

    async def search(
        self,
        *,
        query: str,
        max_results: int,
    ) -> WebSearchProviderOutput:
        """返回元数据投影；实现必须保持有界、无副作用、不落库。"""
        ...


class OfflineWebSearchProvider:
    """确定性离线数据源：不触网、不读密钥，输入决定输出。

    命中内置语料时原样返回；未命中时返回基于查询生成的确定性占位投影，来源统一
    标记为 ``offline``，并附带说明当前为离线数据源、未返回真实外部链接。
    """

    name = "offline"

    def __init__(
        self,
        corpus: Mapping[str, tuple[WebSearchResult, ...]] | None = None,
    ) -> None:
        self._corpus = dict(corpus or {})

    async def search(
        self,
        *,
        query: str,
        max_results: int,
    ) -> WebSearchProviderOutput:
        normalized = _normalize_key(query)
        hits = self._corpus.get(normalized, ())
        if not hits:
            echo = _offline_placeholder(query, max_results=max_results)
            return WebSearchProviderOutput(
                results=echo,
                truncated=False,
                notice="离线数据源：返回基于查询的占位元数据，未接入真实外部搜索",
            )
        bounded = hits[:max_results]
        return WebSearchProviderOutput(
            results=bounded,
            truncated=len(hits) > max_results,
            notice=None,
        )


class SSRFBlockedError(RuntimeError):
    """分辨率命中私网/环回/链路本地/组播/保留地址，拒绝发起请求（fail-closed）。"""


def _is_blocked_address(ip: ipaddress._BaseAddress) -> bool:
    return bool(
        ip.is_loopback
        or ip.is_private
        or ip.is_link_local
        or ip.is_multicast
        or ip.is_reserved
        or ip.is_unspecified
    )


def resolve_all_public_ips(host: str) -> tuple[ipaddress.IPv4Address | ipaddress.IPv6Address, ...]:
    """解析一次并校验：任一 A/AAAA 命中受限段即整体拒绝，防止 DNS rebinding。

    返回去重后的公网 IP 列表。调用方在发起网络请求前必须通过本校验（fail-closed）。
    """
    try:
        infos = socket.getaddrinfo(
            host,
            None,
            family=socket.AF_UNSPEC,
            type=socket.SOCK_STREAM,
            flags=socket.AI_ADDRCONFIG,
        )
    except OSError as error:
        raise SSRFBlockedError(f"host resolution failed: {host}") from error
    seen: list[ipaddress.IPv4Address | ipaddress.IPv6Address] = []
    seen_text: set[str] = set()
    for info in infos:
        raw = info[4][0]
        try:
            address = ipaddress.ip_address(raw)
        except ValueError as error:
            raise SSRFBlockedError(f"host resolved to non-address: {raw}") from error
        if _is_blocked_address(address):
            raise SSRFBlockedError(f"host resolves to a blocked address: {address}")
        if raw not in seen_text:
            seen_text.add(raw)
            seen.append(address)
    if not seen:
        raise SSRFBlockedError("host resolved to no public address")
    return tuple(seen)


async def _validate_public_host(host: str) -> None:
    """在线程池中解析 DNS，避免阻塞事件循环。"""
    await asyncio.to_thread(resolve_all_public_ips, host)


class DuckDuckGoWebSearchProvider:
    """可选的实时检索源（DDG HTML lite），显式开启后才有外网访问。

    安全边界：仅允许 http/https；请求前解析一次并拒绝受限地址；禁止跟随重定向
    （任 rredirect 一律按失败处理，绝不携带到内网/云元数据）。``fetch`` 与
    ``resolver`` 可注入以便单测离线验证，不改动真实行为。
    """

    name = "duckduckgo"
    _ENDPOINT_PATH = "html/"

    def __init__(
        self,
        *,
        base_url: str,
        timeout_seconds: float = 8.0,
        fetch: object | None = None,
        resolver: object | None = None,
    ) -> None:
        if not base_url.startswith("https://"):
            raise ValueError("duckduckgo base_url must be https")
        self._base_url = base_url.rstrip("/")
        self._timeout_seconds = timeout_seconds
        self._fetch = fetch or self._default_fetch
        self._resolver = resolver or _validate_public_host

    async def search(
        self,
        *,
        query: str,
        max_results: int,
    ) -> WebSearchProviderOutput:
        host = urlsplit(self._base_url).hostname
        if not host:
            return WebSearchProviderOutput(results=(), notice="数据源地址无效")
        try:
            await self._resolver(host)
        except SSRFBlockedError:
            return WebSearchProviderOutput(
                results=(),
                notice="数据源地址被 SSRF 防护拦截，已拒绝检索（fail-closed）",
            )
        url = f"{self._base_url}/{self._ENDPOINT_PATH}?{urlencode({'q': query})}"
        try:
            response = await self._fetch(url, timeout=self._timeout_seconds)
        except Exception:
            return WebSearchProviderOutput(
                results=(),
                notice="实时搜索不可用，请确认网络或改回离线数据源",
            )
        if response.status_code != 200:
            return WebSearchProviderOutput(
                results=(),
                notice=f"实时搜索返回非 200（status={response.status_code}）",
            )
        results = _parse_duckduckgo_lite(response.text, max_results=max_results)
        return WebSearchProviderOutput(results=results, truncated=False)

    async def _default_fetch(self, url: str, *, timeout: float) -> httpx.Response:
        # follow_redirects=False：30x 一律视为失败，避免重定向携带到内部地址。
        async with httpx.AsyncClient(
            timeout=timeout,
            follow_redirects=False,
            max_redirects=0,
        ) as client:
            return await client.get(url)


def _parse_duckduckgo_lite(
    body: str,
    *,
    max_results: int,
) -> tuple[WebSearchResult, ...]:
    results: list[WebSearchResult] = []
    for rank, match in enumerate(_DUPLICATE_HREF.finditer(body), start=1):
        raw_href, raw_title = match.groups()
        url = _unredirect_href(_html.unescape(raw_href.strip()))
        title = _collapse(_html.unescape(raw_title))
        if not url or not title:
            continue
        try:
            results.append(
                WebSearchResult(
                    title=title[:300],
                    url=url,
                    snippet=_collapse(_snippet_after(body, match.end())),
                    source=urlsplit(url).hostname or "web",
                    rank=rank,
                )
            )
        except (ValueError, TypeError):
            continue
        if len(results) >= max_results:
            break
    return tuple(results)


def _snippet_after(body: str, pos: int) -> str:
    marker = body.find('class="result__snippet"', pos)
    if marker == -1:
        return "未获取摘要"
    end = body.find("<", marker)
    if end == -1:
        return "未获取摘要"
    return _html.unescape(body[marker:end].split(">", 1)[-1]).strip() or "未获取摘要"


def _unredirect_href(href: str) -> str:
    if href.startswith("//"):
        href = "https:" + href
    parsed = urlsplit(href)
    if parsed.hostname and parsed.hostname.endswith("duckduckgo.com"):
        query = parsed.query
        marker = query.find(_DUCKDUCKGO_REDIRECT_PARAM)
        if marker != -1:
            remainder = query[marker + len(_DUCKDUCKGO_REDIRECT_PARAM) :]
            encoded = remainder.split("&", 1)[0]
            return _html.unescape(encoded)
    return href


def _normalize_key(value: str) -> str:
    return " ".join(unicodedata.normalize("NFKC", value).lower().split())


def _offline_placeholder(
    query: str,
    *,
    max_results: int,
) -> tuple[WebSearchResult, ...]:
    return tuple(
        WebSearchResult(
            title=f"离线检索：{query}",
            snippet=(
                "离线数据源占位结果：未接入真实外部搜索，结果仅用于展示投影结构。"
            ),
            url=f"https://example.com/search?{urlencode({'q': query})}",
            source="offline",
            rank=index,
        )
        for index in range(1, max_results + 1)
    )


def _collapse(value: str) -> str:
    return " ".join(value.split())


class _UnboundWebSearchHandler:
    async def invoke(self, value, *, context):  # pragma: no cover - tripwire
        del value, context
        raise RuntimeError(
            "web.search@1 requires its server-owned data-provider binding"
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
        risk_level=RiskLevel.R0,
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
    def __init__(self, provider: WebSearchProvider) -> None:
        self._provider = provider

    async def invoke(
        self,
        value: WebSearchToolInput,
        *,
        context,
    ) -> WebSearchToolOutput:
        del context
        result = await self._provider.search(
            query=value.query,
            max_results=value.max_results,
        )
        return WebSearchToolOutput(
            results=result.results,
            provider=self._provider.name,
            result_count=len(result.results),
            truncated=result.truncated,
            notice=result.notice,
        )


def bind_web_search_tool(
    provider: WebSearchProvider,
) -> RegisteredTool[WebSearchToolInput, WebSearchToolOutput]:
    """把服务端拥有的 Provider 绑定到冻结的 ToolSpec，返回可执行的 RegisteredTool。"""
    return RegisteredTool(
        spec=WEB_SEARCH_TOOL.spec,
        handler=WebSearchHandler(provider),
        risk_classifier=DeclaredRiskClassifier(),
    )


def build_web_search_provider(settings: Settings) -> WebSearchProvider:
    """依据配置装配 Provider：默认离线，显式开启 duckduckgo 才接实时源。"""
    if not settings.agent_websearch_enabled:
        return OfflineWebSearchProvider()
    if settings.agent_websearch_provider == "duckduckgo":
        return DuckDuckGoWebSearchProvider(
            base_url=settings.agent_websearch_duckduckgo_base_url,
            timeout_seconds=settings.agent_websearch_timeout_seconds,
        )
    return OfflineWebSearchProvider()


__all__ = [
    "DuckDuckGoWebSearchProvider",
    "OfflineWebSearchProvider",
    "SSRFBlockedError",
    "WEB_SEARCH_TOOL",
    "WebSearchHandler",
    "WebSearchProvider",
    "WebSearchProviderOutput",
    "WebSearchResult",
    "WebSearchToolInput",
    "WebSearchToolOutput",
    "bind_web_search_tool",
    "build_web_search_provider",
    "resolve_all_public_ips",
]