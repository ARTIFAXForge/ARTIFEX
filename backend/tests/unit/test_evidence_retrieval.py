import asyncio
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest
from sqlalchemy.dialects import postgresql

from artifex.api.routers.evidence import _retrieval_result
from artifex.api.schemas.evidence import EvidenceSearchRequest
from artifex.storage.qdrant.evidence import (
    DenseEvidenceRetriever,
    EvidenceVectorProjectionBuilder,
    _ProjectionInput,
    _is_current,
)
from artifex.storage.postgres.evidence_retrieval import EvidenceRetrievalRepository
from artifex.rag.hybrid_retrieval import (
    HybridEvidenceRetriever,
    HybridEvidenceUnavailable,
)


def test_search_request_defaults_and_bounds() -> None:
    request = EvidenceSearchRequest(workspace_id="ws_default", query="RAG")

    assert request.top_k == 20
    assert request.retrieval_mode == "hybrid"
    assert (
        EvidenceSearchRequest(
            workspace_id="ws_default", query="RAG", mode="dense"
        ).retrieval_mode
        == "dense"
    )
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


def test_repository_validates_graph_ids_against_current_authoritative_rows() -> None:
    async def exercise() -> None:
        session = AsyncMock()
        session.scalars = AsyncMock(
            return_value=SimpleNamespace(all=lambda: ["kent_current"])
        )
        session.execute = AsyncMock(
            return_value=SimpleNamespace(
                all=lambda: [("krel_current", "kent_current", "kent_relation_only")]
            )
        )
        repository = EvidenceRetrievalRepository(session)

        validation = await repository.validate_graph_ids(
            workspace_id="ws_a",
            entity_ids=["kent_current", "kent_relation_only", "kent_stale"],
            relation_ids=["krel_current", "krel_stale"],
        )

        assert validation.entity_ids == frozenset(
            {"kent_current", "kent_relation_only"}
        )
        assert validation.relation_ids == frozenset({"krel_current"})
        entity_statement = session.scalars.await_args.args[0]
        entity_sql = str(entity_statement.compile(dialect=postgresql.dialect()))
        assert "dynamic_knowledge_entity_evidence" in entity_sql
        assert "dynamic_knowledge_versions.status" in entity_sql
        assert "dynamic_knowledge_documents.status" in entity_sql
        assert "knowledge_sources.status" in entity_sql
        relation_statement = session.execute.await_args.args[0]
        sql = str(relation_statement.compile(dialect=postgresql.dialect()))
        assert "dynamic_knowledge_relations.valid_to IS NULL" in sql
        assert "dynamic_knowledge_versions.status" in sql
        assert "knowledge_sources.status" in sql
        assert "dynamic_knowledge_entities_1.status" in sql
        assert "dynamic_knowledge_entities_2.status" in sql

    asyncio.run(exercise())


def test_hybrid_retriever_fuses_and_deduplicates_by_evidence_id() -> None:
    async def exercise() -> None:
        sparse_a = SimpleNamespace(evidence_id="ev_a")
        sparse_b = SimpleNamespace(evidence_id="ev_b")
        dense_a = SimpleNamespace(
            row=SimpleNamespace(evidence_id="ev_a"), dense_score=0.9, dense_rank=1
        )
        dense_c = SimpleNamespace(
            row=SimpleNamespace(evidence_id="ev_c"), dense_score=0.8, dense_rank=2
        )
        repository = SimpleNamespace(
            search=AsyncMock(return_value=[sparse_a, sparse_b]),
        )
        dense = SimpleNamespace(search=AsyncMock(return_value=[dense_a, dense_c]))
        result = await HybridEvidenceRetriever(
            repository,
            dense,
            rrf_k=60,
            sparse_weight=1,
            dense_weight=1,
            sparse_anchor_k=0,
        ).search(workspace_id="ws_a", query="RAG", top_k=10)

        assert [item.evidence_id for item in result.candidates] == [
            "ev_a",
            "ev_c",
            "ev_b",
        ]
        assert result.overlap_count == 1
        assert result.candidates[0].sparse_rank == 1
        assert result.candidates[0].dense_rank == 1

    asyncio.run(exercise())


