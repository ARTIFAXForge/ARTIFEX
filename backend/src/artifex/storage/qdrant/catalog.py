"""Rebuildable semantic indexes for published domain catalog projections."""

from __future__ import annotations

import asyncio
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from enum import StrEnum
from typing import Any
from uuid import NAMESPACE_URL, uuid5

from qdrant_client.http import models as qdrant_models

from artifex.llm import EmbeddingProvider, embed_documents, embed_queries
from artifex.storage.qdrant.database import QdrantClientManager


class CatalogCorpus(StrEnum):
    JOB = "job"
    SKILL = "skill"
    ECOSYSTEM = "ecosystem"


GLOBAL_CATALOG_SCOPE = "global"
CATALOG_PROJECTION_VERSION = "domain-catalog-bm25-v2"
CATALOG_DENSE_VECTOR_NAME = "dense"
CATALOG_BM25_VECTOR_NAME = "bm25"
CATALOG_BM25_MODEL = "Qdrant/bm25"


class CatalogSemanticUnavailable(RuntimeError):
    """The derived semantic catalog cannot safely serve a request."""


@dataclass(frozen=True, slots=True)
class CatalogDocument:
    corpus: CatalogCorpus
    workspace_id: str
    document_id: str
    text: str
    content_hash: str
    version_id: str | None = None
    metadata: Mapping[str, Any] = field(default_factory=dict)


@dataclass(frozen=True, slots=True)
class CatalogHit:
    document_id: str
    version_id: str | None
    content_hash: str
    score: float
    rank: int
    metadata: Mapping[str, Any] = field(default_factory=dict)


