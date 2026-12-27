from __future__ import annotations

import asyncio
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest
from qdrant_client.http import models as qdrant_models

from artifex.storage.qdrant.catalog import (
    CATALOG_BM25_MODEL,
    CATALOG_BM25_VECTOR_NAME,
    CATALOG_DENSE_VECTOR_NAME,
    CATALOG_PROJECTION_VERSION,
    CatalogCorpus,
    CatalogDocument,
    CatalogSemanticIndex,
    CatalogSemanticUnavailable,
)


class _Provider:
    model = "local-test"

    def __init__(self) -> None:
        self.document_batches: list[list[str]] = []
        self.query_batches: list[list[str]] = []

    async def embed_documents(self, texts):
        self.document_batches.append(list(texts))
        return [[1.0, 0.0, 0.0] for _ in texts]

    async def embed_queries(self, texts):
        self.query_batches.append(list(texts))
        return [[0.0, 1.0, 0.0] for _ in texts]

    async def close(self) -> None:
        return None


def _client(*, exists: bool = True) -> SimpleNamespace:
    return SimpleNamespace(
        collection_exists=AsyncMock(return_value=exists),
        create_collection=AsyncMock(),
        get_collection=AsyncMock(
            return_value=SimpleNamespace(
                config=SimpleNamespace(
                    params=SimpleNamespace(
                        vectors={
                            CATALOG_DENSE_VECTOR_NAME: qdrant_models.VectorParams(
                                size=3,
                                distance=qdrant_models.Distance.COSINE,
                            )
                        },
                        sparse_vectors={
                            CATALOG_BM25_VECTOR_NAME: qdrant_models.SparseVectorParams(
                                modifier=qdrant_models.Modifier.IDF,
                            )
                        },
                    )
                )
            )
        ),
        create_payload_index=AsyncMock(),
        upsert=AsyncMock(),
        delete=AsyncMock(),
        scroll=AsyncMock(return_value=([], None)),
        query_points=AsyncMock(return_value=SimpleNamespace(points=[])),
        retrieve=AsyncMock(return_value=[]),
    )


def _index(client: SimpleNamespace, provider: _Provider | None = None):
    return CatalogSemanticIndex(
        SimpleNamespace(client=client),  # type: ignore[arg-type]
        provider or _Provider(),
        model="local-test",
        dimension=3,
        collections={
            CatalogCorpus.JOB: "jobs",
            CatalogCorpus.SKILL: "skills",
            CatalogCorpus.ECOSYSTEM: "ecosystem",
        },
        batch_size=2,
    )


def _document(
    document_id: str = "job_1",
    *,
    corpus: CatalogCorpus = CatalogCorpus.JOB,
) -> CatalogDocument:
    return CatalogDocument(
        corpus=corpus,
        workspace_id="ws_a",
        document_id=document_id,
        version_id="jobv_1" if corpus is CatalogCorpus.JOB else None,
        text="岗位：向量检索工程师",
        content_hash=f"hash-{document_id}",
        metadata={"field": "artificial_intelligence"},
    )


def test_catalog_requires_physically_separate_collections() -> None:
    with pytest.raises(ValueError, match="separate collections"):
        CatalogSemanticIndex(
            SimpleNamespace(client=_client()),  # type: ignore[arg-type]
            _Provider(),
            model="local-test",
            dimension=3,
            collections={corpus: "shared" for corpus in CatalogCorpus},
        )


def test_catalog_upsert_creates_projection_payload_in_corpus_collection() -> None:
    async def exercise() -> None:
        client = _client(exists=False)
        provider = _Provider()
        index = _index(client, provider)

        assert await index.upsert((_document(),)) == 1

        client.create_collection.assert_awaited_once()
        assert client.create_collection.await_args.kwargs["collection_name"] == "jobs"
        client.upsert.assert_awaited_once()
        call = client.upsert.await_args.kwargs
        assert call["collection_name"] == "jobs"
        point = call["points"][0]
        assert point.vector[CATALOG_DENSE_VECTOR_NAME] == [1.0, 0.0, 0.0]
        bm25 = point.vector[CATALOG_BM25_VECTOR_NAME]
        assert isinstance(bm25, qdrant_models.Document)
        assert bm25.model == CATALOG_BM25_MODEL
        assert bm25.text == "岗位：向量检索工程师"
        assert point.payload == {
            "corpus": "job",
            "workspace_id": "ws_a",
            "document_id": "job_1",
            "version_id": "jobv_1",
            "content_hash": "hash-job_1",
            "search_text": "岗位：向量检索工程师",
            "embedding_model": "local-test",
            "bm25_model": CATALOG_BM25_MODEL,
            "projection_version": CATALOG_PROJECTION_VERSION,
            "status": "active",
            "metadata": {"field": "artificial_intelligence"},
        }
        assert provider.document_batches == [["岗位：向量检索工程师"]]

    asyncio.run(exercise())


