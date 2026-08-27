from __future__ import annotations

import asyncio
from dataclasses import dataclass
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

from artifex.rag.graphrag.models import GraphRAGContext
from artifex.rag.graphrag.retriever import GraphRAGRetrievalResult
from artifex.rag.unified_retrieval import (
    EvidenceRetrieverAdapter,
    GraphRetrieverAdapter,
    RetrievalOrchestrator,
    RetrievalRequest,
    RetrievalResult,
    RetrieverType,
    RouteStatus,
    RuleQueryRouter,
    UnsupportedRetrieval,
)


def test_evidence_adapter_retrieves_candidate_pool_before_policy() -> None:
    hybrid = SimpleNamespace(
        search=AsyncMock(
            return_value=SimpleNamespace(candidates=[], degraded_mode=None)
        )
    )
    policy = SimpleNamespace(
        filter_candidates=lambda items, **_: items,
        apply=lambda items, **_: items,
    )
    settings = SimpleNamespace(
        evidence_sparse_top_k=20,
        evidence_dense_top_k=15,
        evidence_rerank_enabled=False,
        evidence_rerank_candidate_k=30,
    )
    adapter = EvidenceRetrieverAdapter(
        hybrid,
        policy,
        SimpleNamespace(),
        settings,
    )

    assert asyncio.run(adapter.retrieve(RetrievalRequest("RAG", "ws", top_k=5))) == []
    hybrid.search.assert_awaited_once_with(
        workspace_id="ws",
        query="RAG",
        top_k=20,
        version_id=None,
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
        return [
            RetrievalResult(
                result_id=self.retriever_type.value,
                retriever_type=self.retriever_type,
                title=self.retriever_type.value,
                content=request.query,
                rank=1,
                workspace_id=request.workspace_id,
                version_id=request.version_id,
            )
        ]


def test_orchestrator_runs_selected_routes_in_parallel() -> None:
    orchestrator = RetrievalOrchestrator(
        {
            RetrieverType.EVIDENCE: FakeRetriever(RetrieverType.EVIDENCE, delay=0.05),
            RetrieverType.GRAPH: FakeRetriever(RetrieverType.GRAPH, delay=0.05),
        }
    )
    result = asyncio.run(
        orchestrator.retrieve(RetrievalRequest("证据和关系", "ws_a", version_id="v1"))
    )
    assert result.route_status["evidence"] is RouteStatus.SUCCESS
    assert result.route_status["graph"] is RouteStatus.SUCCESS
    assert result.evidence_results[0].workspace_id == "ws_a"
    assert result.evidence_results[0].version_id == "v1"
    assert result.latency["total_ms"] < 100


def test_orchestrator_can_serialize_routes_that_share_request_sessions() -> None:
    events: list[str] = []

    class SharedSessionRetriever(FakeRetriever):
        async def retrieve(self, request: RetrievalRequest) -> list[RetrievalResult]:
            events.append(f"start:{self.retriever_type.value}")
            await asyncio.sleep(0)
            result = await super().retrieve(request)
            events.append(f"end:{self.retriever_type.value}")
            return result

    orchestrator = RetrievalOrchestrator(
        {
            RetrieverType.EVIDENCE: SharedSessionRetriever(RetrieverType.EVIDENCE),
            RetrieverType.GRAPH: SharedSessionRetriever(RetrieverType.GRAPH),
        },
        parallel_routes=False,
    )

    result = asyncio.run(
        orchestrator.retrieve(RetrievalRequest("证据和关系", "ws_a"))
    )

    assert result.degraded is False
    assert events == [
        "start:evidence",
        "end:evidence",
        "start:graph",
        "end:graph",
    ]


def test_orchestrator_keeps_partial_success() -> None:
    orchestrator = RetrievalOrchestrator(
        {
            RetrieverType.EVIDENCE: FakeRetriever(RetrieverType.EVIDENCE),
            RetrieverType.GRAPH: FakeRetriever(
                RetrieverType.GRAPH, failure=RuntimeError("graph down")
            ),
        }
    )
    result = asyncio.run(orchestrator.retrieve(RetrievalRequest("证据和关系", "ws_a")))
    assert result.route_status["evidence"] is RouteStatus.SUCCESS
    assert result.route_status["graph"] is RouteStatus.FAILED
    assert result.degraded is True
    assert result.evidence_results


def test_orchestrator_marks_unsupported_and_fails_when_all_routes_fail() -> None:
    orchestrator = RetrievalOrchestrator(
        {
            RetrieverType.SQL: FakeRetriever(
                RetrieverType.SQL, failure=UnsupportedRetrieval("not allowlisted")
            ),
        }
    )
    with pytest.raises(RuntimeError, match="all selected"):
        asyncio.run(orchestrator.retrieve(RetrievalRequest("多少", "ws_a")))


def test_graph_adapter_returns_context_without_answer_generation() -> None:
    class _GraphRetriever:
        def __init__(self) -> None:
            self.version_id = None

        async def local_search(self, workspace_id, query, *, version_id=None):
            self.version_id = version_id
            context = GraphRAGContext(
                direct_evidence=(
                    {
                        "evidence_id": "ev-1",
                        "text": "AI Agent Engineer requires RAG",
                        "source_url": "https://example.test/1",
                    },
                ),
                graph_entities=({"id": "skill-rag"},),
                graph_relationships=({"id": "rel-1"},),
                provenance=({"evidence_id": "ev-1"},),
            )
            return GraphRAGRetrievalResult(
                query,
                workspace_id,
                context.direct_evidence,
                answer=None,
                context=context,
                metadata={"mode": "retrieval_only", "completion_llm_used": False},
            )

    retriever = _GraphRetriever()
    result = asyncio.run(
        GraphRetrieverAdapter(retriever).retrieve(
            RetrievalRequest("RAG 关系", "ws-a", version_id="kver-1")
        )
    )

    assert len(result) == 1
    assert result[0].content == "AI Agent Engineer requires RAG"
    assert result[0].version_id == "kver-1"
    assert result[0].provenance["evidence_ids"] == ("ev-1",)
    assert result[0].metadata["completion_llm_used"] is False
    assert result[0].metadata["relationship_count"] == 1
    assert retriever.version_id == "kver-1"
