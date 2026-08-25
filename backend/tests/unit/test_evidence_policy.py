from datetime import UTC, datetime, timedelta
from types import SimpleNamespace

import pytest

from artifex.rag.evidence_policy import EvidencePolicySettings, EvidenceRetrievalPolicy
from artifex.rag.hybrid_retrieval import HybridCandidate


def _candidate(evidence_id: str, *, rrf: float, confidence: float, trust: float = 0.5, age_days: int = 10, workspace: str = "ws") -> HybridCandidate:
    now = datetime.now(UTC) - timedelta(days=age_days)
    source = SimpleNamespace(source_id="src", source_type="official", workspace_id=workspace, status="active", trust_score=trust)
    document = SimpleNamespace(document_id="doc", source_id="src", workspace_id=workspace, status="active", published_at=now, fetched_at=now)
    version = SimpleNamespace(version_id="ver", document_id="doc", workspace_id=workspace, status="active", quality_score=confidence)
    evidence = SimpleNamespace(evidence_id=evidence_id, version_id="ver", workspace_id=workspace, created_at=now)
    entity = SimpleNamespace(confidence=confidence)
    return HybridCandidate(evidence_id, SimpleNamespace(evidence=evidence, document=document, source=source, version=version, entity=entity, relation=None), 1, None, None, None, rrf)


def test_policy_scores_and_explains_candidates() -> None:
    result = EvidenceRetrievalPolicy(EvidencePolicySettings()).apply(
        [_candidate("low", rrf=0.1, confidence=0.2), _candidate("high", rrf=0.2, confidence=0.95, trust=0.95)],
        workspace_id="ws", top_k=2,
    )
    assert [item.evidence_id for item in result] == ["high", "low"]
    assert result[0].policy_score is not None
    assert "reasons" in result[0].policy_metadata


def test_policy_hard_filters_workspace_and_inactive_version() -> None:
    wrong = _candidate("wrong", rrf=1, confidence=1, workspace="other")
    inactive = _candidate("inactive", rrf=1, confidence=1)
    inactive.row.version.status = "superseded"
    result = EvidenceRetrievalPolicy(EvidencePolicySettings()).apply(
        [wrong, inactive], workspace_id="ws", top_k=10,
    )
    assert result == []


def test_policy_settings_reject_weight_sum_above_one() -> None:
    with pytest.raises(ValueError):
        EvidencePolicySettings(retrieval_weight=0.8, confidence_weight=0.3)


def test_policy_is_stable_for_equal_inputs() -> None:
    candidates = [_candidate("b", rrf=1, confidence=0.8), _candidate("a", rrf=1, confidence=0.8)]
    policy = EvidenceRetrievalPolicy(EvidencePolicySettings())
    assert [x.evidence_id for x in policy.apply(candidates, workspace_id="ws", top_k=2)] == ["a", "b"]


def test_policy_disabled_preserves_rrf_order() -> None:
    candidates = [_candidate("b", rrf=1, confidence=0.8), _candidate("a", rrf=2, confidence=0.8)]
    result = EvidenceRetrievalPolicy(EvidencePolicySettings(enabled=False)).apply(candidates, workspace_id="ws", top_k=2)
    assert [x.evidence_id for x in result] == ["b", "a"]