class CatalogSemanticIndex:
    """Keep Job, Skill and ecosystem vectors in physically separate collections."""

    def __init__(
        self,
        manager: QdrantClientManager,
        provider: EmbeddingProvider,
        *,
        model: str,
        dimension: int,
        collections: Mapping[CatalogCorpus, str],
        batch_size: int = 64,
        query_concurrency: int = 8,
    ) -> None:
        if dimension < 1:
            raise ValueError("catalog embedding dimension must be positive")
        if batch_size < 1 or query_concurrency < 1:
            raise ValueError("catalog embedding limits must be positive")
        if set(collections) != set(CatalogCorpus):
            raise ValueError("catalog collections must cover every corpus")
        if len(set(collections.values())) != len(CatalogCorpus):
            raise ValueError("catalog corpora must use separate collections")
        self._client = manager.client
        self._provider = provider
        self._model = model
        self._dimension = dimension
        self._collections = dict(collections)
        self._batch_size = batch_size
        self._query_concurrency = query_concurrency

    async def upsert(self, documents: Sequence[CatalogDocument]) -> int:
        if not documents:
            return 0
        corpus = documents[0].corpus
        if any(document.corpus is not corpus for document in documents):
            raise ValueError("one catalog upsert batch cannot mix corpora")
        await self._ensure_collection(corpus)
        vectors: list[list[float]] = []
        for offset in range(0, len(documents), self._batch_size):
            batch = documents[offset : offset + self._batch_size]
            vectors.extend(
                await embed_documents(
                    self._provider,
                    [document.text for document in batch],
                )
            )
        await self._upsert_vectors(documents, vectors)
        return len(documents)

    async def upsert_vectors(
        self,
        documents: Sequence[CatalogDocument],
        vectors: Sequence[Sequence[float]],
    ) -> int:
        if not documents:
            return 0
        corpus = documents[0].corpus
        if any(document.corpus is not corpus for document in documents):
            raise ValueError("one catalog upsert batch cannot mix corpora")
        await self._ensure_collection(corpus)
        await self._upsert_vectors(documents, vectors)
        return len(documents)

    async def _upsert_vectors(
        self,
        documents: Sequence[CatalogDocument],
        vectors: Sequence[Sequence[float]],
    ) -> None:
        if len(vectors) != len(documents) or any(
            len(vector) != self._dimension for vector in vectors
        ):
            raise CatalogSemanticUnavailable(
                "catalog embedding batch size or dimension mismatch"
            )
        corpus = documents[0].corpus
        points = [
            qdrant_models.PointStruct(
                id=_point_id(document.corpus, document.workspace_id, document.document_id),
                vector={
                    CATALOG_DENSE_VECTOR_NAME: list(vector),
                    CATALOG_BM25_VECTOR_NAME: qdrant_models.Document(
                        text=document.text,
                        model=CATALOG_BM25_MODEL,
                    ),
                },
                payload={
                    "corpus": document.corpus.value,
                    "workspace_id": document.workspace_id,
                    "document_id": document.document_id,
                    "version_id": document.version_id,
                    "content_hash": document.content_hash,
                    "search_text": document.text,
                    "embedding_model": self._model,
                    "bm25_model": CATALOG_BM25_MODEL,
                    "projection_version": CATALOG_PROJECTION_VERSION,
                    "status": "active",
                    "metadata": dict(document.metadata),
                },
            )
            for document, vector in zip(documents, vectors, strict=True)
        ]
        try:
            for offset in range(0, len(points), self._batch_size):
                await self._client.upsert(
                    collection_name=self._collections[corpus],
                    points=points[offset : offset + self._batch_size],
                    wait=True,
                )
        except CatalogSemanticUnavailable:
            raise
        except Exception as error:
            raise CatalogSemanticUnavailable(
                f"catalog projection failed: {type(error).__name__}"
            ) from error

    async def delete(
        self,
        *,
        corpus: CatalogCorpus,
        workspace_id: str,
        document_ids: Sequence[str],
    ) -> int:
        normalized = tuple(dict.fromkeys(value for value in document_ids if value))
        collection = self._collections[corpus]
        if not normalized or not await self._client.collection_exists(collection):
            return 0
        try:
            await self._client.delete(
                collection_name=collection,
                points_selector=qdrant_models.PointIdsList(
                    points=[
                        _point_id(corpus, workspace_id, document_id)
                        for document_id in normalized
                    ]
                ),
                wait=True,
            )
        except Exception as error:
            raise CatalogSemanticUnavailable(
                f"catalog delete failed: {type(error).__name__}"
            ) from error
        return len(normalized)

    async def delete_stale(
        self,
        *,
        corpus: CatalogCorpus,
        workspace_id: str,
        active_document_ids: Sequence[str],
    ) -> int:
        """Delete workspace points absent from an authoritative PG snapshot."""

        collection = self._collections[corpus]
        active = {value for value in active_document_ids if value}
        stale: set[str] = set()
        offset: Any | None = None
        seen_offsets: set[str] = set()
        try:
            if not await self._client.collection_exists(collection):
                return 0
            while True:
                points, next_offset = await self._client.scroll(
                    collection_name=collection,
                    scroll_filter=qdrant_models.Filter(
                        must=[
                            _match("corpus", corpus.value),
                            _match("workspace_id", workspace_id),
                        ]
                    ),
                    limit=self._batch_size,
                    offset=offset,
                    with_payload=True,
                    with_vectors=False,
                )
                for point in points:
                    payload = point.payload or {}
                    document_id = payload.get("document_id")
                    if isinstance(document_id, str) and document_id not in active:
                        stale.add(document_id)
                if next_offset is None:
                    break
                offset_key = repr(next_offset)
                if offset_key in seen_offsets:
                    raise CatalogSemanticUnavailable(
                        "catalog scroll returned a repeated offset"
                    )
                seen_offsets.add(offset_key)
                offset = next_offset
        except CatalogSemanticUnavailable:
            raise
        except Exception as error:
            raise CatalogSemanticUnavailable(
                f"catalog reconciliation failed: {type(error).__name__}"
            ) from error
        if not stale:
            return 0
        return await self.delete(
            corpus=corpus,
            workspace_id=workspace_id,
            document_ids=tuple(sorted(stale)),
        )

    async def search(
        self,
        *,
        corpus: CatalogCorpus,
        workspace_id: str,
        query: str,
        top_k: int,
        allowed_document_ids: Sequence[str] | None = None,
    ) -> tuple[CatalogHit, ...]:
        if top_k < 1:
            raise ValueError("catalog top_k must be positive")
        if not query.strip():
            return ()
        try:
            vectors = await embed_queries(self._provider, [query])
            if len(vectors) != 1 or len(vectors[0]) != self._dimension:
                raise CatalogSemanticUnavailable("catalog query dimension mismatch")
            must: list[Any] = [
                _match("workspace_id", workspace_id),
                _match("embedding_model", self._model),
                _match("projection_version", CATALOG_PROJECTION_VERSION),
                _match("status", "active"),
            ]
            if allowed_document_ids is not None:
                point_ids = [
                    _point_id(corpus, workspace_id, document_id)
                    for document_id in dict.fromkeys(allowed_document_ids)
                ]
                if not point_ids:
                    return ()
                must.append(qdrant_models.HasIdCondition(has_id=point_ids))
            response = await self._client.query_points(
                collection_name=self._collections[corpus],
                query=vectors[0],
                using=CATALOG_DENSE_VECTOR_NAME,
                query_filter=qdrant_models.Filter(must=must),
                limit=top_k,
                with_payload=True,
                with_vectors=False,
            )
        except CatalogSemanticUnavailable:
            raise
        except Exception as error:
            raise CatalogSemanticUnavailable(
                f"catalog search failed: {type(error).__name__}"
            ) from error
        return _hits(response.points)

    async def search_bm25(
        self,
        *,
        corpus: CatalogCorpus,
        workspace_id: str,
        query: str,
        top_k: int,
        allowed_document_ids: Sequence[str] | None = None,
    ) -> tuple[CatalogHit, ...]:
        """Server-side sparse BM25 search inside Qdrant v1.21.0+."""
        if top_k < 1:
            raise ValueError("catalog top_k must be positive")
        if not query.strip():
            return ()
        must: list[Any] = [
            _match("workspace_id", workspace_id),
            _match("projection_version", CATALOG_PROJECTION_VERSION),
            _match("status", "active"),
        ]
        if allowed_document_ids is not None:
            point_ids = [
                _point_id(corpus, workspace_id, document_id)
                for document_id in dict.fromkeys(allowed_document_ids)
            ]
            if not point_ids:
                return ()
            must.append(qdrant_models.HasIdCondition(has_id=point_ids))
        try:
            response = await self._client.query_points(
                collection_name=self._collections[corpus],
                query=qdrant_models.Document(text=query, model=CATALOG_BM25_MODEL),
                using=CATALOG_BM25_VECTOR_NAME,
                query_filter=qdrant_models.Filter(must=must),
                limit=top_k,
                with_payload=True,
                with_vectors=False,
            )
        except Exception as error:
            raise CatalogSemanticUnavailable(
                f"catalog bm25 search failed: {type(error).__name__}"
            ) from error
        return _hits(response.points)

    async def search_hybrid(
        self,
        *,
        corpus: CatalogCorpus,
        workspace_id: str,
        query: str,
        top_k: int,
        prefetch_limit: int = 40,
        allowed_document_ids: Sequence[str] | None = None,
    ) -> tuple[CatalogHit, ...]:
        """Native Qdrant RRF fusion combining dense vector + sparse BM25."""
        if top_k < 1:
            raise ValueError("catalog top_k must be positive")
        if not query.strip():
            return ()
        try:
            vectors = await embed_queries(self._provider, [query])
            if len(vectors) != 1 or len(vectors[0]) != self._dimension:
                raise CatalogSemanticUnavailable("catalog query dimension mismatch")
            must: list[Any] = [
                _match("workspace_id", workspace_id),
                _match("embedding_model", self._model),
                _match("projection_version", CATALOG_PROJECTION_VERSION),
                _match("status", "active"),
            ]
            if allowed_document_ids is not None:
                point_ids = [
                    _point_id(corpus, workspace_id, document_id)
                    for document_id in dict.fromkeys(allowed_document_ids)
                ]
                if not point_ids:
                    return ()
                must.append(qdrant_models.HasIdCondition(has_id=point_ids))
            q_filter = qdrant_models.Filter(must=must)
            response = await self._client.query_points(
                collection_name=self._collections[corpus],
                prefetch=[
                    qdrant_models.Prefetch(
                        query=vectors[0],
                        using=CATALOG_DENSE_VECTOR_NAME,
                        filter=q_filter,
                        limit=prefetch_limit,
                    ),
                    qdrant_models.Prefetch(
                        query=qdrant_models.Document(text=query, model=CATALOG_BM25_MODEL),
                        using=CATALOG_BM25_VECTOR_NAME,
                        filter=q_filter,
                        limit=prefetch_limit,
                    ),
                ],
                query=qdrant_models.FusionQuery(fusion=qdrant_models.Fusion.RRF),
                limit=top_k,
                with_payload=True,
                with_vectors=False,
            )
        except CatalogSemanticUnavailable:
            raise
        except Exception as error:
            raise CatalogSemanticUnavailable(
                f"catalog hybrid search failed: {type(error).__name__}"
            ) from error
        return _hits(response.points)

    async def neighbor_pairs(
        self,
        *,
        corpus: CatalogCorpus,
        workspace_id: str,
        document_ids: Sequence[str],
        top_k: int,
        source_document_ids: Sequence[str] | None = None,
    ) -> tuple[tuple[str, str], ...]:
        """Return bounded ANN pairs; callers still own deterministic decisions."""

        normalized = tuple(dict.fromkeys(value for value in document_ids if value))
        if len(normalized) < 2:
            return ()
        allowed = set(normalized)
        sources = (
            tuple(
                value
                for value in dict.fromkeys(source_document_ids)
                if value in allowed
            )
            if source_document_ids is not None
            else normalized
        )
        if not sources:
            return ()
        semaphore = asyncio.Semaphore(self._query_concurrency)

        async def one(document_id: str) -> tuple[tuple[str, str], ...]:
            async with semaphore:
                try:
                    response = await self._client.query_points(
                        collection_name=self._collections[corpus],
                        query=_point_id(corpus, workspace_id, document_id),
                        using=CATALOG_DENSE_VECTOR_NAME,
                        query_filter=qdrant_models.Filter(
                            must=[
                                _match("workspace_id", workspace_id),
                                _match("embedding_model", self._model),
                                _match(
                                    "projection_version", CATALOG_PROJECTION_VERSION
                                ),
                                _match("status", "active"),
                                qdrant_models.HasIdCondition(
                                    has_id=[
                                        _point_id(corpus, workspace_id, value)
                                        for value in normalized
                                    ]
                                ),
                            ]
                        ),
                        limit=min(top_k + 1, len(normalized)),
                        with_payload=True,
                        with_vectors=False,
                    )
                except Exception as error:
                    raise CatalogSemanticUnavailable(
                        f"catalog neighbor search failed: {type(error).__name__}"
                    ) from error
                pairs = []
                for point in response.points:
                    payload = point.payload or {}
                    neighbor = payload.get("document_id")
                    if (
                        isinstance(neighbor, str)
                        and neighbor in allowed
                        and neighbor != document_id
                    ):
                        pairs.append(tuple(sorted((document_id, neighbor))))
                return tuple(pairs)

        pair_groups = await asyncio.gather(*(one(value) for value in sources))
        return tuple(sorted({pair for group in pair_groups for pair in group}))

    async def get_vectors(
        self,
        documents: Sequence[CatalogDocument],
    ) -> dict[str, list[float]]:
        if not documents:
            return {}
        corpus = documents[0].corpus
        if any(document.corpus is not corpus for document in documents):
            raise ValueError("one vector lookup cannot mix catalog corpora")
        collection = self._collections[corpus]
        if not await self._client.collection_exists(collection):
            return {}
        by_id = {document.document_id: document for document in documents}
        found: dict[str, list[float]] = {}
        try:
            for offset in range(0, len(documents), self._batch_size):
                batch = documents[offset : offset + self._batch_size]
                points = await self._client.retrieve(
                    collection_name=collection,
                    ids=[
                        _point_id(corpus, item.workspace_id, item.document_id)
                        for item in batch
                    ],
                    with_payload=True,
                    with_vectors=True,
                )
                for point in points:
                    payload = point.payload or {}
                    document_id = payload.get("document_id")
                    document = by_id.get(document_id)
                    raw_vector = point.vector
                    vector = (
                        raw_vector.get(CATALOG_DENSE_VECTOR_NAME)
                        if isinstance(raw_vector, dict)
                        else raw_vector
                    )
                    if (
                        document is None
                        or payload.get("content_hash") != document.content_hash
                        or payload.get("embedding_model") != self._model
                        or payload.get("projection_version")
                        != CATALOG_PROJECTION_VERSION
                        or not isinstance(vector, list)
                        or len(vector) != self._dimension
                    ):
                        continue
                    found[document.document_id] = [float(value) for value in vector]
        except Exception as error:
            raise CatalogSemanticUnavailable(
                f"catalog vector lookup failed: {type(error).__name__}"
            ) from error
        return found

    async def _ensure_collection(self, corpus: CatalogCorpus) -> None:
        collection = self._collections[corpus]
        try:
            exists = await self._client.collection_exists(collection)
            if not exists:
                try:
                    await self._client.create_collection(
                        collection_name=collection,
                        vectors_config={
                            CATALOG_DENSE_VECTOR_NAME: qdrant_models.VectorParams(
                                size=self._dimension,
                                distance=qdrant_models.Distance.COSINE,
                            )
                        },
                        sparse_vectors_config={
                            CATALOG_BM25_VECTOR_NAME: qdrant_models.SparseVectorParams(
                                modifier=qdrant_models.Modifier.IDF,
                            )
                        },
                        on_disk_payload=True,
                    )
                except Exception:
                    if not await self._client.collection_exists(collection):
                        raise
            info = await self._client.get_collection(collection)
            raw_vectors = info.config.params.vectors
            config = (
                raw_vectors.get(CATALOG_DENSE_VECTOR_NAME)
                if isinstance(raw_vectors, dict)
                else raw_vectors
            )
            if (
                getattr(config, "size", None) != self._dimension
                or getattr(config, "distance", None)
                != qdrant_models.Distance.COSINE
            ):
                raise CatalogSemanticUnavailable(
                    f"catalog collection {collection!r} has incompatible vectors"
                )
            raw_sparse = getattr(info.config.params, "sparse_vectors", None) or {}
            if not isinstance(raw_sparse, dict) or CATALOG_BM25_VECTOR_NAME not in raw_sparse:
                raise CatalogSemanticUnavailable(
                    f"catalog collection {collection!r} is missing sparse BM25 config"
                )
            for field_name in (
                "workspace_id",
                "embedding_model",
                "projection_version",
                "status",
            ):
                try:
                    await self._client.create_payload_index(
                        collection_name=collection,
                        field_name=field_name,
                        field_schema=qdrant_models.PayloadSchemaType.KEYWORD,
                        wait=True,
                    )
                except Exception:
                    pass
        except CatalogSemanticUnavailable:
            raise
        except Exception as error:
            raise CatalogSemanticUnavailable(
                f"catalog collection unavailable: {type(error).__name__}"
            ) from error


