"""Qdrant dense projection and retrieval for authoritative knowledge evidence."""

from __future__ import annotations

from dataclasses import dataclass
from time import perf_counter
from typing import Any
from uuid import NAMESPACE_URL, uuid5

from qdrant_client.http import models as qdrant_models
from sqlalchemy import select

from artifex.llm import EmbeddingProvider, embed_documents, embed_queries
from artifex.models.knowledge_store import (
    EntityEvidence,
    KnowledgeDocument,
    KnowledgeEntity,
    KnowledgeRelation,
    KnowledgeSource,
    KnowledgeVersion,
)
from artifex.storage.postgres.evidence_retrieval import (
    EvidenceRetrievalRepository,
    EvidenceRow,
)
from artifex.storage.postgres.database import AsyncSessionFactory
from artifex.storage.postgres.workspace_scope import set_workspace_scope
from artifex.storage.qdrant.database import QdrantClientManager
from artifex.rag.telemetry import RetrievalTelemetry


COLLECTION_NAME = "artifex_evidence"
EMBEDDING_VERSION = "phase3-qdrant-bm25-v2"
DENSE_VECTOR_NAME = "dense"
SPARSE_BM25_VECTOR_NAME = "bm25"
BM25_MODEL_NAME = "Qdrant/bm25"


class DenseEvidenceUnavailable(RuntimeError):
    """Raised when the derived Qdrant index cannot serve dense retrieval."""


@dataclass(frozen=True, slots=True)
class DenseEvidenceRow:
    row: EvidenceRow
    dense_score: float
    dense_rank: int


@dataclass(frozen=True, slots=True)
class EvidenceProjectionReport:
    workspace_id: str
    eligible_evidence: int
    embedded: int
    upserted: int
    skipped: int
    failed: int
    duration_ms: int
    embedding_model: str
    embedding_dimension: int
    errors: tuple[str, ...] = ()
    collection: str = COLLECTION_NAME
    deleted: int = 0


@dataclass(frozen=True, slots=True)
class EvidenceVectorConsistencyReport:
    workspace_id: str
    eligible_evidence: int
    qdrant_points: int
    missing: tuple[str, ...]
    orphan: tuple[str, ...]
    stale: tuple[str, ...]


@dataclass(frozen=True, slots=True)
class _ProjectionInput:
    evidence_id: str
    version_id: str
    content_hash: str
    search_text: str


class EvidenceQdrantIndexManager:
    def __init__(
        self,
        manager: QdrantClientManager,
        *,
        dimension: int,
        collection_name: str = COLLECTION_NAME,
    ) -> None:
        if dimension < 1:
            raise ValueError("embedding dimension must be positive")
        if not collection_name:
            raise ValueError("evidence collection name cannot be empty")
        self.client = manager.client
        self.dimension = dimension
        self.collection_name = collection_name

    async def ensure_collection(self, *, recreate: bool = False) -> None:
        exists = await self.client.collection_exists(self.collection_name)
        if recreate and exists:
            await self.client.delete_collection(self.collection_name)
            exists = False
        if not exists:
            await self.client.create_collection(
                collection_name=self.collection_name,
                vectors_config={
                    DENSE_VECTOR_NAME: qdrant_models.VectorParams(
                        size=self.dimension,
                        distance=qdrant_models.Distance.COSINE,
                    )
                },
                sparse_vectors_config={
                    SPARSE_BM25_VECTOR_NAME: qdrant_models.SparseVectorParams(
                        modifier=qdrant_models.Modifier.IDF,
                    )
                },
                on_disk_payload=True,
            )
        info = await self.client.get_collection(self.collection_name)
        raw_vectors = info.config.params.vectors
        config = (
            raw_vectors.get(DENSE_VECTOR_NAME)
            if isinstance(raw_vectors, dict)
            else raw_vectors
        )
        size = getattr(config, "size", None)
        distance = getattr(config, "distance", None)
        if size != self.dimension or distance != qdrant_models.Distance.COSINE:
            raise DenseEvidenceUnavailable(
                f"Qdrant collection dimension/distance mismatch: expected {self.dimension}/COSINE, got {size}/{distance}"
            )
        raw_sparse = getattr(info.config.params, "sparse_vectors", None) or {}
        sparse_config = (
            raw_sparse.get(SPARSE_BM25_VECTOR_NAME)
            if isinstance(raw_sparse, dict)
            else None
        )
        if sparse_config is None:
            raise DenseEvidenceUnavailable(
                "Qdrant collection is missing the sparse BM25 vector config; "
                "rebuild the collection with Qdrant v1.21.0+"
            )
        for field in ("workspace_id", "version_id", "status", "embedding_model"):
            try:
                await self.client.create_payload_index(
                    collection_name=self.collection_name,
                    field_name=field,
                    field_schema=qdrant_models.PayloadSchemaType.KEYWORD,
                    wait=True,
                )
            except Exception:
                # Index creation is idempotent; an existing index is valid.
                pass


