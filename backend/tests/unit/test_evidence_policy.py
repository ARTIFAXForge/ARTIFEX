from dataclasses import replace
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace

import pytest

from artifex.rag.evidence_policy import EvidencePolicySettings, EvidenceRetrievalPolicy
from artifex.rag.hybrid_retrieval import HybridCandidate


def _candidate(
    evidence_id: str,
    *,
    rrf: float,
    confidence: float,
    trust: float = 0.5,
    age_days: int = 10,
    workspace: str = "ws",
    document_id: str = "doc",
    source_id: str = "src",
    source_url: str = "https://example.test/job",
    content_hash: str | None = None,
    evidence_text: str | None = None,
) -> HybridCandidate:
    now = datetime.now(UTC) - timedelta(days=age_days)
    source = SimpleNamespace(
        source_id=source_id,
        source_type="official",
        workspace_id=workspace,
        status="active",
        trust_score=trust,
    )
    document = SimpleNamespace(
        document_id=document_id,
        source_id=source_id,
        workspace_id=workspace,
        status="active",
        published_at=now,
        fetched_at=now,
    )
    version = SimpleNamespace(
        version_id=f"ver-{document_id}",
        document_id=document_id,
        workspace_id=workspace,
        status="active",
        quality_score=confidence,
    )
    evidence = SimpleNamespace(
        evidence_id=evidence_id,
        version_id=version.version_id,
        workspace_id=workspace,
        created_at=now,
        source_url=source_url,
        content_hash=content_hash or f"hash-{evidence_id}",
        evidence_text=evidence_text or f"evidence text {evidence_id}",
    )
    entity = SimpleNamespace(confidence=confidence)
    return HybridCandidate(
        evidence_id,
        SimpleNamespace(
            evidence=evidence,
            document=document,
            source=source,
            version=version,
            entity=entity,
            relation=None,
        ),
        1,
        None,
        None,
        None,
        rrf,
    )


def test_policy_scores_and_explains_candidates() -> None:
    result = EvidenceRetrievalPolicy(EvidencePolicySettings()).apply(
        [
            _candidate("low", rrf=0.1, confidence=0.2),
            _candidate("high", rrf=0.2, confidence=0.95, trust=0.95),
        ],
        workspace_id="ws",
        top_k=2,
    )
    assert [item.evidence_id for item in result] == ["high", "low"]
    assert result[0].policy_score is not None
    assert "reasons" in result[0].policy_metadata


def test_policy_hard_filters_workspace_and_inactive_version() -> None:
    wrong = _candidate("wrong", rrf=1, confidence=1, workspace="other")
    inactive = _candidate("inactive", rrf=1, confidence=1)
    inactive.row.version.status = "superseded"
    result = EvidenceRetrievalPolicy(EvidencePolicySettings()).apply(
        [wrong, inactive],
        workspace_id="ws",
        top_k=10,
    )
    assert result == []


def test_policy_settings_reject_weight_sum_above_one() -> None:
    with pytest.raises(ValueError):
        EvidencePolicySettings(retrieval_weight=0.8, confidence_weight=0.3)


def test_policy_is_stable_for_equal_inputs() -> None:
    candidates = [
        _candidate("b", rrf=1, confidence=0.8),
        _candidate("a", rrf=1, confidence=0.8),
    ]
    policy = EvidenceRetrievalPolicy(EvidencePolicySettings())
    assert [
        x.evidence_id for x in policy.apply(candidates, workspace_id="ws", top_k=2)
    ] == ["a", "b"]


def test_policy_disabled_preserves_rrf_order() -> None:
    candidates = [
        _candidate("b", rrf=1, confidence=0.8),
        _candidate("a", rrf=2, confidence=0.8),
    ]
    result = EvidenceRetrievalPolicy(EvidencePolicySettings(enabled=False)).apply(
        candidates, workspace_id="ws", top_k=2
    )
    assert [x.evidence_id for x in result] == ["b", "a"]


def test_policy_prefers_document_and_domain_diversity() -> None:
    candidates = [
        _candidate("a1", rrf=4, confidence=1, document_id="doc-a"),
        _candidate("a2", rrf=3, confidence=1, document_id="doc-a"),
        _candidate("a3", rrf=2, confidence=1, document_id="doc-a"),
        _candidate(
            "b1",
            rrf=1,
            confidence=1,
            document_id="doc-b",
            source_id="src-b",
            source_url="https://other.test/job",
        ),
    ]
    policy = EvidenceRetrievalPolicy(
        EvidencePolicySettings(max_per_document=1, max_per_source=2)
    )

    result = policy.apply(candidates, workspace_id="ws", top_k=2)

    assert [item.evidence_id for item in result] == ["a1", "b1"]


def test_policy_deduplicates_identical_evidence_content() -> None:
    candidates = [
        _candidate(
            "a", rrf=2, confidence=1, content_hash="doc-a", evidence_text="Same text"
        ),
        _candidate(
            "b",
            rrf=1,
            confidence=1,
            content_hash="doc-b",
            evidence_text=" same   TEXT ",
        ),
    ]

    result = EvidenceRetrievalPolicy(EvidencePolicySettings()).apply(
        candidates,
        workspace_id="ws",
        top_k=2,
    )

    assert [item.evidence_id for item in result] == ["a"]


def test_policy_preserves_distinct_spans_with_same_document_hash() -> None:
    candidates = [
        _candidate(
            "a", rrf=2, confidence=1, content_hash="same-doc", evidence_text="first"
        ),
        _candidate(
            "b", rrf=1, confidence=1, content_hash="same-doc", evidence_text="second"
        ),
    ]

    result = EvidenceRetrievalPolicy(EvidencePolicySettings()).apply(
        candidates,
        workspace_id="ws",
        top_k=2,
    )

    assert [item.evidence_id for item in result] == ["a", "b"]


def test_policy_uses_post_fusion_rank_after_sparse_anchor() -> None:
    anchored = replace(
        _candidate("anchored", rrf=0.01, confidence=0.5),
        rrf_rank=1,
    )
    fused = replace(
        _candidate("fused", rrf=1.0, confidence=0.5),
        rrf_rank=2,
    )

    result = EvidenceRetrievalPolicy(
        EvidencePolicySettings(
            confidence_weight=0,
            source_weight=0,
            freshness_weight=0,
            version_weight=0,
        )
    ).apply([anchored, fused], workspace_id="ws", top_k=2)

    assert [item.evidence_id for item in result] == ["anchored", "fused"]