def test_hybrid_retriever_releases_both_sparse_and_dense_read_transactions() -> None:
    async def exercise() -> None:
        row = SimpleNamespace(evidence_id="ev_a")
        repository = SimpleNamespace(
            search=AsyncMock(return_value=[row]),
            release_read_transaction=AsyncMock(),
        )
        dense = SimpleNamespace(
            search=AsyncMock(
                return_value=[
                    SimpleNamespace(row=row, dense_rank=1, dense_score=0.9)
                ]
            )
        )

        await HybridEvidenceRetriever(repository, dense).search(
            workspace_id="ws_a",
            query="RAG",
            top_k=5,
        )

        assert repository.release_read_transaction.await_count == 2

    asyncio.run(exercise())


def test_hybrid_retriever_weights_sparse_as_authoritative_anchor() -> None:
    async def exercise() -> None:
        sparse_first = SimpleNamespace(evidence_id="ev_sparse")
        dense_first = SimpleNamespace(evidence_id="ev_dense")
        repository = SimpleNamespace(
            search=AsyncMock(return_value=[sparse_first]),
        )
        dense = SimpleNamespace(
            search=AsyncMock(
                return_value=[
                    SimpleNamespace(
                        row=dense_first,
                        dense_rank=1,
                        dense_score=0.9,
                    )
                ]
            )
        )

        result = await HybridEvidenceRetriever(
            repository,
            dense,
            sparse_weight=3,
            dense_weight=1,
        ).search(workspace_id="ws_a", query="RAG", top_k=2)

        assert [item.evidence_id for item in result.candidates] == [
            "ev_sparse",
            "ev_dense",
        ]

    asyncio.run(exercise())


def test_hybrid_retriever_preserves_configured_sparse_prefix() -> None:
    async def exercise() -> None:
        sparse_a = SimpleNamespace(evidence_id="ev_a")
        sparse_b = SimpleNamespace(evidence_id="ev_b")
        repository = SimpleNamespace(
            search=AsyncMock(return_value=[sparse_a, sparse_b]),
        )
        dense = SimpleNamespace(
            search=AsyncMock(
                return_value=[
                    SimpleNamespace(row=sparse_b, dense_rank=1, dense_score=0.99)
                ]
            )
        )

        result = await HybridEvidenceRetriever(
            repository,
            dense,
            sparse_weight=1,
            dense_weight=100,
            sparse_anchor_k=2,
        ).search(workspace_id="ws_a", query="RAG", top_k=2)

        assert [item.evidence_id for item in result.candidates] == ["ev_a", "ev_b"]

    asyncio.run(exercise())


def test_hybrid_retriever_falls_back_to_sparse_when_dense_fails() -> None:
    async def exercise() -> None:
        row = SimpleNamespace(evidence_id="ev_sparse")
        repository = SimpleNamespace(
            search=AsyncMock(return_value=[row]),
        )
        dense = SimpleNamespace(
            search=AsyncMock(side_effect=RuntimeError("qdrant down"))
        )
        result = await HybridEvidenceRetriever(repository, dense).search(
            workspace_id="ws_a", query="RAG", top_k=5
        )
        assert result.degraded_mode == "sparse_only"
        assert [item.evidence_id for item in result.candidates] == ["ev_sparse"]

    asyncio.run(exercise())


def test_hybrid_retriever_reports_when_both_branches_fail() -> None:
    async def exercise() -> None:
        repository = SimpleNamespace(
            search=AsyncMock(side_effect=RuntimeError("postgres down"))
        )
        dense = SimpleNamespace(
            search=AsyncMock(side_effect=RuntimeError("qdrant down"))
        )
        with pytest.raises(HybridEvidenceUnavailable):
            await HybridEvidenceRetriever(repository, dense).search(
                workspace_id="ws_a", query="RAG", top_k=5
            )

    asyncio.run(exercise())


def test_qdrant_projection_identity_is_incremental_and_hash_sensitive() -> None:
    row = SimpleNamespace(
        evidence_id="kev_1", version_id="kver_1", content_hash="hash-1"
    )
    payload = {
        "evidence_id": "kev_1",
        "version_id": "kver_1",
        "content_hash": "hash-1",
        "embedding_model": "text-embedding-v4",
        "embedding_version": "phase2-qdrant-v1",
        "status": "active",
    }
    assert _is_current(payload, row, "text-embedding-v4")
    assert not _is_current(
        {**payload, "content_hash": "hash-2"}, row, "text-embedding-v4"
    )