class EvidenceVectorProjectionBuilder:
    """Project eligible PostgreSQL evidence without holding its DB session over embedding calls."""

    def __init__(
        self,
        session_factory: AsyncSessionFactory,
        manager: QdrantClientManager,
        provider: EmbeddingProvider,
        *,
        model: str,
        dimension: int,
        batch_size: int = 64,
        collection_name: str = COLLECTION_NAME,
    ) -> None:
        self._session_factory = session_factory
        self._manager = EvidenceQdrantIndexManager(
            manager,
            dimension=dimension,
            collection_name=collection_name,
        )
        self._client = manager.client
        self._provider = provider
        self._model = model
        self._dimension = dimension
        self._batch_size = batch_size
        self._collection_name = collection_name

    async def project_workspace(
        self,
        *,
        workspace_id: str,
        version_id: str | None = None,
        recreate: bool = False,
        dry_run: bool = False,
    ) -> EvidenceProjectionReport:
        started = perf_counter()
        rows = await self._load_eligible(
            workspace_id=workspace_id, version_id=version_id
        )
        await self._manager.ensure_collection(
            recreate=recreate
        ) if not dry_run else None
        delete_point_ids: list[Any] = []
        if not dry_run:
            actual = await _scroll_evidence_points(
                self._client,
                workspace_id=workspace_id,
                version_id=version_id,
                collection_name=self._collection_name,
            )
            expected_ids = {row.evidence_id for row in rows}
            delete_point_ids = [
                point_id
                for evidence_id, (_payload, point_id) in actual.items()
                if evidence_id not in expected_ids
            ]
        return await self._project_rows(
            workspace_id=workspace_id,
            rows=rows,
            delete_point_ids=delete_point_ids,
            dry_run=dry_run,
            started=started,
        )

    async def project_document(
        self,
        *,
        workspace_id: str,
        document_id: str,
        dry_run: bool = False,
    ) -> EvidenceProjectionReport:
        """Incrementally reconcile one document and all of its versions."""

        if not document_id:
            raise ValueError("document_id cannot be empty")
        started = perf_counter()
        rows = await self._load_eligible(
            workspace_id=workspace_id,
            document_id=document_id,
        )
        managed_ids = await self._load_document_evidence_ids(
            workspace_id=workspace_id,
            document_id=document_id,
        )
        await self._manager.ensure_collection() if not dry_run else None
        existing_points: dict[str, Any] = {}
        if not dry_run:
            for offset in range(0, len(managed_ids), self._batch_size):
                points = await self._client.retrieve(
                    collection_name=self._collection_name,
                    ids=[
                        _point_id(workspace_id, evidence_id)
                        for evidence_id in managed_ids[
                            offset : offset + self._batch_size
                        ]
                    ],
                    with_payload=True,
                    with_vectors=False,
                )
                existing_points.update(
                    {
                        str(point.payload.get("evidence_id")): point
                        for point in points
                        if point.payload and point.payload.get("evidence_id")
                    }
                )
        eligible_ids = {row.evidence_id for row in rows}
        delete_point_ids = [
            point.id
            for evidence_id, point in existing_points.items()
            if evidence_id not in eligible_ids
        ]
        return await self._project_rows(
            workspace_id=workspace_id,
            rows=rows,
            delete_point_ids=delete_point_ids,
            dry_run=dry_run,
            started=started,
        )

    async def delete_evidence(
        self,
        *,
        workspace_id: str,
        evidence_ids: list[str],
    ) -> int:
        normalized = tuple(dict.fromkeys(item for item in evidence_ids if item))
        if not normalized or not await self._client.collection_exists(
            self._collection_name
        ):
            return 0
        await self._client.delete(
            collection_name=self._collection_name,
            points_selector=qdrant_models.PointIdsList(
                points=[_point_id(workspace_id, evidence_id) for evidence_id in normalized]
            ),
            wait=True,
        )
        return len(normalized)

    async def _project_rows(
        self,
        *,
        workspace_id: str,
        rows: list[_ProjectionInput],
        delete_point_ids: list[Any],
        dry_run: bool,
        started: float,
    ) -> EvidenceProjectionReport:
        existing: dict[str, Any] = {}
        if not dry_run:
            for offset in range(0, len(rows), self._batch_size):
                points = await self._client.retrieve(
                    collection_name=self._collection_name,
                    ids=[
                        _point_id(workspace_id, row.evidence_id)
                        for row in rows[offset : offset + self._batch_size]
                    ],
                    with_payload=True,
                    with_vectors=False,
                )
                existing.update(
                    {
                        str(point.payload.get("evidence_id")): point.payload
                        for point in points
                        if point.payload
                    }
                )
        skipped = sum(
            1
            for row in rows
            if _is_current(existing.get(row.evidence_id), row, self._model)
        )
        pending = [
            row
            for row in rows
            if not _is_current(existing.get(row.evidence_id), row, self._model)
        ]
        embedded = 0
        upserted = 0
        failed = 0
        errors: list[str] = []
        for offset in range(0, len(pending), self._batch_size):
            batch = pending[offset : offset + self._batch_size]
            try:
                vectors = await embed_documents(
                    self._provider,
                    [row.search_text for row in batch],
                )
                if len(vectors) != len(batch) or any(
                    len(vector) != self._dimension for vector in vectors
                ):
                    raise DenseEvidenceUnavailable(
                        "embedding dimension or batch size mismatch"
                    )
                embedded += len(batch)
                if not dry_run:
                    await self._client.upsert(
                        collection_name=self._collection_name,
                        points=[
                            qdrant_models.PointStruct(
                                id=_point_id(workspace_id, row.evidence_id),
                                vector={
                                    DENSE_VECTOR_NAME: vector,
                                    SPARSE_BM25_VECTOR_NAME: qdrant_models.Document(
                                        text=row.search_text,
                                        model=BM25_MODEL_NAME,
                                    ),
                                },
                                payload={
                                    "workspace_id": workspace_id,
                                    "evidence_id": row.evidence_id,
                                    "version_id": row.version_id,
                                    "content_hash": row.content_hash,
                                    "search_text": row.search_text,
                                    "embedding_model": self._model,
                                    "bm25_model": BM25_MODEL_NAME,
                                    "embedding_dimension": self._dimension,
                                    "embedding_version": EMBEDDING_VERSION,
                                    "status": "active",
                                },
                            )
                            for row, vector in zip(batch, vectors, strict=True)
                        ],
                        wait=True,
                    )
                    upserted += len(batch)
            except Exception as error:
                failed += len(batch)
                errors.append(f"{type(error).__name__}: {error}")
        deleted = 0
        if not dry_run and not failed and delete_point_ids:
            try:
                await self._client.delete(
                    collection_name=self._collection_name,
                    points_selector=qdrant_models.PointIdsList(points=delete_point_ids),
                    wait=True,
                )
                deleted = len(delete_point_ids)
            except Exception as error:
                failed += len(delete_point_ids)
                errors.append(f"delete {type(error).__name__}: {error}")
        return EvidenceProjectionReport(
            workspace_id=workspace_id,
            eligible_evidence=len(rows),
            embedded=embedded,
            upserted=upserted,
            skipped=skipped,
            failed=failed,
            duration_ms=round((perf_counter() - started) * 1000),
            embedding_model=self._model,
            embedding_dimension=self._dimension,
            errors=tuple(errors),
            deleted=deleted,
            collection=self._collection_name,
        )

    async def _load_eligible(
        self,
        *,
        workspace_id: str,
        version_id: str | None = None,
        document_id: str | None = None,
    ) -> list[_ProjectionInput]:
        async with self._session_factory() as session:
            set_workspace_scope(session, workspace_id)
            statement = (
                select(
                    EntityEvidence,
                    KnowledgeVersion,
                    KnowledgeDocument,
                    KnowledgeSource,
                    KnowledgeEntity,
                    KnowledgeRelation,
                )
                .join(
                    KnowledgeVersion,
                    KnowledgeVersion.version_id == EntityEvidence.version_id,
                )
                .join(
                    KnowledgeDocument,
                    KnowledgeDocument.document_id == KnowledgeVersion.document_id,
                )
                .join(
                    KnowledgeSource,
                    KnowledgeSource.source_id == KnowledgeDocument.source_id,
                )
                .outerjoin(
                    KnowledgeEntity,
                    KnowledgeEntity.entity_id == EntityEvidence.entity_id,
                )
                .outerjoin(
                    KnowledgeRelation,
                    KnowledgeRelation.relation_id == EntityEvidence.relation_id,
                )
                .where(
                    EntityEvidence.workspace_id == workspace_id,
                    KnowledgeVersion.workspace_id == workspace_id,
                    KnowledgeDocument.workspace_id == workspace_id,
                    KnowledgeSource.workspace_id == workspace_id,
                    KnowledgeVersion.status == "active",
                    KnowledgeDocument.status == "active",
                    KnowledgeSource.status == "active",
                )
            )
            if version_id is not None:
                statement = statement.where(EntityEvidence.version_id == version_id)
            if document_id is not None:
                statement = statement.where(
                    KnowledgeDocument.document_id == document_id
                )
            result = await session.execute(statement)
            inputs: list[_ProjectionInput] = []
            for evidence, version, document, source, entity, relation in result.all():
                subject = (
                    entity.canonical_name
                    if entity
                    else relation.relation_type
                    if relation
                    else ""
                )
                search_text = (
                    f"{subject}\n{document.title}\n{evidence.evidence_text}".strip()
                )
                inputs.append(
                    _ProjectionInput(
                        evidence.evidence_id,
                        version.version_id,
                        evidence.content_hash,
                        search_text,
                    )
                )
            return inputs

    async def _load_document_evidence_ids(
        self,
        *,
        workspace_id: str,
        document_id: str,
    ) -> list[str]:
        async with self._session_factory() as session:
            set_workspace_scope(session, workspace_id)
            rows = await session.scalars(
                select(EntityEvidence.evidence_id)
                .join(
                    KnowledgeVersion,
                    KnowledgeVersion.version_id == EntityEvidence.version_id,
                )
                .where(
                    EntityEvidence.workspace_id == workspace_id,
                    KnowledgeVersion.workspace_id == workspace_id,
                    KnowledgeVersion.document_id == document_id,
                )
                .order_by(EntityEvidence.evidence_id)
            )
            return list(rows.all())


