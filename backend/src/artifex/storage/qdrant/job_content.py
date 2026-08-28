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


_EMBEDDING_INDEX_VERSION = "jd-content-embedding-index-v2"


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
        self._collection_ready = False
        version_digest = sha256(
            (
                f"{model_name}\x1f{dimension}\x1f{PROJECTION_VERSION}"
                f"\x1f{_EMBEDDING_INDEX_VERSION}"
            ).encode()
        ).hexdigest()[:16]
        self.collection_name = f"artifex_jd_content_{dimension}_{version_digest}"

    async def recall(
        self,
        *,
        workspace_id: str,
        target: ContentCorpusRecord,
    ) -> EmbeddingRecallOutcome:
        projection = build_content_projection(target)
        point_id = _point_id(
            workspace_id=workspace_id,
            raw_posting_id=target.raw_posting_id,
            projection_hash=projection.projection_hash,
            model_name=self.model_name,
            dimension=self.dimension,
        )
        try:
            await self._ensure_collection()
            existing = await self._client.retrieve(
                collection_name=self.collection_name,
                ids=[point_id],
                with_payload=False,
                with_vectors=False,
            )
            if not existing:
                vectors = await self._provider.embed(
                    [_embedding_text(target, projection)]
                )
                if len(vectors) != 1:
                    raise JobContentEmbeddingError(
                        "embedding 返回向量数量与当前 JD 不一致"
                    )
                vector = vectors[0]
                if len(vector) != self.dimension:
                    raise JobContentEmbeddingError(
                        "embedding dimension 与版本化 collection 不一致"
                    )
                await self._client.upsert(
                    collection_name=self.collection_name,
                    points=[
                        qdrant_models.PointStruct(
                            id=point_id,
                            vector=vector,
                            payload={
                                "workspace_id": workspace_id,
                                "raw_posting_id": target.raw_posting_id,
                                "source_id": target.source_id,
                                "projection_hash": projection.projection_hash,
                                "projection_version": PROJECTION_VERSION,
                                "embedding_model": self.model_name,
                                "embedding_dimension": self.dimension,
                            },
                        )
                    ],
                    wait=True,
                )
            response = await self._client.query_points(
                collection_name=self.collection_name,
                query=point_id,
                query_filter=qdrant_models.Filter(
                    must=[
                        qdrant_models.FieldCondition(
                            key="workspace_id",
                            match=qdrant_models.MatchValue(value=workspace_id),
                        ),
                        qdrant_models.FieldCondition(
                            key="projection_version",
                            match=qdrant_models.MatchValue(
                                value=PROJECTION_VERSION
                            ),
                        ),
                        qdrant_models.FieldCondition(
                            key="embedding_model",
                            match=qdrant_models.MatchValue(value=self.model_name),
                        ),
                        qdrant_models.FieldCondition(
                            key="embedding_dimension",
                            match=qdrant_models.MatchValue(value=self.dimension),
                        ),
                    ],
                    must_not=[
                        qdrant_models.FieldCondition(
                            key="raw_posting_id",
                            match=qdrant_models.MatchValue(
                                value=target.raw_posting_id
                            ),
                        ),
                        qdrant_models.FieldCondition(
                            key="source_id",
                            match=qdrant_models.MatchValue(value=target.source_id),
                        ),
                    ],
                ),
                limit=self.top_k,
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
                or raw_posting_id == target.raw_posting_id
            ):
                continue
            candidates[raw_posting_id] = max(
                candidates.get(raw_posting_id, 0.0),
                calibrate_cosine_similarity(float(point.score)),
            )
        return EmbeddingRecallOutcome(
            candidates=candidates,
            collection_name=self.collection_name,
            projections=(
                EmbeddingProjectionArtifact(
                    raw_posting_id=target.raw_posting_id,
                    projection_hash=projection.projection_hash,
                    qdrant_point_id=point_id,
                ),
            ),
        )

    async def _ensure_collection(self) -> None:
        if self._collection_ready:
            return
        if not await self._client.collection_exists(self.collection_name):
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
        payload_indexes = (
            ("workspace_id", qdrant_models.PayloadSchemaType.KEYWORD),
            ("projection_version", qdrant_models.PayloadSchemaType.KEYWORD),
            ("embedding_model", qdrant_models.PayloadSchemaType.KEYWORD),
            ("embedding_dimension", qdrant_models.PayloadSchemaType.INTEGER),
            ("raw_posting_id", qdrant_models.PayloadSchemaType.KEYWORD),
            ("source_id", qdrant_models.PayloadSchemaType.KEYWORD),
        )
        for field_name, field_schema in payload_indexes:
            try:
                await self._client.create_payload_index(
                    collection_name=self.collection_name,
                    field_name=field_name,
                    field_schema=field_schema,
                    wait=True,
                )
            except Exception:
                # Creation is idempotent; an existing compatible index is valid.
                pass
        self._collection_ready = True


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
