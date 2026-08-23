from datetime import UTC, datetime

from artifex.rag.aggregation import ClaimAggregator
from artifex.rag.contracts import ClaimCandidate, EvidenceSpan, SourceType


def _evidence(evidence_id: str, document_id: str, url: str) -> EvidenceSpan:
    now = datetime.now(UTC)
    return EvidenceSpan(
        evidence_id=evidence_id,
        document_id=document_id,
        source_url=url,
        text="This role requires Retrieval-Augmented Generation (RAG).",
        start_offset=0,
        end_offset=57,
        section="requirements",
        published_at=now,
        retrieved_at=now,
        source_type=SourceType.RECRUITMENT,
        trust_score=0.9,
        content_hash=f"hash-{document_id}",
    )


def test_rag_claims_from_two_sources_aggregate_to_one_candidate_and_two_evidence() -> None:
    evidence = (
        _evidence("evidence-a", "document-a", "https://company-a.example/jobs/agent"),
        _evidence("evidence-b", "document-b", "https://company-b.example/jobs/agent"),
    )
    claims = (
        ClaimCandidate(
            "claim-a",
            "AI Agent Developer",
            "REQUIRES_SKILL",
            "RAG",
            ("evidence-a",),
            0.9,
        ),
        ClaimCandidate(
            "claim-b",
            "AI Agent Engineer",
            "REQUIRES",
            "Retrieval-Augmented Generation",
            ("evidence-b",),
            0.85,
        ),
    )

    candidates = ClaimAggregator().aggregate(claims, evidence)

    assert len(candidates) == 1
    candidate = candidates[0]
    assert candidate.subject == "AI Agent Engineer"
    assert candidate.predicate == "REQUIRES"
    assert candidate.object == "RAG"
    assert candidate.evidence_ids == ("evidence-a", "evidence-b")
    assert candidate.evidence_count == 2