class DenseEvidenceRetriever:
    def __init__(
        self,
        repository: EvidenceRetrievalRepository,
        manager: QdrantClientManager,
        provider: EmbeddingProvider,
        *,
        model: str,
        dimension: int,
        telemetry: RetrievalTelemetry | None = None,
        collection_name: str = COLLECTION_NAME,
    ) -> None:
        self._repository = repository
        self._client = manager.client
        self._provider = provider
        self._model = model
        self._dimension = dimension
        self._collection_name = collection_name
        self._telemetry = telemetry or RetrievalTelemetry(enabled=False)

    async def search(
        self,
        *,
        workspace_id: str,
        query: str,
        top_k: int,
        version_id: str | None = None,
    ) -> list[DenseEvidenceRow]:
        started = perf_counter()
        try:
            with self._telemetry.span(
                "dense.retrieve",
                {
                    "top_k": top_k,
                    "embedding_model": self._model,
                    "query_length": len(query),
                },
            ) as span:
                embedding_started = perf_counter()
                vectors = await embed_queries(self._provider, [query])
                span.set_attribute(
                    "embedding_latency_ms",
                    round((perf_counter() - embedding_started) * 1000),
                )
            if len(vectors) != 1 or len(vectors[0]) != self._dimension:
                raise DenseEvidenceUnavailable("embedding dimension mismatch")
            must = [
                _match("workspace_id", workspace_id),
                _match("status", "active"),
                _match("embedding_model", self._model),
            ]
            if version_id is not None:
                must.append(_match("version_id", version_id))
            qdrant_started = perf_counter()
            response = await self._client.query_points(
                collection_name=self._collection_name,
                query=vectors[0],
                using=DENSE_VECTOR_NAME,
                query_filter=qdrant_models.Filter(must=must),
                limit=top_k,
                with_payload=True,
                with_vectors=False,
            )
            candidates = [
                (str(point.payload.get("evidence_id")), float(point.score))
                for point in response.points
                if point.payload and point.payload.get("evidence_id")
            ]
            hydrated = await self._repository.get_many(
                workspace_id=workspace_id,
                evidence_ids=[evidence_id for evidence_id, _ in candidates],
            )
            rows = [
                DenseEvidenceRow(hydrated[evidence_id], score, rank)
                for rank, (evidence_id, score) in enumerate(candidates, start=1)
                if evidence_id in hydrated
            ]
            if self._telemetry.enabled:
                span.set_attributes(
                    {
                        "qdrant_latency_ms": round(
                            (perf_counter() - qdrant_started) * 1000
                        ),
                        "candidate_count": len(rows),
                    }
                )
            return rows
        except DenseEvidenceUnavailable:
            raise
        except Exception as error:
            raise DenseEvidenceUnavailable(
                "Qdrant dense retrieval unavailable after "
                f"{round((perf_counter() - started) * 1000)}ms: "
                f"{type(error).__name__}: {error}"
            ) from error


