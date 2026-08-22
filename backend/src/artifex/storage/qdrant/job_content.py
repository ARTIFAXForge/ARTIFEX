from __future__ import annotations

from dataclasses import dataclass
from hashlib import sha256
from uuid import NAMESPACE_URL, uuid5

from qdrant_client.http import models as qdrant_models

from artifex.evaluation.job_comprehensive_quality import (
    ContentCorpusRecord,
    ContentProjection,
    PROJECTION_VERSION,
    build_content_projection,
)
from artifex.llm import EmbeddingProvider
from artifex.storage.qdrant.database import QdrantClientManager


class JobContentEmbeddingError(RuntimeError):
    """Raised when semantic candidate recall cannot be completed safely."""


@dataclass(frozen=True, slots=True)
class EmbeddingProjectionArtifact:
    raw_posting_id: str
    projection_hash: str
    qdrant_point_id: str


@dataclass(frozen=True, slots=True)
class EmbeddingRecallOutcome:
    candidates: dict[str, float]
    collection_name: str
    projections: tuple[EmbeddingProjectionArtifact, ...]


class JobContentEmbeddingIndex:
    def __init__(
        self,
        manager: QdrantClientManager,
        provider: EmbeddingProvider,
        *,
        model_name: str,
        dimension: int,
        batch_size: int = 64,
        top_k: int = 30,
    ) -> None:
        if dimension < 1:
            raise ValueError("embedding dimension 必须为正数")
        if batch_size < 1 or top_k < 1:
            raise ValueError("embedding batch_size 和 top_k 必须为正数")
        self._client = manager.client
        self._provider = provider
        self.model_name = model_name
        self.dimension = dimension
        self.batch_size = batch_size
        self.top_k = top_k
        version_digest = sha256(
            f"{model_name}\x1f{dimension}\x1f{PROJECTION_VERSION}".encode()
        ).hexdigest()[:16]
        self.collection_name = f"artifex_jd_content_{dimension}_{version_digest}"

    async def recall(
        self,
        *,
        workspace_id: str,
        target_raw_posting_id: str,
        records: tuple[ContentCorpusRecord, ...],
    ) -> EmbeddingRecallOutcome:
        if not records:
            raise ValueError("embedding corpus 不能为空")
        record_by_id = {record.raw_posting_id: record for record in records}
        if target_raw_posting_id not in record_by_id:
            raise ValueError("target_raw_posting_id 必须属于 embedding corpus")

        projections = {
            record.raw_posting_id: build_content_projection(record)
            for record in records
        }
        ordered_ids = sorted(record_by_id)
        point_id_by_record = {
            record_id: _point_id(
                workspace_id=workspace_id,
                raw_posting_id=record_id,
                projection_hash=projections[record_id].projection_hash,
                model_name=self.model_name,
                dimension=self.dimension,
            )
            for record_id in ordered_ids
        }
        try:
            await self._ensure_collection()
            existing_point_ids: set[str] = set()
            point_ids = list(point_id_by_record.values())
            for offset in range(0, len(point_ids), self.batch_size):
                existing = await self._client.retrieve(
                    collection_name=self.collection_name,
                    ids=point_ids[offset : offset + self.batch_size],
                    with_payload=False,
                    with_vectors=False,
                )
                existing_point_ids.update(str(point.id) for point in existing)

            missing_ids = [
                record_id
                for record_id in ordered_ids
                if point_id_by_record[record_id] not in existing_point_ids
            ]
            vectors: list[list[float]] = []
            for offset in range(0, len(missing_ids), self.batch_size):
                batch_ids = missing_ids[offset : offset + self.batch_size]
                vectors.extend(
                    await self._provider.embed(
                        [
                            _embedding_text(
                                record_by_id[record_id],
                                projections[record_id],
                            )
                            for record_id in batch_ids
                        ]
                    )
                )
            if len(vectors) != len(missing_ids):
                raise JobContentEmbeddingError(
                    "embedding 返回向量数量与待投影语料数量不一致"
                )

            points: list[qdrant_models.PointStruct] = []
            updated_artifacts: list[EmbeddingProjectionArtifact] = []
            for record_id, vector in zip(missing_ids, vectors, strict=True):
                if len(vector) != self.dimension:
                    raise JobContentEmbeddingError(
                        "embedding dimension 与版本化 collection 不一致"
                    )
                projection = projections[record_id]
                point_id = point_id_by_record[record_id]
                points.append(
                    qdrant_models.PointStruct(
                        id=point_id,
                        vector=vector,
                        payload={
                            "workspace_id": workspace_id,
                            "raw_posting_id": record_id,
                            "projection_hash": projection.projection_hash,
                            "projection_version": PROJECTION_VERSION,
                            "embedding_model": self.model_name,
                            "embedding_dimension": self.dimension,
                        },
                    )
                )
                updated_artifacts.append(
                    EmbeddingProjectionArtifact(
                        raw_posting_id=record_id,
                        projection_hash=projection.projection_hash,
                        qdrant_point_id=point_id,
                    )
                )
            for offset in range(0, len(points), self.batch_size):
                await self._client.upsert(
                    collection_name=self.collection_name,
                    points=points[offset : offset + self.batch_size],
                    wait=True,
                )
            response = await self._client.query_points(
                collection_name=self.collection_name,
                query=point_id_by_record[target_raw_posting_id],
                query_filter=qdrant_models.Filter(
                    must=[
                        qdrant_models.FieldCondition(
                            key="workspace_id",
                            match=qdrant_models.MatchValue(value=workspace_id),
                        ),
                        qdrant_models.HasIdCondition(
                            has_id=list(point_id_by_record.values()),
                        ),
                    ]
                ),
                limit=min(self.top_k + 1, len(records)),
                with_payload=True,
                with_vectors=False,
            )
        except JobContentEmbeddingError:
            raise
        except Exception as error:
            raise JobContentEmbeddingError(
                f"JD Embedding/Qdrant 召回失败: {type(error).__name__}"
            ) from error

        candidates: dict[str, float] = {}
        for point in response.points:
            payload = point.payload or {}
            raw_posting_id = payload.get("raw_posting_id")
            if (
                not isinstance(raw_posting_id, str)
                or raw_posting_id == target_raw_posting_id
                or raw_posting_id not in record_by_id
            ):
                continue
            candidates[raw_posting_id] = calibrate_cosine_similarity(
                float(point.score)
            )
        return EmbeddingRecallOutcome(
            candidates=candidates,
            collection_name=self.collection_name,
            projections=_projection_updates(
                updated_artifacts,
                target_raw_posting_id=target_raw_posting_id,
                projection_hash=projections[target_raw_posting_id].projection_hash,
                qdrant_point_id=point_id_by_record[target_raw_posting_id],
            ),
        )

    async def _ensure_collection(self) -> None:
        if await self._client.collection_exists(self.collection_name):
            return
        try:
            await self._client.create_collection(
                collection_name=self.collection_name,
                vectors_config=qdrant_models.VectorParams(
                    size=self.dimension,
                    distance=qdrant_models.Distance.COSINE,
                ),
                on_disk_payload=True,
            )
        except Exception:
            # Another worker may have created the same immutable collection.
            if not await self._client.collection_exists(self.collection_name):
                raise


