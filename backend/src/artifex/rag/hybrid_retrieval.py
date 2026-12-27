"""Hybrid evidence retrieval using sparse/dense recall and RRF."""

from __future__ import annotations

from dataclasses import dataclass, replace
import logging

from artifex.storage.postgres.evidence_retrieval import (
    EvidenceRetrievalRepository,
    EvidenceRow,
)
from artifex.storage.qdrant.evidence import (
    DenseEvidenceRetriever,
    DenseEvidenceRow,
    SparseBm25EvidenceRetriever,
)
from artifex.rag.telemetry import RetrievalTelemetry

logger = logging.getLogger(__name__)


class HybridEvidenceUnavailable(RuntimeError):
    """Raised when neither retrieval branch can produce candidates."""


@dataclass(frozen=True, slots=True)
class HybridCandidate:
    evidence_id: str
    row: EvidenceRow
    sparse_rank: int | None
    sparse_score: float | None
    dense_rank: int | None
    dense_score: float | None
    rrf_score: float
    rrf_rank: int | None = None
    rerank_raw_score: float | None = None
    rerank_score: float | None = None
    rerank_rank: int | None = None
    policy_score: float | None = None
    policy_metadata: dict[str, object] | None = None


@dataclass(frozen=True, slots=True)
class HybridSearchResult:
    candidates: list[HybridCandidate]
    degraded_mode: str | None
    sparse_candidate_count: int
    dense_candidate_count: int
    union_candidate_count: int
    overlap_count: int