class SparseBm25EvidenceRetriever:
    """Server-side sparse BM25 evidence retriever powered by Qdrant v1.21.0+ (`Qdrant/bm25` + Modifier.IDF).

    Replaces legacy PostgreSQL TSVECTOR / ts_rank_cd sparse retrieval.
    """

    def __init__(
        self,
        repository: EvidenceRetrievalRepository,
        manager: QdrantClientManager,
        *,
        collection_name: str = COLLECTION_NAME,
        bm25_model: str = BM25_MODEL_NAME,
        sparse_vector_name: str = SPARSE_BM25_VECTOR_NAME,
        telemetry: RetrievalTelemetry | None = None,
    ) -> None:
        self._repository = repository
        self._client = manager.client
        self._collection_name = collection_name
        self._bm25_model = bm25_model
        self._sparse_vector_name = sparse_vector_name
        self._telemetry = telemetry or RetrievalTelemetry(enabled=False)

    async def search(
        self,
        *,
        workspace_id: str,
        query: str,
        top_k: int,
        version_id: str | None = None,
    ) -> list[EvidenceRow]:
        if not query or not query.strip():
            return []
        must = [
            _match("workspace_id", workspace_id),
            _match("status", "active"),
        ]
        if version_id is not None:
            must.append(_match("version_id", version_id))
        with self._telemetry.span(
            "qdrant.bm25.retrieve",
            {"top_k": top_k, "bm25_model": self._bm25_model, "query_length": len(query)},
        ) as span:
            response = await self._client.query_points(
                collection_name=self._collection_name,
                query=qdrant_models.Document(text=query, model=self._bm25_model),
                using=self._sparse_vector_name,
                query_filter=qdrant_models.Filter(must=must),
                limit=top_k,
                with_payload=True,
                with_vectors=False,
            )
            candidates = [
                (str(point.payload.get("evidence_id")), float(point.score))
                for point in response.points
                if point.payload and point.payload.get("evidence_id")
            ]
            hydrated = await self._repository.get_many(
                workspace_id=workspace_id,
                evidence_ids=[eid for eid, _ in candidates],
            )
            rows = [
                EvidenceRow(
                    evidence=hydrated[eid].evidence,
                    document=hydrated[eid].document,
                    source=hydrated[eid].source,
                    version=hydrated[eid].version,
                    entity=hydrated[eid].entity,
                    relation=hydrated[eid].relation,
                    sparse_score=score,
                )
                for eid, score in candidates
                if eid in hydrated
            ]
            span.set_attribute("candidate_count", len(rows))
            return rows


