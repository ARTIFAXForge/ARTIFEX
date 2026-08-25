import asyncio
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest
from sqlalchemy.dialects import postgresql

from artifex.api.routers.evidence import _retrieval_result
from artifex.api.schemas.evidence import EvidenceSearchRequest
from artifex.storage.qdrant.evidence import DenseEvidenceRetriever, _is_current
from artifex.storage.postgres.evidence_retrieval import EvidenceRetrievalRepository
from artifex.rag.hybrid_retrieval import HybridEvidenceRetriever, HybridEvidenceUnavailable


def test_search_request_defaults_and_bounds() -> None:
    request = EvidenceSearchRequest(workspace_id="ws_default", query="RAG")

    assert request.top_k == 20
    assert request.retrieval_mode == "hybrid"
    assert EvidenceSearchRequest(workspace_id="ws_default", query="RAG", mode="dense").retrieval_mode == "dense"
    with pytest.raises(ValueError):
        EvidenceSearchRequest(workspace_id="ws_default", query="RAG", top_k=101)


def test_retrieval_result_preserves_provenance_and_confidence() -> None:
    row = SimpleNamespace(
        evidence=SimpleNamespace(
            evidence_id="kev_1",
            entity_id="kent_1",
            relation_id=None,
            version_id="kver_1",
            evidence_text="RAG evidence",
            source_url="https://example.test/job",
            created_at=None,
        ),
        document=SimpleNamespace(document_id="kdoc_1", published_at=None),
        source=SimpleNamespace(source_id="src_1", source_type="career_site"),
        version=SimpleNamespace(quality_score=0.7),
        entity=SimpleNamespace(confidence=0.91),
        relation=None,
    )

    result = _retrieval_result(row)

    assert result.evidence_id == "kev_1"
    assert result.knowledge_id == "kdoc_1"
    assert result.entity_id == "kent_1"
    assert result.source.source_id == "src_1"
    assert result.confidence == 0.91


def test_repository_search_applies_workspace_status_and_lexical_filters() -> None:
    async def exercise() -> None:
        session = AsyncMock()
        session.execute = AsyncMock(return_value=SimpleNamespace(all=lambda: []))
        repository = EvidenceRetrievalRepository(session)

        await repository.search(workspace_id="ws_a", query="中文 RAG", top_k=20)

        statement = session.execute.await_args.args[0]
        sql = str(statement.compile(dialect=postgresql.dialect()))
        assert "dynamic_knowledge_entity_evidence.workspace_id" in sql
        assert "dynamic_knowledge_versions.status" in sql
        assert "dynamic_knowledge_documents.status" in sql
        assert "dynamic_knowledge_entity_evidence.search_vector" in sql
        assert "ILIKE" in sql
        assert "LIMIT" in sql

    asyncio.run(exercise())


def test_hybrid_retriever_fuses_and_deduplicates_by_evidence_id() -> None:
    async def exercise() -> None:
        sparse_a = SimpleNamespace(evidence_id="ev_a")
        sparse_b = SimpleNamespace(evidence_id="ev_b")
        dense_a = SimpleNamespace(row=SimpleNamespace(evidence_id="ev_a"), dense_score=0.9, dense_rank=1)
        dense_c = SimpleNamespace(row=SimpleNamespace(evidence_id="ev_c"), dense_score=0.8, dense_rank=2)
        repository = SimpleNamespace(
            search=AsyncMock(return_value=[sparse_a, sparse_b]),
            get_many=AsyncMock(return_value={"ev_a": sparse_a, "ev_b": sparse_b, "ev_c": dense_c.row}),
        )
        dense = SimpleNamespace(search=AsyncMock(return_value=[dense_a, dense_c]))
        result = await HybridEvidenceRetriever(repository, dense, rrf_k=60).search(
            workspace_id="ws_a", query="RAG", top_k=10
        )

        assert [item.evidence_id for item in result.candidates] == ["ev_a", "ev_c", "ev_b"]
        assert result.overlap_count == 1
        assert result.candidates[0].sparse_rank == 1
        assert result.candidates[0].dense_rank == 1
        repository.get_many.assert_awaited_once_with(workspace_id="ws_a", evidence_ids=["ev_a", "ev_b", "ev_c"])

    asyncio.run(exercise())


def test_hybrid_retriever_falls_back_to_sparse_when_dense_fails() -> None:
    async def exercise() -> None:
        row = SimpleNamespace(evidence_id="ev_sparse")
        repository = SimpleNamespace(
            search=AsyncMock(return_value=[row]),
            get_many=AsyncMock(return_value={"ev_sparse": row}),
        )
        dense = SimpleNamespace(search=AsyncMock(side_effect=RuntimeError("qdrant down")))
        result = await HybridEvidenceRetriever(repository, dense).search(
            workspace_id="ws_a", query="RAG", top_k=5
        )
        assert result.degraded_mode == "sparse_only"
        assert [item.evidence_id for item in result.candidates] == ["ev_sparse"]

    asyncio.run(exercise())


def test_hybrid_retriever_reports_when_both_branches_fail() -> None:
    async def exercise() -> None:
        repository = SimpleNamespace(search=AsyncMock(side_effect=RuntimeError("postgres down")))
        dense = SimpleNamespace(search=AsyncMock(side_effect=RuntimeError("qdrant down")))
        with pytest.raises(HybridEvidenceUnavailable):
            await HybridEvidenceRetriever(repository, dense).search(
                workspace_id="ws_a", query="RAG", top_k=5
            )

    asyncio.run(exercise())


def test_qdrant_projection_identity_is_incremental_and_hash_sensitive() -> None:
    row = SimpleNamespace(evidence_id="kev_1", version_id="kver_1", content_hash="hash-1")
    payload = {
        "evidence_id": "kev_1",
        "version_id": "kver_1",
        "content_hash": "hash-1",
        "embedding_model": "text-embedding-v4",
        "embedding_version": "phase2-qdrant-v1",
        "status": "active",
    }
    assert _is_current(payload, row, "text-embedding-v4")
    assert not _is_current({**payload, "content_hash": "hash-2"}, row, "text-embedding-v4")


def test_dense_retriever_uses_qdrant_filter_and_postgres_hydration() -> None:
    async def exercise() -> None:
        qdrant = SimpleNamespace(
            query_points=AsyncMock(
                return_value=SimpleNamespace(
                    points=[SimpleNamespace(payload={"evidence_id": "kev_1"}, score=0.88)]
                )
            )
        )
        repository = SimpleNamespace(
            get_many=AsyncMock(return_value={"kev_1": "hydrated-row"})
        )
        manager = SimpleNamespace(client=qdrant)
        provider = SimpleNamespace(embed=AsyncMock(return_value=[[0.1, 0.2]]))
        retriever = DenseEvidenceRetriever(repository, manager, provider, model="text-embedding-v4", dimension=2)

        result = await retriever.search(workspace_id="ws_a", query="semantic", top_k=5)

        assert result[0].row == "hydrated-row"
        assert result[0].dense_score == 0.88
        call = qdrant.query_points.await_args.kwargs
        assert call["collection_name"] == "artifex_evidence"
        assert call["query_filter"].must[0].key == "workspace_id"
        repository.get_many.assert_awaited_once_with(workspace_id="ws_a", evidence_ids=["kev_1"])

    asyncio.run(exercise())
