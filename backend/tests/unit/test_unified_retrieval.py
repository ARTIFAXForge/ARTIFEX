from __future__ import annotations

import asyncio
from dataclasses import dataclass

import pytest

from artifex.rag.unified_retrieval import (
    RetrievalOrchestrator,
    RetrievalRequest,
    RetrievalResult,
    RetrieverType,
    RouteStatus,
    RuleQueryRouter,
    UnsupportedRetrieval,
)


def test_rule_router_is_deterministic_and_supports_multi_route() -> None:
    router = RuleQueryRouter()
    assert router.route("有多少岗位要求 Python？").routes == (RetrieverType.SQL,)
    assert router.route("有哪些证据和相关技能关系？").routes == (
        RetrieverType.EVIDENCE,
        RetrieverType.GRAPH,
    )
    assert router.route("普通知识解释").routes == (RetrieverType.EVIDENCE,)


@dataclass
class FakeRetriever:
    retriever_type: RetrieverType
    delay: float = 0
    failure: Exception | None = None

    async def retrieve(self, request: RetrievalRequest) -> list[RetrievalResult]:
        await asyncio.sleep(self.delay)
        if self.failure:
            raise self.failure
        return [RetrievalResult(
            result_id=self.retriever_type.value,
            retriever_type=self.retriever_type,
            title=self.retriever_type.value,
            content=request.query,
            rank=1,
            workspace_id=request.workspace_id,
            version_id=request.version_id,
        )]


def test_orchestrator_runs_selected_routes_in_parallel() -> None:
    orchestrator = RetrievalOrchestrator({
        RetrieverType.EVIDENCE: FakeRetriever(RetrieverType.EVIDENCE, delay=0.05),
        RetrieverType.GRAPH: FakeRetriever(RetrieverType.GRAPH, delay=0.05),
    })
    result = asyncio.run(orchestrator.retrieve(RetrievalRequest("证据和关系", "ws_a", version_id="v1")))
    assert result.route_status["evidence"] is RouteStatus.SUCCESS
    assert result.route_status["graph"] is RouteStatus.SUCCESS
    assert result.evidence_results[0].workspace_id == "ws_a"
    assert result.evidence_results[0].version_id == "v1"
    assert result.latency["total_ms"] < 100


def test_orchestrator_keeps_partial_success() -> None:
    orchestrator = RetrievalOrchestrator({
        RetrieverType.EVIDENCE: FakeRetriever(RetrieverType.EVIDENCE),
        RetrieverType.GRAPH: FakeRetriever(RetrieverType.GRAPH, failure=RuntimeError("graph down")),
    })
    result = asyncio.run(orchestrator.retrieve(RetrievalRequest("证据和关系", "ws_a")))
    assert result.route_status["evidence"] is RouteStatus.SUCCESS
    assert result.route_status["graph"] is RouteStatus.FAILED
    assert result.degraded is True
    assert result.evidence_results


def test_orchestrator_marks_unsupported_and_fails_when_all_routes_fail() -> None:
    orchestrator = RetrievalOrchestrator({
        RetrieverType.SQL: FakeRetriever(RetrieverType.SQL, failure=UnsupportedRetrieval("not allowlisted")),
    })
    with pytest.raises(RuntimeError, match="all selected"):
        asyncio.run(orchestrator.retrieve(RetrievalRequest("多少", "ws_a")))
