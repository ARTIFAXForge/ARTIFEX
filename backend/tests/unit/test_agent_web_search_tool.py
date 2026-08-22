"""web.search@1 只读 Tool：契约冻结、R0 直接执行、离线确定性、SSRF 防护。"""

from __future__ import annotations

import asyncio
import socket
from types import SimpleNamespace

import pytest
from pydantic import ValidationError

from artifex.agent.contracts import (
    DecisionSource,
    IdempotencyStrategy,
    ObservationStatus,
    ProposedToolCall,
    ReconciliationStrategy,
    RiskLevel,
    SideEffectKind,
    SupervisionMode,
    ToolConcurrency,
    ToolExecutionContext,
    VersionedRef,
)
from artifex.agent.permissions import ToolAdmissionService
from artifex.agent.tools import ToolCallPipeline, ToolRegistry
from artifex.agent.tools.web_search import (
    DuckDuckGoWebSearchProvider,
    OfflineWebSearchProvider,
    SSRFBlockedError,
    WEB_SEARCH_TOOL,
    WebSearchResult,
    WebSearchToolInput,
    bind_web_search_tool,
    build_web_search_provider,
    resolve_all_public_ips,
)
from artifex.identity.permissions import Permission


def test_web_search_tool_freezes_r0_read_only_safe_contract() -> None:
    contract = WEB_SEARCH_TOOL.spec.contract

    assert (WEB_SEARCH_TOOL.spec.name, WEB_SEARCH_TOOL.spec.version) == (
        "web.search",
        "1",
    )
    assert contract.risk_level is RiskLevel.R0
    assert contract.side_effect_kind is SideEffectKind.NONE
    assert contract.idempotency is IdempotencyStrategy.NONE
    assert contract.reconciliation is ReconciliationStrategy.NONE
    assert contract.concurrency is ToolConcurrency.PARALLEL_READ
    assert contract.required_permissions == (Permission.DATA_READ,)
    assert contract.allowed_decision_sources == ()
    assert contract.side_effect_kind is SideEffectKind.NONE


def test_web_search_input_bounds_query_and_max_results() -> None:
    with pytest.raises(ValidationError):
        WebSearchToolInput()  # query 必填
    with pytest.raises(ValidationError, match="at least 2"):
        WebSearchToolInput(query="a")  # 短于 2
    with pytest.raises(ValidationError):
        WebSearchToolInput(query="ai", max_results=0)
    with pytest.raises(ValidationError):
        WebSearchToolInput(query="ai", max_results=11)


def test_web_search_result_url_must_be_public_http_and_credential_free() -> None:
    with pytest.raises(ValidationError, match="http"):
        WebSearchResult(
            title="t", url="ftp://example.com/f", snippet="s", source="x", rank=1
        )
    with pytest.raises(ValidationError, match="credentials"):
        WebSearchResult(
            title="t",
            url="https://user:pass@example.com/f",
            snippet="s",
            source="x",
            rank=1,
        )
    result = WebSearchResult(
        title="标题", url="https://example.com/a?q=1", snippet="摘要", source="x", rank=1
    )
    assert result.url.startswith("https://")


def test_offline_provider_is_deterministic_and_bounded() -> None:
    provider = OfflineWebSearchProvider()
    output = asyncio.run(
        provider.search(query="AI 工程师 市场", max_results=3)
    )
    assert provider.name == "offline"
    assert len(output.results) == 3
    assert output.results[0].rank == 1
    assert output.results[0].source == "offline"
    assert output.notice is not None  # 明确标注当前为离线数据源


def test_offline_provider_honors_corpus_and_truncation() -> None:
    canned = (
        WebSearchResult(
            title="辛词", url="https://example.net/a", snippet="s", source="canon", rank=1
        ),
        WebSearchResult(
            title="辛词二", url="https://example.net/b", snippet="s", source="canon", rank=2
        ),
    )
    provider = OfflineWebSearchProvider({"ai 工程师": canned})
    bounded = asyncio.run(provider.search(query="AI 工程师", max_results=1))
    assert bounded.truncated is True
    assert len(bounded.results) == 1
    assert bounded.results[0].rank == 1


def test_build_web_search_provider_selects_offline_by_default_and_duckduckgo(
) -> None:
    settings = _stub_settings(
        agent_websearch_enabled=True,
        agent_websearch_provider="offline",
    )
    assert isinstance(build_web_search_provider(settings), OfflineWebSearchProvider)

    settings = _stub_settings(
        agent_websearch_enabled=True,
        agent_websearch_provider="duckduckgo",
    )
    assert isinstance(
        build_web_search_provider(settings), DuckDuckGoWebSearchProvider
    )

    settings = _stub_settings(
        agent_websearch_enabled=False,
        agent_websearch_provider="duckduckgo",
    )
    assert isinstance(build_web_search_provider(settings), OfflineWebSearchProvider)


