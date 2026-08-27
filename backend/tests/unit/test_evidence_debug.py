import asyncio
from types import SimpleNamespace

from fastapi import status

from artifex.api.routers.evidence import debug_evidence_search
from artifex.api.schemas.evidence import EvidenceDebugSearchRequest
from artifex.rag.telemetry import RetrievalTelemetry


def _candidate(evidence_id: str) -> SimpleNamespace:
    return SimpleNamespace(
        evidence_id=evidence_id,
        sparse_score=0.7,
        dense_score=0.8,
        rrf_score=0.03,
        rerank_score=None,
        policy_score=0.5,
    )


def test_debug_api_disabled_returns_not_found() -> None:
    async def exercise() -> None:
        response = await debug_evidence_search(
            EvidenceDebugSearchRequest(workspace_id="ws_a", query="RAG", top_k=5),
            SimpleNamespace(),
            SimpleNamespace(),
            SimpleNamespace(),
            SimpleNamespace(evidence_debug_api_enabled=False),
            RetrievalTelemetry(enabled=False),
            "ws_a",
        )
        assert response.status_code == status.HTTP_404_NOT_FOUND

    asyncio.run(exercise())


def test_debug_api_returns_rank_evolution_and_timings() -> None:
    async def exercise() -> None:
        candidates = [_candidate("kev_a"), _candidate("kev_b")]
        hybrid = SimpleNamespace(
            search=lambda **_: _async_value(
                SimpleNamespace(candidates=candidates, degraded_mode=None)
            )
        )
        policy = SimpleNamespace(
            filter_candidates=lambda items, **_: items,
            apply=lambda items, **_: items,
            settings=SimpleNamespace(enabled=True),
        )
        settings = SimpleNamespace(
            evidence_debug_api_enabled=True,
            evidence_rerank_enabled=False,
            evidence_rerank_candidate_k=20,
            evidence_sparse_top_k=20,
            evidence_dense_top_k=20,
        )
        response = await debug_evidence_search(
            EvidenceDebugSearchRequest(workspace_id="ws_a", query="RAG", top_k=5),
            hybrid,
            policy,
            SimpleNamespace(),
            settings,
            RetrievalTelemetry(enabled=False),
            "ws_a",
        )
        assert response["success"] is True
        assert response["data"]["trace_id"] is None
        assert response["data"]["timings"]["total_ms"] >= 0
        assert response["data"]["stages"]["rrf"][0]["evidence_id"] == "kev_a"

    asyncio.run(exercise())


async def _async_value(value: object) -> object:
    return value