class QdrantHybridEvidenceRetriever:
    """Native Qdrant server-side Dense + Sparse BM25 RRF fusion via Prefetch."""

    def __init__(
        self,
        repository: EvidenceRetrievalRepository,
        manager: QdrantClientManager,
        provider: EmbeddingProvider,
        *,
        model: str,
        dimension: int,
        collection_name: str = COLLECTION_NAME,
        bm25_model: str = BM25_MODEL_NAME,
    ) -> None:
        self._repository = repository
        self._client = manager.client
        self._provider = provider
        self._model = model
        self._dimension = dimension
        self._collection_name = collection_name
        self._bm25_model = bm25_model

    async def search(
        self,
        *,
        workspace_id: str,
        query: str,
        top_k: int,
        prefetch_limit: int = 40,
        version_id: str | None = None,
    ) -> list[DenseEvidenceRow]:
        vectors = await embed_queries(self._provider, [query])
        if len(vectors) != 1 or len(vectors[0]) != self._dimension:
            raise DenseEvidenceUnavailable("embedding dimension mismatch")
        must = [
            _match("workspace_id", workspace_id),
            _match("status", "active"),
        ]
        if version_id is not None:
            must.append(_match("version_id", version_id))
        q_filter = qdrant_models.Filter(must=must)
        response = await self._client.query_points(
            collection_name=self._collection_name,
            prefetch=[
                qdrant_models.Prefetch(
                    query=vectors[0],
                    using=DENSE_VECTOR_NAME,
                    filter=q_filter,
                    limit=prefetch_limit,
                ),
                qdrant_models.Prefetch(
                    query=qdrant_models.Document(text=query, model=self._bm25_model),
                    using=SPARSE_BM25_VECTOR_NAME,
                    filter=q_filter,
                    limit=prefetch_limit,
                ),
            ],
            query=qdrant_models.FusionQuery(fusion=qdrant_models.Fusion.RRF),
            limit=top_k,
            with_payload=True,
            with_vectors=False,
        )
        candidates = [
            (str(point.payload.get("evidence_id")), float(point.score))
            for point in response.points
            if point.payload and point.payload.get("evidence_id")
        ]
        hydrated = await self._repository.get_many(
            workspace_id=workspace_id,
            evidence_ids=[eid for eid, _ in candidates],
        )
        return [
            DenseEvidenceRow(hydrated[eid], score, rank)
            for rank, (eid, score) in enumerate(candidates, start=1)
            if eid in hydrated
        ]