def test_web_search_executes_without_decision_and_returns_safe_projection() -> None:
    tool = bind_web_search_tool(OfflineWebSearchProvider())
    pipeline = ToolCallPipeline(
        ToolRegistry((tool,)),
        ToolAdmissionService(),
    )
    observation = asyncio.run(
        pipeline.execute(
            ProposedToolCall(
                call_id="call_web_1",
                tool_name="web.search",
                tool_version="1",
                arguments={"query": "新兴岗位 趋势", "max_results": 2},
            ),
            context=_context(),
        )
    )

    assert observation.status is ObservationStatus.SUCCEEDED
    assert observation.output is not None
    assert observation.output["provider"] == "offline"
    assert observation.output["result_count"] == 2
    assert observation.output["results"][0]["url"].startswith("https://")
    assert "evidence" not in str(observation.output).casefold()
    assert "note" not in str(observation.output).lower()


def test_web_search_denied_without_data_read_permission() -> None:
    tool = bind_web_search_tool(OfflineWebSearchProvider())
    pipeline = ToolCallPipeline(
        ToolRegistry((tool,)),
        ToolAdmissionService(),
    )
    observation = asyncio.run(
        pipeline.execute(
            ProposedToolCall(
                call_id="call_web_2",
                tool_name="web.search",
                tool_version="1",
                arguments={"query": "Python 就业"},
            ),
            context=_context(permissions=(Permission.AGENT_RUN,)),
        )
    )

    assert observation.status is ObservationStatus.DENIED
    assert observation.error_code == "TOOL_PERMISSION_MISSING"


def test_resolve_all_public_ips_rejects_blocked_and_accepts_public(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def fake_private(host, *args, **kwargs):
        return [(socket.AF_INET, socket.SOCK_STREAM, 0, "", ("127.0.0.1", 0))]

    monkeypatch.setattr("artifex.agent.tools.web_search.socket.getaddrinfo", fake_private)
    with pytest.raises(SSRFBlockedError, match="blocked"):
        resolve_all_public_ips("attacker.example")

    def fake_public(host, *args, **kwargs):
        return [
            (socket.AF_INET, socket.SOCK_STREAM, 0, "", ("93.184.216.34", 0)),
            (socket.AF_INET6, socket.SOCK_STREAM, 0, "", ("2606:2800:220:1::", 0)),
        ]

    monkeypatch.setattr("artifex.agent.tools.web_search.socket.getaddrinfo", fake_public)
    ips = resolve_all_public_ips("example.com")
    assert len(ips) == 2


def test_duckduckgo_provider_parses_and_fails_closed_without_network(
) -> None:
    provider = DuckDuckGoWebSearchProvider(
        base_url="https://html.duckduckgo.com/",
        resolver=_noop_resolver,
        fetch=_fake_fetch(_DUCKDUCKGO_LITE_BODY),
    )
    output = asyncio.run(provider.search(query="持久化 聊天记录", max_results=3))
    assert len(output.results) >= 1
    assert output.results[0].url.startswith("https://")

    failing = DuckDuckGoWebSearchProvider(
        base_url="https://html.duckduckgo.com/",
        resolver=_noop_resolver,
        fetch=_raise_fetch,
    )
    empty = asyncio.run(failing.search(query="不可用", max_results=3))
    assert empty.results == ()
    assert empty.notice is not None


_PROVIDER_DEFAULTS: dict[str, object] = {
    "agent_websearch_enabled": True,
    "agent_websearch_provider": "offline",
    "agent_websearch_timeout_seconds": 8.0,
    "agent_websearch_duckduckgo_base_url": "https://html.duckduckgo.com/",
}


def _stub_settings(**overrides: object) -> SimpleNamespace:
    values = dict(_PROVIDER_DEFAULTS)
    values.update(overrides)
    return SimpleNamespace(**values)


async def _noop_resolver(host: str) -> None:
    del host


def _fake_fetch(body: str):
    async def _fetch(url: str, *, timeout: float):
        class _Response:
            status_code = 200
            text = body

        return _Response()

    return _fetch


def _raise_fetch(url: str, *, timeout: float):
    async def _fetch(_url: str, *, _timeout: float) -> None:
        raise TimeoutError("offline sandbox")

    return _fetch(url, timeout=timeout)


def _context(
    *,
    permissions: tuple[Permission, ...] = (
        Permission.AGENT_RUN,
        Permission.DATA_READ,
    ),
) -> ToolExecutionContext:
    return ToolExecutionContext(
        run_id="run_web_1",
        authorization_snapshot_ref=VersionedRef(id="authz_1", revision=1),
        workspace_id="workspace_1",
        actor_id="user_1",
        purpose="检索公开市场信息",
        mode=SupervisionMode.ASK_ME,
        permissions=permissions,
        enabled_decision_sources=(DecisionSource.HUMAN,),
        maximum_tool_risk=RiskLevel.R2,
    )


_DUCKDUCKGO_LITE_BODY = """
<div class="result results_links results_links_deep web-result">
  <h2 class="result__title">
    <a rel="nofollow" class="result__a" href="https://example.com/a">持久化方案</a>
  </h2>
  <a class="result__snippet">把每条助手消息按序写入 JSONL，支持链式恢复。</a>
  <div class="result__url">example.com</div>
</div>
"""