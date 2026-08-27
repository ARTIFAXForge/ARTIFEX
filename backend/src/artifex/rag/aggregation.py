"""Canonical claim aggregation across documents and discovery rounds."""

from __future__ import annotations

from dataclasses import dataclass
from urllib.parse import urlsplit
from uuid import uuid4

from artifex.rag.contracts import ClaimCandidate, EvidenceSpan, KnowledgeCandidate
from artifex.rag.normalization import canonical_claim


@dataclass(frozen=True, slots=True)
class ClaimKey:
    subject: str
    predicate: str
    object: str


@dataclass(frozen=True, slots=True)
class ClaimEvidenceBundle:
    claim_key: ClaimKey
    evidence_ids: tuple[str, ...]
    source_urls: tuple[str, ...]
    domains: tuple[str, ...]
    document_ids: tuple[str, ...]
    independent_source_cluster_ids: tuple[str, ...]


class ClaimAggregator:
    """Merge equivalent claims before validation and knowledge-gate scoring."""

    def aggregate(
        self,
        claims: tuple[ClaimCandidate, ...] | list[ClaimCandidate],
        evidence: tuple[EvidenceSpan, ...] | list[EvidenceSpan],
        *,
        target: str | None = None,
    ) -> tuple[KnowledgeCandidate, ...]:
        evidence_by_id = {item.evidence_id: item for item in evidence}
        grouped: dict[ClaimKey, list[ClaimCandidate]] = {}
        for claim in claims:
            subject, predicate, object_ = canonical_claim(
                claim.subject, claim.predicate, claim.object, target=target
            )
            grouped.setdefault(ClaimKey(subject, predicate, object_), []).append(claim)

        result: list[KnowledgeCandidate] = []
        for key, grouped_claims in grouped.items():
            evidence_ids = tuple(
                dict.fromkeys(
                    evidence_id
                    for claim in grouped_claims
                    for evidence_id in claim.evidence_ids
                    if evidence_id in evidence_by_id
                )
            )
            selected = tuple(evidence_by_id[evidence_id] for evidence_id in evidence_ids)
            domains = tuple(
                dict.fromkeys(
                    (urlsplit(item.source_url).hostname or "").casefold()
                    for item in selected
                    if urlsplit(item.source_url).hostname
                )
            )
            clusters = tuple(
                dict.fromkeys(
                    str(item.metadata.get("independent_source_cluster_id", domain))
                    for item, domain in zip(selected, domains, strict=False)
                )
            )
            bundle = ClaimEvidenceBundle(
                key,
                evidence_ids,
                tuple(dict.fromkeys(item.source_url for item in selected)),
                domains,
                tuple(dict.fromkeys(item.document_id for item in selected)),
                clusters,
            )
            result.append(
                KnowledgeCandidate(
                    candidate_id=f"cand_{uuid4().hex}",
                    subject=key.subject,
                    predicate=key.predicate,
                    object=key.object,
                    evidence_ids=evidence_ids,
                    evidence_count=len(evidence_ids),
                    extraction_score=max(item.extraction_confidence for item in grouped_claims),
                    metadata={
                        "claim_key": key,
                        "claim_evidence_bundle": bundle,
                        "claim_evidence_aggregated": len(grouped_claims) > 1,
                        "independent_source_cluster_count": len(clusters),
                    },
                )
            )
        return tuple(result)


__all__ = ["ClaimAggregator", "ClaimEvidenceBundle", "ClaimKey"]