async def validate_evidence_vector_index(
    session_factory: AsyncSessionFactory,
    manager: QdrantClientManager,
    *,
    workspace_id: str,
    model: str,
    version_id: str | None = None,
    collection_name: str = COLLECTION_NAME,
) -> EvidenceVectorConsistencyReport:
    builder = EvidenceVectorProjectionBuilder(
        session_factory,
        manager,
        _NoopEmbeddingProvider(),
        model=model,
        dimension=1,
        collection_name=collection_name,
    )
    eligible = await builder._load_eligible(
        workspace_id=workspace_id, version_id=version_id
    )
    expected = {row.evidence_id: row for row in eligible}
    actual_points = await _scroll_evidence_points(
        manager.client,
        workspace_id=workspace_id,
        version_id=version_id,
        collection_name=collection_name,
    )
    actual = {
        evidence_id: payload
        for evidence_id, (payload, _point_id_value) in actual_points.items()
    }
    missing = tuple(sorted(set(expected) - set(actual)))
    orphan = tuple(sorted(set(actual) - set(expected)))
    stale = tuple(
        sorted(
            evidence_id
            for evidence_id in set(expected) & set(actual)
            if not _is_current(actual[evidence_id], expected[evidence_id], model)
        )
    )
    return EvidenceVectorConsistencyReport(
        workspace_id, len(expected), len(actual), missing, orphan, stale
    )