def _point_id(corpus: CatalogCorpus, workspace_id: str, document_id: str) -> str:
    return str(
        uuid5(
            NAMESPACE_URL,
            f"artifex-catalog:{corpus.value}:{workspace_id}:{document_id}",
        )
    )


def _match(key: str, value: str) -> qdrant_models.FieldCondition:
    return qdrant_models.FieldCondition(
        key=key,
        match=qdrant_models.MatchValue(value=value),
    )


def _hits(points: Sequence[Any]) -> tuple[CatalogHit, ...]:
    hits: list[CatalogHit] = []
    for rank, point in enumerate(points, start=1):
        payload = point.payload or {}
        document_id = payload.get("document_id")
        content_hash = payload.get("content_hash")
        if not isinstance(document_id, str) or not isinstance(content_hash, str):
            continue
        metadata = payload.get("metadata")
        hits.append(
            CatalogHit(
                document_id=document_id,
                version_id=(
                    payload.get("version_id")
                    if isinstance(payload.get("version_id"), str)
                    else None
                ),
                content_hash=content_hash,
                score=float(point.score),
                rank=rank,
                metadata=metadata if isinstance(metadata, Mapping) else {},
            )
        )
    return tuple(hits)


__all__ = [
    "CATALOG_PROJECTION_VERSION",
    "GLOBAL_CATALOG_SCOPE",
    "CatalogCorpus",
    "CatalogDocument",
    "CatalogHit",
    "CatalogSemanticIndex",
    "CatalogSemanticUnavailable",
]