def calibrate_cosine_similarity(value: float) -> float:
    """Map cosine to a bounded recall feature, never to a probability claim."""
    if value <= 0.70:
        return 0.0
    if value >= 0.95:
        return 1.0
    return round((value - 0.70) / 0.25, 4)


def _point_id(
    *,
    workspace_id: str,
    raw_posting_id: str,
    projection_hash: str,
    model_name: str,
    dimension: int,
) -> str:
    return str(
        uuid5(
            NAMESPACE_URL,
            "\x1f".join(
                (
                    workspace_id,
                    raw_posting_id,
                    projection_hash,
                    model_name,
                    str(dimension),
                )
            ),
        )
    )


def _projection_updates(
    updated: list[EmbeddingProjectionArtifact],
    *,
    target_raw_posting_id: str,
    projection_hash: str,
    qdrant_point_id: str,
) -> tuple[EmbeddingProjectionArtifact, ...]:
    if any(item.raw_posting_id == target_raw_posting_id for item in updated):
        return tuple(updated)
    return (
        *updated,
        EmbeddingProjectionArtifact(
            raw_posting_id=target_raw_posting_id,
            projection_hash=projection_hash,
            qdrant_point_id=qdrant_point_id,
        ),
    )


def _embedding_text(
    record: ContentCorpusRecord,
    projection: ContentProjection,
) -> str:
    return (
        f"岗位标题：{record.title}\n"
        f"核心职责与要求：{projection.projection_text}"
    ).strip()


__all__ = [
    "EmbeddingProjectionArtifact",
    "EmbeddingRecallOutcome",
    "JobContentEmbeddingError",
    "JobContentEmbeddingIndex",
    "calibrate_cosine_similarity",
]