async def _scroll_evidence_points(
    client: Any,
    *,
    workspace_id: str,
    version_id: str | None,
    collection_name: str = COLLECTION_NAME,
) -> dict[str, tuple[dict[str, Any], Any]]:
    points: list[Any] = []
    offset = None
    payload_filters = [_match("workspace_id", workspace_id)]
    if version_id is not None:
        payload_filters.append(_match("version_id", version_id))
    while True:
        batch, offset = await client.scroll(
            collection_name=collection_name,
            scroll_filter=qdrant_models.Filter(must=payload_filters),
            limit=256,
            offset=offset,
            with_payload=True,
            with_vectors=False,
        )
        points.extend(batch)
        if offset is None:
            break
    return {
        str(point.payload.get("evidence_id")): (point.payload, point.id)
        for point in points
        if point.payload and point.payload.get("evidence_id")
    }


class _NoopEmbeddingProvider:
    async def embed(self, texts: Any) -> list[list[float]]:
        return [[0.0] for _ in texts]


def _point_id(workspace_id: str, evidence_id: str) -> str:
    return str(uuid5(NAMESPACE_URL, f"artifex-evidence:{workspace_id}:{evidence_id}"))


def _is_current(
    payload: dict[str, Any] | None, row: _ProjectionInput, model: str
) -> bool:
    return bool(
        payload
        and payload.get("evidence_id") == row.evidence_id
        and payload.get("content_hash") == row.content_hash
        and payload.get("version_id") == row.version_id
        and payload.get("embedding_model") == model
        and payload.get("embedding_version") == EMBEDDING_VERSION
        and payload.get("status") == "active"
    )


def _match(key: str, value: str) -> qdrant_models.FieldCondition:
    return qdrant_models.FieldCondition(
        key=key, match=qdrant_models.MatchValue(value=value)
    )


def _match_filter(key: str, value: str) -> qdrant_models.Filter:
    return qdrant_models.Filter(must=[_match(key, value)])


__all__ = [
    "BM25_MODEL_NAME",
    "COLLECTION_NAME",
    "DENSE_VECTOR_NAME",
    "DenseEvidenceRetriever",
    "DenseEvidenceRow",
    "DenseEvidenceUnavailable",
    "EvidenceProjectionReport",
    "EvidenceQdrantIndexManager",
    "EvidenceVectorConsistencyReport",
    "EvidenceVectorProjectionBuilder",
    "EMBEDDING_VERSION",
    "QdrantHybridEvidenceRetriever",
    "SPARSE_BM25_VECTOR_NAME",
    "SparseBm25EvidenceRetriever",
    "validate_evidence_vector_index",
]