def test_dense_retriever_uses_qdrant_filter_and_postgres_hydration() -> None:
    async def exercise() -> None:
        qdrant = SimpleNamespace(
            query_points=AsyncMock(
                return_value=SimpleNamespace(
                    points=[
                        SimpleNamespace(payload={"evidence_id": "kev_1"}, score=0.88)
                    ]
                )
            )
        )
        repository = SimpleNamespace(
            get_many=AsyncMock(return_value={"kev_1": "hydrated-row"})
        )
        manager = SimpleNamespace(client=qdrant)
        provider = SimpleNamespace(embed=AsyncMock(return_value=[[0.1, 0.2]]))
        retriever = DenseEvidenceRetriever(
            repository,
            manager,
            provider,
            model="text-embedding-v4",
            dimension=2,
            collection_name="artifex_evidence_local",
        )

        result = await retriever.search(workspace_id="ws_a", query="semantic", top_k=5)

        assert result[0].row == "hydrated-row"
        assert result[0].dense_score == 0.88
        call = qdrant.query_points.await_args.kwargs
        assert call["collection_name"] == "artifex_evidence_local"
        assert call["query_filter"].must[0].key == "workspace_id"
        repository.get_many.assert_awaited_once_with(
            workspace_id="ws_a", evidence_ids=["kev_1"]
        )

    asyncio.run(exercise())


def test_document_projection_upserts_current_rows_before_deleting_stale_points() -> (
    None
):
    async def exercise() -> None:
        old_point = SimpleNamespace(
            id="old-point-id",
            payload={"evidence_id": "kev_old"},
        )
        client = SimpleNamespace(
            retrieve=AsyncMock(side_effect=[[old_point], []]),
            upsert=AsyncMock(),
            delete=AsyncMock(),
        )
        provider = SimpleNamespace(embed=AsyncMock(return_value=[[0.1, 0.2]]))
        builder = EvidenceVectorProjectionBuilder(
            AsyncMock(),
            SimpleNamespace(client=client),
            provider,
            model="embedding-v1",
            dimension=2,
        )
        builder._manager.ensure_collection = AsyncMock()
        builder._load_eligible = AsyncMock(
            return_value=[
                _ProjectionInput("kev_new", "kver_2", "hash-new", "search text")
            ]
        )
        builder._load_document_evidence_ids = AsyncMock(
            return_value=["kev_old", "kev_new"]
        )

        report = await builder.project_document(
            workspace_id="ws_a",
            document_id="kdoc_1",
        )

        assert report.upserted == 1
        assert report.deleted == 1
        assert report.failed == 0
        client.upsert.assert_awaited_once()
        delete_selector = client.delete.await_args.kwargs["points_selector"]
        assert delete_selector.points == ["old-point-id"]

    asyncio.run(exercise())


def test_document_projection_keeps_previous_points_when_embedding_fails() -> None:
    async def exercise() -> None:
        old_point = SimpleNamespace(
            id="old-point-id",
            payload={"evidence_id": "kev_old"},
        )
        client = SimpleNamespace(
            retrieve=AsyncMock(side_effect=[[old_point], []]),
            upsert=AsyncMock(),
            delete=AsyncMock(),
        )
        provider = SimpleNamespace(
            embed=AsyncMock(side_effect=RuntimeError("embedding unavailable"))
        )
        builder = EvidenceVectorProjectionBuilder(
            AsyncMock(),
            SimpleNamespace(client=client),
            provider,
            model="embedding-v1",
            dimension=2,
        )
        builder._manager.ensure_collection = AsyncMock()
        builder._load_eligible = AsyncMock(
            return_value=[
                _ProjectionInput("kev_new", "kver_2", "hash-new", "search text")
            ]
        )
        builder._load_document_evidence_ids = AsyncMock(
            return_value=["kev_old", "kev_new"]
        )

        report = await builder.project_document(
            workspace_id="ws_a",
            document_id="kdoc_1",
        )

        assert report.failed == 1
        assert report.deleted == 0
        client.upsert.assert_not_awaited()
        client.delete.assert_not_awaited()

    asyncio.run(exercise())
