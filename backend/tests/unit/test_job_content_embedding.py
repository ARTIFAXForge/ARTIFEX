from __future__ import annotations

import asyncio
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

from artifex.cleaning import JobPostingCleaner
from artifex.evaluation.job_comprehensive_quality import (
    ContentCorpusRecord,
    build_quality_corpus_snapshot,
)
from artifex.storage.qdrant.job_content import (
    JobContentEmbeddingError,
    JobContentEmbeddingIndex,
)


def _record(raw_posting_id: str, text: str) -> ContentCorpusRecord:
    cleaning = JobPostingCleaner().clean(title="后端工程师", raw_text=text)
    return ContentCorpusRecord(
        raw_posting_id=raw_posting_id,
        source_id=f"source_{raw_posting_id}",
        title="后端工程师",
        company="示例科技",
        location="上海",
        published_at=None,
        collected_at=None,
        canonical_raw_posting_id=None,
        cleaned_content_hash=cleaning.content_hash,
        cleaning_result=cleaning.to_dict(),
    )


def test_embedding_index_indexes_only_target_and_queries_workspace_top_k() -> None:
    client = SimpleNamespace(
        collection_exists=AsyncMock(return_value=True),
        create_collection=AsyncMock(),
        create_payload_index=AsyncMock(),
        retrieve=AsyncMock(return_value=[]),
        upsert=AsyncMock(),
        query_points=AsyncMock(
            return_value=SimpleNamespace(
                points=[
                    SimpleNamespace(
                        payload={"raw_posting_id": "raw_b"},
                        score=0.825,
                    )
                ]
            )
        ),
    )
    provider = SimpleNamespace(
        embed=AsyncMock(side_effect=lambda texts: [[1.0, 0.0, 0.0] for _ in texts])
    )
    index = JobContentEmbeddingIndex(
        SimpleNamespace(client=client),
        provider,
        model_name="embedding-test-v1",
        dimension=3,
    )
    records = (
        _record("raw_a", "岗位职责：开发 Python API。任职要求：熟悉 PostgreSQL。"),
        _record("raw_b", "岗位职责：维护 Python 服务。任职要求：熟悉 Linux。"),
    )

    async def run() -> None:
        first = await index.recall(
            workspace_id="ws_001",
            target=records[0],
        )
        assert first.candidates == {"raw_b": 0.5}
        assert [item.raw_posting_id for item in first.projections] == ["raw_a"]

        inserted_points = client.upsert.await_args.kwargs["points"]
        point_ids = [str(point.id) for point in inserted_points]
        assert all("corpus_snapshot_id" not in point.payload for point in inserted_points)
        query = client.query_points.await_args.kwargs
        assert query["query"] in point_ids
        assert query["query_filter"].must[0].key == "workspace_id"
        assert [condition.key for condition in query["query_filter"].must] == [
            "workspace_id",
            "projection_version",
            "embedding_model",
            "embedding_dimension",
        ]
        assert [condition.key for condition in query["query_filter"].must_not] == [
            "raw_posting_id",
            "source_id",
        ]
        assert (
            query["query_filter"].must_not[0].match.value
            == records[0].raw_posting_id
        )
        assert query["query_filter"].must_not[1].match.value == records[0].source_id
        assert query["limit"] == index.top_k
        assert [
            call.kwargs["field_name"]
            for call in client.create_payload_index.await_args_list
        ] == [
            "workspace_id",
            "projection_version",
            "embedding_model",
            "embedding_dimension",
            "raw_posting_id",
            "source_id",
        ]

        client.retrieve.return_value = [
            SimpleNamespace(id=point_id) for point_id in point_ids
        ]
        second = await index.recall(
            workspace_id="ws_001",
            target=records[0],
        )
        assert [item.raw_posting_id for item in second.projections] == ["raw_a"]
        assert provider.embed.await_count == 1
        assert client.upsert.await_count == 1
        assert client.create_payload_index.await_count == 6

    asyncio.run(run())


def test_corpus_snapshot_identity_reuses_the_same_member_manifest() -> None:
    records = (
        _record("raw_a", "岗位职责：开发 API。"),
        _record("raw_b", "岗位职责：维护数据服务。"),
    )

    first = build_quality_corpus_snapshot(
        workspace_id="ws_001",
        records=records,
    )
    reordered = build_quality_corpus_snapshot(
        workspace_id="ws_001",
        records=tuple(reversed(records)),
    )
    another_workspace = build_quality_corpus_snapshot(
        workspace_id="ws_002",
        records=records,
    )

    assert first.snapshot_id == reordered.snapshot_id
    assert first.filter_digest == reordered.filter_digest
    assert first.snapshot_id != another_workspace.snapshot_id


def test_embedding_index_rejects_a_vector_dimension_mismatch() -> None:
    client = SimpleNamespace(
        collection_exists=AsyncMock(return_value=True),
        create_collection=AsyncMock(),
        create_payload_index=AsyncMock(),
        retrieve=AsyncMock(return_value=[]),
        upsert=AsyncMock(),
        query_points=AsyncMock(),
    )
    provider = SimpleNamespace(embed=AsyncMock(return_value=[[1.0, 0.0]]))
    index = JobContentEmbeddingIndex(
        SimpleNamespace(client=client),
        provider,
        model_name="embedding-test-v1",
        dimension=3,
    )

    with pytest.raises(JobContentEmbeddingError, match="dimension"):
        asyncio.run(
            index.recall(
                workspace_id="ws_001",
                target=_record("raw_a", "岗位职责：开发 API。"),
            )
        )

    client.upsert.assert_not_awaited()
    client.query_points.assert_not_awaited()