def test_catalog_search_returns_only_payload_identifiers_for_pg_revalidation() -> None:
    async def exercise() -> None:
        client = _client()
        client.query_points.return_value = SimpleNamespace(
            points=[
                SimpleNamespace(
                    score=0.91,
                    payload={
                        "document_id": "job_1",
                        "version_id": "jobv_1",
                        "content_hash": "hash-job_1",
                        "metadata": {"field": "artificial_intelligence"},
                    },
                )
            ]
        )
        provider = _Provider()
        index = _index(client, provider)

        hits = await index.search(
            corpus=CatalogCorpus.JOB,
            workspace_id="ws_a",
            query="语义搜索岗位",
            top_k=5,
            allowed_document_ids=("job_1",),
        )

        assert [(item.document_id, item.version_id, item.rank) for item in hits] == [
            ("job_1", "jobv_1", 1)
        ]
        assert hits[0].score == pytest.approx(0.91)
        assert provider.query_batches == [["语义搜索岗位"]]
        query_filter = client.query_points.await_args.kwargs["query_filter"]
        assert any(
            isinstance(condition, qdrant_models.HasIdCondition)
            for condition in query_filter.must
        )

    asyncio.run(exercise())


def test_catalog_vector_cache_rejects_stale_content_hash() -> None:
    async def exercise() -> None:
        client = _client()
        client.retrieve.return_value = [
            SimpleNamespace(
                payload={
                    "document_id": "job_1",
                    "content_hash": "old-hash",
                    "embedding_model": "local-test",
                    "projection_version": CATALOG_PROJECTION_VERSION,
                },
                vector=[1.0, 0.0, 0.0],
            )
        ]
        index = _index(client)

        assert await index.get_vectors((_document(),)) == {}

    asyncio.run(exercise())


def test_catalog_reconciliation_deletes_only_stale_workspace_documents() -> None:
    async def exercise() -> None:
        client = _client()
        client.scroll.side_effect = [
            (
                [
                    SimpleNamespace(payload={"document_id": "job_active"}),
                    SimpleNamespace(payload={"document_id": "job_stale_1"}),
                ],
                "next-page",
            ),
            (
                [SimpleNamespace(payload={"document_id": "job_stale_2"})],
                None,
            ),
        ]
        index = _index(client)

        deleted = await index.delete_stale(
            corpus=CatalogCorpus.JOB,
            workspace_id="ws_a",
            active_document_ids=("job_active",),
        )

        assert deleted == 2
        assert client.scroll.await_count == 2
        first_filter = client.scroll.await_args_list[0].kwargs["scroll_filter"]
        assert {condition.key for condition in first_filter.must} == {
            "corpus",
            "workspace_id",
        }
        client.delete.assert_awaited_once()
        selector = client.delete.await_args.kwargs["points_selector"]
        assert len(selector.points) == 2

    asyncio.run(exercise())


def test_catalog_neighbor_pairs_are_bounded_to_authorized_document_ids() -> None:
    async def exercise() -> None:
        client = _client()
        client.query_points.return_value = SimpleNamespace(
            points=[
                SimpleNamespace(
                    score=0.8,
                    payload={"document_id": "skill_2"},
                ),
                SimpleNamespace(
                    score=0.7,
                    payload={"document_id": "outside"},
                ),
            ]
        )
        index = _index(client)

        pairs = await index.neighbor_pairs(
            corpus=CatalogCorpus.SKILL,
            workspace_id="ws_a",
            document_ids=("skill_1", "skill_2"),
            source_document_ids=("skill_1",),
            top_k=3,
        )

        assert pairs == (("skill_1", "skill_2"),)
        assert client.query_points.await_count == 1

    asyncio.run(exercise())


def test_catalog_translates_qdrant_failure_to_degradable_error() -> None:
    async def exercise() -> None:
        client = _client()
        client.query_points.side_effect = OSError("qdrant unavailable")
        index = _index(client)

        with pytest.raises(CatalogSemanticUnavailable, match="catalog search failed"):
            await index.search(
                corpus=CatalogCorpus.JOB,
                workspace_id="ws_a",
                query="AI 工程师",
                top_k=5,
            )

    asyncio.run(exercise())
