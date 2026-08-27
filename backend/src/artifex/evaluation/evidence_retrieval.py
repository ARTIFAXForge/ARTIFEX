"""Pure evaluation helpers for Evidence retrieval experiments."""

from dataclasses import dataclass
from math import log2
from typing import Iterable


@dataclass(frozen=True, slots=True)
class EvidenceRetrievalMetrics:
    recall_at_5: float
    recall_at_10: float
    mrr: float
    ndcg_at_10: float
    precision_at_5: float
    hit_count_at_5: int

    def as_dict(self) -> dict[str, float | int]:
        return {
            "recall_at_5": self.recall_at_5,
            "recall_at_10": self.recall_at_10,
            "mrr": self.mrr,
            "ndcg_at_10": self.ndcg_at_10,
            "precision_at_5": self.precision_at_5,
            "hit_count_at_5": self.hit_count_at_5,
        }


def evaluate_ranked_ids(
    retrieved_ids: Iterable[str],
    relevant_ids: Iterable[str],
) -> EvidenceRetrievalMetrics:
    """Calculate Recall@5/10, MRR, nDCG@10 and Precision@5 for one query."""
    retrieved = list(retrieved_ids)
    relevant = set(relevant_ids)
    if not relevant:
        raise ValueError("relevant_ids must contain at least one gold evidence")
    top5 = retrieved[:5]
    top10 = retrieved[:10]
    hits5 = sum(item in relevant for item in top5)
    first_relevant_rank = next(
        (rank for rank, item in enumerate(retrieved, start=1) if item in relevant),
        None,
    )
    dcg_at_10 = sum(
        1 / log2(rank + 1)
        for rank, item in enumerate(top10, start=1)
        if item in relevant
    )
    ideal_hits = min(len(relevant), 10)
    ideal_dcg_at_10 = sum(1 / log2(rank + 1) for rank in range(1, ideal_hits + 1))
    return EvidenceRetrievalMetrics(
        recall_at_5=hits5 / len(relevant),
        recall_at_10=sum(item in relevant for item in top10) / len(relevant),
        mrr=1 / first_relevant_rank if first_relevant_rank else 0.0,
        ndcg_at_10=dcg_at_10 / ideal_dcg_at_10,
        precision_at_5=hits5 / 5,
        hit_count_at_5=hits5,
    )
