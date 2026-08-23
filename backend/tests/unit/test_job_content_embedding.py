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
        title="后端工程师",
        company="示例科技",
        location="上海",
        published_at=None,
        collected_at=None,
        canonical_raw_posting_id=None,
        cleaned_content_hash=cleaning.content_hash,
        cleaning_result=cleaning.to_dict(),
    )


def test_embedding_index_reuses_points_and_filters_to_exact_corpus() -> None:
    client = SimpleNamespace(
        collection_exists=AsyncMock(return_value=True),
        create_collection=AsyncMock(),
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
            target_raw_posting_id="raw_a",
            records=records,
        )
        assert first.candidates == {"raw_b": 0.5}
        assert len(first.projections) == 2

        inserted_points = client.upsert.await_args.kwargs["points"]
        point_ids = [str(point.id) for point in inserted_points]
        assert all("corpus_snapshot_id" not in point.payload for point in inserted_points)
        query = client.query_points.await_args.kwargs
        assert query["query"] in point_ids
        assert query["query_filter"].must[0].key == "workspace_id"
        assert set(query["query_filter"].must[1].has_id) == set(point_ids)

        client.retrieve.return_value = [
            SimpleNamespace(id=point_id) for point_id in point_ids
        ]
        second = await index.recall(
            workspace_id="ws_001",
            target_raw_posting_id="raw_a",
            records=records,
        )
        assert [item.raw_posting_id for item in second.projections] == ["raw_a"]
        assert provider.embed.await_count == 1
        assert client.upsert.await_count == 1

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
                target_raw_posting_id="raw_a",
                records=(_record("raw_a", "岗位职责：开发 API。"),),
            )
        )

    client.upsert.assert_not_awaited()
    client.query_points.assert_not_awaited()