class HybridEvidenceRetriever:
    """Combine Qdrant sparse BM25 and dense retrieval branches with RRF.

    Both branches return database-hydrated rows, so fusion never trusts a
    Qdrant payload directly and does not repeat the same hydration query.
    """

    def __init__(
        self,
        repository: EvidenceRetrievalRepository,
        dense_retriever: DenseEvidenceRetriever,
        *,
        sparse_retriever: SparseBm25EvidenceRetriever | None = None,
        sparse_top_k: int = 20,
        dense_top_k: int = 20,
        rrf_k: int = 60,
        sparse_weight: float = 3.0,
        dense_weight: float = 1.0,
        sparse_anchor_k: int = 5,
        telemetry: RetrievalTelemetry | None = None,
    ) -> None:
        if min(sparse_top_k, dense_top_k, rrf_k) < 1:
            raise ValueError("hybrid retrieval limits and rrf_k must be positive")
        if min(sparse_weight, dense_weight) <= 0:
            raise ValueError("hybrid retrieval weights must be positive")
        if sparse_anchor_k < 0:
            raise ValueError("hybrid sparse anchor must be non-negative")
        self._repository = repository
        self._sparse_retriever = sparse_retriever
        self._dense_retriever = dense_retriever
        self._sparse_top_k = sparse_top_k
        self._dense_top_k = dense_top_k
        self._rrf_k = rrf_k
        self._sparse_weight = sparse_weight
        self._dense_weight = dense_weight
        self._sparse_anchor_k = sparse_anchor_k
        self._telemetry = telemetry or RetrievalTelemetry(enabled=False)

    async def search(
        self,
        *,
        workspace_id: str,
        query: str,
        top_k: int,
        version_id: str | None = None,
    ) -> HybridSearchResult:
        # Both branches hydrate through the same request-scoped AsyncSession.
        # SQLAlchemy does not permit concurrent provisioning/execute calls on
        # one session; run the independent remote/database phases in order so
        # a healthy dense branch is not falsely downgraded to sparse_only.
        if self._sparse_retriever is None:
            sparse_result: object = RuntimeError(
                "sparse BM25 retriever is not configured"
            )
        else:
            try:
                sparse_result = await self._sparse_retriever.search(
                    workspace_id=workspace_id,
                    query=query,
                    top_k=self._sparse_top_k,
                    version_id=version_id,
                )
            except Exception as error:
                sparse_result = error
        release_read = getattr(self._repository, "release_read_transaction", None)
        if callable(release_read):
            try:
                await release_read()
            except Exception as error:
                if not isinstance(sparse_result, BaseException):
                    sparse_result = error
        try:
            dense_result = await self._dense_retriever.search(
                workspace_id=workspace_id,
                query=query,
                top_k=self._dense_top_k,
                version_id=version_id,
            )
        except Exception as error:
            dense_result = error
        # Dense retrieval hydrates Qdrant candidates back through PostgreSQL.
        # Detach those immutable rows and release that second read transaction
        # before reranking, graph expansion, or any other external wait.
        if callable(release_read):
            try:
                await release_read()
            except Exception as error:
                if not isinstance(dense_result, BaseException):
                    dense_result = error

        sparse_rows: list[EvidenceRow] = (
            [] if isinstance(sparse_result, BaseException) else sparse_result
        )
        dense_rows: list[DenseEvidenceRow] = (
            [] if isinstance(dense_result, BaseException) else dense_result
        )
        if isinstance(sparse_result, BaseException):
            logger.error(
                "hybrid_sparse_retrieval_failed workspace_id=%s error_type=%s error=%s",
                workspace_id,
                type(sparse_result).__name__,
                sparse_result,
                exc_info=sparse_result,
            )
        if isinstance(dense_result, BaseException):
            logger.error(
                "hybrid_dense_retrieval_failed workspace_id=%s error_type=%s error=%s",
                workspace_id,
                type(dense_result).__name__,
                dense_result,
                exc_info=dense_result,
            )
        if isinstance(sparse_result, BaseException) and isinstance(
            dense_result, BaseException
        ):
            raise HybridEvidenceUnavailable(
                "sparse and dense evidence retrieval are unavailable: "
                f"sparse={type(sparse_result).__name__}, dense={type(dense_result).__name__}"
            ) from sparse_result

        with self._telemetry.span(
            "rrf.fusion",
            {
                "sparse_candidate_count": len(sparse_rows),
                "dense_candidate_count": len(dense_rows),
                "rrf_k": self._rrf_k,
            },
        ) as rrf_span:
            sparse_ids = {row.evidence_id for row in sparse_rows}
            dense_ids = {item.row.evidence_id for item in dense_rows}
            authoritative = {row.evidence_id: row for row in sparse_rows}
            authoritative.update(
                {item.row.evidence_id: item.row for item in dense_rows}
            )

            sparse_ranks = {
                row.evidence_id: rank for rank, row in enumerate(sparse_rows, start=1)
            }
            dense_ranks = {item.row.evidence_id: item.dense_rank for item in dense_rows}
            dense_scores = {
                item.row.evidence_id: item.dense_score for item in dense_rows
            }
            candidates: list[HybridCandidate] = []
            for evidence_id in set(sparse_ids) | set(dense_ids):
                row = authoritative.get(evidence_id)
                if row is None:
                    continue
                sparse_rank = sparse_ranks.get(evidence_id)
                dense_rank = dense_ranks.get(evidence_id)
                candidates.append(
                    HybridCandidate(
                        evidence_id=evidence_id,
                        row=row,
                        sparse_rank=sparse_rank,
                        sparse_score=getattr(row, "sparse_score", None),
                        dense_rank=dense_rank,
                        dense_score=dense_scores.get(evidence_id),
                        rrf_score=(
                            self._sparse_weight / (self._rrf_k + sparse_rank)
                            if sparse_rank is not None
                            else 0.0
                        )
                        + (
                            self._dense_weight / (self._rrf_k + dense_rank)
                            if dense_rank is not None
                            else 0.0
                        ),
                    )
                )
            candidates.sort(
                key=lambda item: (
                    -item.rrf_score,
                    -(item.sparse_rank is not None and item.dense_rank is not None),
                    item.dense_rank if item.dense_rank is not None else 10**9,
                    item.sparse_rank if item.sparse_rank is not None else 10**9,
                    item.evidence_id,
                )
            )
            anchor_ids = [
                row.evidence_id
                for row in sparse_rows[: min(self._sparse_anchor_k, top_k)]
                if row.evidence_id in authoritative
            ]
            anchor_id_set = set(anchor_ids)
            candidate_by_id = {item.evidence_id: item for item in candidates}
            candidates = [candidate_by_id[item] for item in anchor_ids] + [
                item for item in candidates if item.evidence_id not in anchor_id_set
            ]
            candidates = [
                replace(candidate, rrf_rank=rank)
                for rank, candidate in enumerate(candidates[:top_k], start=1)
            ]
            rrf_span.set_attributes(
                {
                    "union_count": len(sparse_ids | dense_ids),
                    "overlap_count": len(sparse_ids & dense_ids),
                    "sparse_anchor_count": len(anchor_ids),
                }
            )
        degraded_mode = None
        if isinstance(dense_result, BaseException):
            degraded_mode = "sparse_only"
        elif isinstance(sparse_result, BaseException):
            degraded_mode = "dense_only"
        return HybridSearchResult(
            candidates=candidates,
            degraded_mode=degraded_mode,
            sparse_candidate_count=len(sparse_rows),
            dense_candidate_count=len(dense_rows),
            union_candidate_count=len(sparse_ids | dense_ids),
            overlap_count=len(sparse_ids & dense_ids),
        )


__all__ = [
    "HybridCandidate",
    "HybridEvidenceRetriever",
    "HybridEvidenceUnavailable",
    "HybridSearchResult",
]
