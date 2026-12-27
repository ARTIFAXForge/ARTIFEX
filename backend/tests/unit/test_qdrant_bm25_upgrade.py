from __future__ import annotations

import asyncio
from types import SimpleNamespace
from unittest.mock import AsyncMock

from qdrant_client.http import models as qdrant_models

from artifex.storage.qdrant.catalog import (
    CATALOG_BM25_MODEL,
    CATALOG_BM25_VECTOR_NAME,
    CATALOG_DENSE_VECTOR_NAME,
    CatalogCorpus,
    CatalogDocument,
    CatalogSemanticIndex,
)
from artifex.storage.qdrant.evidence import (
    BM25_MODEL_NAME,
    DENSE_VECTOR_NAME,
    SPARSE_BM25_VECTOR_NAME,
    EvidenceQdrantIndexManager,
    SparseBm25EvidenceRetriever,
)


class _DummyEmbeddingProvider:
    async def embed(self, texts):
        return [[0.1, 0.2, 0.3, 0.4] for _ in texts]


def test_evidence_collection_configures_named_dense_and_sparse_bm25_idf() -> None:
    client = SimpleNamespace()
    client.collection_exists = AsyncMock(return_value=False)
    client.create_collection = AsyncMock()
    client.get_collection = AsyncMock(
        return_value=SimpleNamespace(
            config=SimpleNamespace(
                params=SimpleNamespace(
                    vectors={
                        DENSE_VECTOR_NAME: qdrant_models.VectorParams(
                            size=4, distance=qdrant_models.Distance.COSINE
                        )
                    },
                    sparse_vectors={
                        SPARSE_BM25_VECTOR_NAME: qdrant_models.SparseVectorParams(
                            modifier=qdrant_models.Modifier.IDF
                        )
                    },
                )
            )
        )
    )
    client.create_payload_index = AsyncMock()
    manager = SimpleNamespace(client=client)

    idx = EvidenceQdrantIndexManager(manager, dimension=4, collection_name="test_ev")
    asyncio.run(idx.ensure_collection())

    client.create_collection.assert_awaited_once()
    kwargs = client.create_collection.await_args.kwargs
    assert DENSE_VECTOR_NAME in kwargs["vectors_config"]
    assert SPARSE_BM25_VECTOR_NAME in kwargs["sparse_vectors_config"]
    assert (
        kwargs["sparse_vectors_config"][SPARSE_BM25_VECTOR_NAME].modifier
        == qdrant_models.Modifier.IDF
    )


def test_sparse_bm25_evidence_retriever_uses_qdrant_bm25_document() -> None:
    client = SimpleNamespace()
    client.query_points = AsyncMock(
        return_value=SimpleNamespace(
            points=[
                SimpleNamespace(
                    score=4.25,
                    payload={"evidence_id": "ev_001"},
                )
            ]
        )
    )
    fake_row = SimpleNamespace(
        evidence=SimpleNamespace(evidence_id="ev_001"),
        document=SimpleNamespace(title="MySQL Canal Guide"),
        source=SimpleNamespace(name="docs"),
        version=SimpleNamespace(version_id="v1"),
        entity=None,
        relation=None,
        sparse_score=None,
    )
    repo = SimpleNamespace(get_many=AsyncMock(return_value={"ev_001": fake_row}))
    retriever = SparseBm25EvidenceRetriever(repo, SimpleNamespace(client=client))

    rows = asyncio.run(
        retriever.search(workspace_id="ws_default", query="Canal Kafka BM25", top_k=5)
    )

    assert len(rows) == 1
    assert rows[0].evidence_id == "ev_001"
    assert rows[0].sparse_score == 4.25
    q_kwargs = client.query_points.await_args.kwargs
    assert q_kwargs["using"] == SPARSE_BM25_VECTOR_NAME
    assert isinstance(q_kwargs["query"], qdrant_models.Document)
    assert q_kwargs["query"].model == BM25_MODEL_NAME
    assert q_kwargs["query"].text == "Canal Kafka BM25"


def test_catalog_index_upserts_and_queries_sparse_bm25_and_hybrid() -> None:
    client = SimpleNamespace()
    client.collection_exists = AsyncMock(return_value=False)
    client.create_collection = AsyncMock()
    client.get_collection = AsyncMock(
        return_value=SimpleNamespace(
            config=SimpleNamespace(
                params=SimpleNamespace(
                    vectors={
                        CATALOG_DENSE_VECTOR_NAME: qdrant_models.VectorParams(
                            size=4, distance=qdrant_models.Distance.COSINE
                        )
                    },
                    sparse_vectors={
                        CATALOG_BM25_VECTOR_NAME: qdrant_models.SparseVectorParams(
                            modifier=qdrant_models.Modifier.IDF
                        )
                    },
                )
            )
        )
    )
    client.create_payload_index = AsyncMock()
    client.upsert = AsyncMock()
    client.query_points = AsyncMock(
        return_value=SimpleNamespace(
            points=[
                SimpleNamespace(
                    score=3.14,
                    payload={
                        "document_id": "job_001",
                        "version_id": "jobv_001",
                        "content_hash": "sha_1",
                        "metadata": {"field": "backend_engineering"},
                    },
                )
            ]
        )
    )

    index = CatalogSemanticIndex(
        SimpleNamespace(client=client),
        _DummyEmbeddingProvider(),
        model="bge-m3",
        dimension=4,
        collections={
            CatalogCorpus.JOB: "jobs_col",
            CatalogCorpus.SKILL: "skills_col",
            CatalogCorpus.ECOSYSTEM: "eco_col",
        },
    )

    doc = CatalogDocument(
        corpus=CatalogCorpus.JOB,
        workspace_id="ws_default",
        document_id="job_001",
        text="Senior Java 21 MySQL Canal Kafka Engineer",
        content_hash="sha_1",
        version_id="jobv_001",
    )
    asyncio.run(index.upsert([doc]))
    upserted_point = client.upsert.await_args.kwargs["points"][0]
    assert CATALOG_DENSE_VECTOR_NAME in upserted_point.vector
    assert isinstance(upserted_point.vector[CATALOG_BM25_VECTOR_NAME], qdrant_models.Document)
    assert upserted_point.vector[CATALOG_BM25_VECTOR_NAME].model == CATALOG_BM25_MODEL

    bm25_hits = asyncio.run(
        index.search_bm25(
            corpus=CatalogCorpus.JOB,
            workspace_id="ws_default",
            query="Canal Kafka",
            top_k=5,
        )
    )
    assert len(bm25_hits) == 1
    assert bm25_hits[0].document_id == "job_001"
    assert client.query_points.await_args.kwargs["using"] == CATALOG_BM25_VECTOR_NAME

    hybrid_hits = asyncio.run(
        index.search_hybrid(
            corpus=CatalogCorpus.JOB,
            workspace_id="ws_default",
            query="Canal Kafka",
            top_k=5,
        )
    )
    assert len(hybrid_hits) == 1
    assert isinstance(client.query_points.await_args.kwargs["query"], qdrant_models.FusionQuery)
