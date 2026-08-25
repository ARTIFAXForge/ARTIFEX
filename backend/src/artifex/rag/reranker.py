"""Cross-encoder reranking for already-retrieved evidence candidates."""

from __future__ import annotations

import asyncio
from dataclasses import dataclass, replace
from functools import partial
from time import perf_counter
from typing import Protocol, Sequence

from loguru import logger

from artifex.rag.hybrid_retrieval import HybridCandidate


@dataclass(frozen=True, slots=True)
class RerankDocument:
    evidence_id: str
    text: str


@dataclass(frozen=True, slots=True)
class RerankResult:
    evidence_id: str
    raw_score: float | None
    score: float
    rank: int


class RerankerProvider(Protocol):
    async def rerank(
        self,
        *,
        query: str,
        documents: list[RerankDocument],
        top_k: int,
    ) -> list[RerankResult]: ...


class BGERerankerProvider:
    """Lazy, process-local FlagEmbedding provider.

    Loading is deferred until the first enabled search so a missing model or
    optional dependency degrades Evidence Retrieval instead of preventing the
    whole ARTIFEX application from starting.
    """

    def __init__(
        self,
        *,
        model_name: str,
        batch_size: int,
        use_fp16: bool,
        timeout_ms: int,
    ) -> None:
        if batch_size < 1 or timeout_ms < 1:
            raise ValueError("reranker batch size and timeout must be positive")
        self.model_name = model_name
        self.batch_size = batch_size
        self.use_fp16 = use_fp16
        self.timeout_ms = timeout_ms
        self._model = None
        self._load_lock = asyncio.Lock()
        self._load_task: asyncio.Task | None = None

    async def _get_model(self):
        if self._model is not None:
            return self._model
        async with self._load_lock:
            if self._load_task is None:
                self._load_task = asyncio.create_task(asyncio.to_thread(self._load_model))
            load_task = self._load_task
        self._model = await asyncio.shield(load_task)
        return self._model

    async def warmup(self) -> None:
        """Load the model once before a controlled batch or service warmup."""
        await self._get_model()

    def _load_model(self):
        try:
            from FlagEmbedding import FlagReranker
        except ImportError as error:
            raise RuntimeError("FlagEmbedding is not installed") from error
        use_fp16 = self.use_fp16
        try:
            import torch

            use_fp16 = use_fp16 and bool(torch.cuda.is_available())
        except ImportError:
            use_fp16 = False
        logger.info(
            "Loading evidence reranker model={} fp16={}",
            self.model_name,
            use_fp16,
        )
        return FlagReranker(self.model_name, use_fp16=use_fp16)

    async def rerank(
        self,
        *,
        query: str,
        documents: list[RerankDocument],
        top_k: int,
    ) -> list[RerankResult]:
        if top_k < 1:
            raise ValueError("top_k must be positive")
        if not documents:
            return []
        try:
            model = await asyncio.wait_for(
                self._get_model(), timeout=self.timeout_ms / 1000
            )
        except asyncio.TimeoutError:
            raise TimeoutError(f"evidence reranker timed out after {self.timeout_ms}ms") from None
        pairs = [[query, document.text] for document in documents]
        started = perf_counter()
        try:
            scores = await asyncio.wait_for(
                asyncio.to_thread(
                    partial(
                        model.compute_score,
                        pairs,
                        batch_size=self.batch_size,
                        normalize=True,
                    )
                ),
                timeout=self.timeout_ms / 1000,
            )
        except asyncio.TimeoutError:
            raise TimeoutError(f"evidence reranker timed out after {self.timeout_ms}ms") from None
        logger.debug(
            "Evidence reranker scored count={} latency_ms={}",
            len(documents),
            round((perf_counter() - started) * 1000),
        )
        if isinstance(scores, (float, int)) and len(documents) == 1:
            scores = [scores]
        if not isinstance(scores, Sequence) or len(scores) != len(documents):
            raise RuntimeError("reranker returned an invalid score batch")
        ranked = sorted(
            (
                RerankResult(
                    evidence_id=document.evidence_id,
                    raw_score=None,
                    score=_clamp(float(score)),
                    rank=0,
                )
                for document, score in zip(documents, scores, strict=True)
            ),
            key=lambda item: (-item.score, item.evidence_id),
        )
        return [replace(result, rank=index) for index, result in enumerate(ranked[:top_k], start=1)]


@dataclass(frozen=True, slots=True)
class EvidenceRerankOutcome:
    candidates: list[HybridCandidate]
    degraded: bool
    latency_ms: int
    failed: bool


class EvidenceReranker:
    """Thin orchestration layer between Hybrid RRF and Evidence Policy."""

    def __init__(self, provider: RerankerProvider) -> None:
        self._provider = provider

    async def rerank(
        self,
        *,
        query: str,
        candidates: list[HybridCandidate],
        top_k: int,
    ) -> EvidenceRerankOutcome:
        started = perf_counter()
        if not candidates:
            return EvidenceRerankOutcome([], False, 0, False)
        documents = [
            RerankDocument(evidence_id=candidate.evidence_id, text=_rerank_text(candidate))
            for candidate in candidates
        ]
        try:
            scores = await self._provider.rerank(
                query=query,
                documents=documents,
                top_k=top_k,
            )
            score_by_id = {item.evidence_id: item for item in scores}
            ranked = [
                replace(
                    candidate,
                    rerank_raw_score=score_by_id[candidate.evidence_id].raw_score,
                    rerank_score=score_by_id[candidate.evidence_id].score,
                    rerank_rank=score_by_id[candidate.evidence_id].rank,
                )
                for candidate in candidates
                if candidate.evidence_id in score_by_id
            ]
            ranked.sort(key=lambda item: (-float(item.rerank_score or 0), item.evidence_id))
            outcome = EvidenceRerankOutcome(
                ranked[:top_k],
                False,
                round((perf_counter() - started) * 1000),
                False,
            )
            logger.debug(
                "Evidence reranker enabled=true provider={} candidate_count={} reranked_count={} latency_ms={} failed=false degraded=false",
                type(self._provider).__name__,
                len(candidates),
                len(outcome.candidates),
                outcome.latency_ms,
            )
            return outcome
        except Exception as error:
            logger.warning("Evidence reranker degraded: {}: {}", type(error).__name__, error)
            outcome = EvidenceRerankOutcome(
                candidates[:top_k],
                True,
                round((perf_counter() - started) * 1000),
                True,
            )
            logger.debug(
                "Evidence reranker enabled=true provider={} candidate_count={} reranked_count=0 latency_ms={} failed=true degraded=true",
                type(self._provider).__name__,
                len(candidates),
                outcome.latency_ms,
            )
            return outcome


def _rerank_text(candidate: HybridCandidate) -> str:
    row = candidate.row
    subject = ""
    if row.entity is not None:
        subject = getattr(row.entity, "canonical_name", "") or ""
    elif row.relation is not None:
        subject = getattr(row.relation, "relation_type", "") or ""
    title = getattr(row.document, "title", "") or ""
    evidence = getattr(row.evidence, "evidence_text", "") or ""
    return "\n".join(part for part in (subject, title, evidence) if part).strip()


def _clamp(value: float) -> float:
    return min(max(value, 0.0), 1.0)


__all__ = [
    "BGERerankerProvider",
    "EvidenceRerankOutcome",
    "EvidenceReranker",
    "RerankDocument",
    "RerankResult",
    "RerankerProvider",
]
