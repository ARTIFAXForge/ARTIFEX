"""Run-scoped candidate and claim-evidence aggregation primitives."""

from __future__ import annotations

from dataclasses import dataclass
from urllib.parse import urlsplit

from artifex.rag.contracts import ClaimCandidate, EvidenceSpan, KnowledgeCandidate
from artifex.rag.dynamicknowledge.pipeline import normalize_entity, resolve_claims


@dataclass(frozen=True, slots=True)
class ClaimEvidenceBundle:
    claim_key: tuple[str, str, str]
    evidence_ids: tuple[str, ...]
    source_urls: tuple[str, ...]
    domains: tuple[str, ...]
    duplicate_cluster_ids: tuple[str, ...]
    independent_source_cluster_ids: tuple[str, ...]

    @classmethod
    def build(
        cls,
        candidate: KnowledgeCandidate,
        evidence: tuple[EvidenceSpan, ...],
        source_clusters: dict[str, str],
    ) -> "ClaimEvidenceBundle":
        selected = tuple(item for item in evidence if item.evidence_id in candidate.evidence_ids)
        return cls(
            (normalize_entity(candidate.subject), candidate.predicate, normalize_entity(candidate.object)),
            tuple(item.evidence_id for item in selected),
            tuple(dict.fromkeys(item.source_url for item in selected)),
            tuple(dict.fromkeys((urlsplit(item.source_url).hostname or "").casefold() for item in selected)),
            tuple(dict.fromkeys(str(item.metadata.get("duplicate_cluster_id", "")) for item in selected if item.metadata.get("duplicate_cluster_id"))),
            tuple(dict.fromkeys(source_clusters.get(item.document_id, item.document_id) for item in selected)),
        )


class CandidatePool:
    def __init__(self) -> None:
        self._claims: list[ClaimCandidate] = []

    def add(self, claims: tuple[ClaimCandidate, ...]) -> None:
        self._claims.extend(claims)

    def candidates(self, *, top_k: int | None = None) -> tuple[KnowledgeCandidate, ...]:
        merged: dict[tuple[str, str, str], ClaimCandidate] = {}
        for claim in self._claims:
            key = (normalize_entity(claim.subject), claim.predicate, normalize_entity(claim.object))
            previous = merged.get(key)
            if previous is None:
                merged[key] = claim
            else:
                merged[key] = ClaimCandidate(
                    previous.claim_id,
                    previous.subject,
                    previous.predicate,
                    previous.object,
                    tuple(dict.fromkeys((*previous.evidence_ids, *claim.evidence_ids))),
                    max(previous.extraction_confidence, claim.extraction_confidence),
                    metadata={**previous.metadata, "claim_evidence_aggregated": True},
                )
        candidates = resolve_claims(tuple(merged.values()))
        ranked = sorted(candidates, key=lambda item: (-item.extraction_score, -item.evidence_count, item.object))
        return tuple(ranked[:top_k] if top_k is not None else ranked)


__all__ = ["CandidatePool", "ClaimEvidenceBundle"]
