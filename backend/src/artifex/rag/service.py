"""Production-callable dynamic knowledge application service."""

from __future__ import annotations

from dataclasses import dataclass

from artifex.rag.contracts import EvidenceSpan, FetchedDocument, KnowledgeStatus
from artifex.rag.dynamicknowledge.pipeline import resolve_claims, validate_candidate
from artifex.rag.production import (
    DynamicKnowledgeLLMExtractor,
    PersistedDynamicKnowledge,
    PostgresVersionedKnowledgeStore,
)


@dataclass(frozen=True, slots=True)
class DynamicKnowledgeRunResult:
    persisted: PersistedDynamicKnowledge | None
    status: KnowledgeStatus
    reason: str
    llm_requests: int
    input_tokens: int
    output_tokens: int
    latency_ms: int


class DynamicKnowledgeService:
    """Coordinates LLM extraction, Gate validation and accepted persistence.

    The caller owns the session transaction.  This service never commits,
    talks to Neo4j, or bypasses the existing Outbox boundary.
    """

    def __init__(
        self,
        extractor: DynamicKnowledgeLLMExtractor,
        store: PostgresVersionedKnowledgeStore,
        *,
        minimum_evidence_count: int = 3,
        minimum_independent_source_clusters: int = 2,
    ) -> None:
        self._extractor = extractor
        self._store = store
        self._minimum_evidence_count = minimum_evidence_count
        self._minimum_independent_source_clusters = minimum_independent_source_clusters

    async def run(
        self,
        *,
        workspace_id: str,
        document: FetchedDocument,
        evidence: tuple[EvidenceSpan, ...],
        source_clusters: dict[str, str],
    ) -> DynamicKnowledgeRunResult:
        extraction = await self._extractor.extract(document, evidence)
        claims = extraction.to_claim_candidates(evidence)
        if not claims:
            return DynamicKnowledgeRunResult(
                None,
                KnowledgeStatus.REVIEW_REQUIRED,
                "LLM 未抽取到候选 claim",
                extraction.requests,
                extraction.input_tokens,
                extraction.output_tokens,
                extraction.latency_ms,
            )
        candidates = resolve_claims(claims)
        validation = validate_candidate(
            candidates[0],
            evidence,
            source_clusters,
            minimum_evidence_count=self._minimum_evidence_count,
            minimum_independent_source_clusters=self._minimum_independent_source_clusters,
        )
        persisted = None
        if validation.candidate.status is KnowledgeStatus.ACCEPTED:
            persisted = await self._store.persist(
                workspace_id=workspace_id,
                candidate=validation.candidate,
                evidence=evidence,
            )
        return DynamicKnowledgeRunResult(
            persisted,
            validation.candidate.status,
            validation.reason,
            extraction.requests,
            extraction.input_tokens,
            extraction.output_tokens,
            extraction.latency_ms,
        )


__all__ = ["DynamicKnowledgeRunResult", "DynamicKnowledgeService"]
