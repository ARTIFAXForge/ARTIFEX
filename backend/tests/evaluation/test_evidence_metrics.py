import pytest

from artifex.evaluation.evidence_retrieval import evaluate_ranked_ids


def test_evidence_metrics_use_rank_and_fixed_precision_denominator() -> None:
    metrics = evaluate_ranked_ids(["noise", "gold-2", "gold-1"], ["gold-1", "gold-2"])

    assert metrics.recall_at_5 == 1.0
    assert metrics.recall_at_10 == 1.0
    assert metrics.mrr == 0.5
    assert metrics.ndcg_at_10 == pytest.approx(0.6934264036172708)
    assert metrics.precision_at_5 == 0.4
    assert metrics.hit_count_at_5 == 2


def test_evidence_metrics_return_zero_when_no_gold_is_retrieved() -> None:
    metrics = evaluate_ranked_ids(["noise"], ["gold"])

    assert metrics.recall_at_5 == 0.0
    assert metrics.recall_at_10 == 0.0
    assert metrics.mrr == 0.0
    assert metrics.ndcg_at_10 == 0.0
    assert metrics.precision_at_5 == 0.0
