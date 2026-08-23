"""Small, evidence-bound temporal derivation helpers."""

from __future__ import annotations

from dataclasses import dataclass, replace
from typing import Any

from artifex.rag.contracts import KnowledgeCandidate


@dataclass(frozen=True, slots=True)
class EmergenceDecision:
    status: str
    current_source_count: int
    baseline_source_count: int | None
    reason: str


def detect_skill_emergence(
    *, current_source_count: int, baseline_source_count: int | None
) -> EmergenceDecision:
    if baseline_source_count is None:
        return EmergenceDecision(
            "TREND_REVIEW_REQUIRED",
            current_source_count,
            None,
            "INSUFFICIENT_HISTORICAL_EVIDENCE",
        )
    if baseline_source_count <= 1 and current_source_count >= 3:
        return EmergenceDecision(
            "ADDED_SKILL",
            current_source_count,
            baseline_source_count,
            "current_sources>=3 and baseline_sources<=1",
        )
    return EmergenceDecision(
        "NOT_NEW",
        current_source_count,
        baseline_source_count,
        "skill already has sufficient baseline evidence",
    )


def derive_added_skill_candidates(
    candidates: tuple[KnowledgeCandidate, ...],
    historical_counts: Any,
) -> tuple[KnowledgeCandidate, ...]:
    """Promote current fact claims only when explicit historical counts qualify."""
    if not isinstance(historical_counts, dict):
        return candidates
    result: list[KnowledgeCandidate] = []
    for candidate in candidates:
        counts = historical_counts.get(candidate.object)
        if not isinstance(counts, dict):
            counts = historical_counts.get(candidate.object.casefold())
        if not isinstance(counts, dict) or candidate.predicate not in {"REQUIRES", "PREFERS", "USES"}:
            result.append(candidate)
            continue
        decision = detect_skill_emergence(
            current_source_count=int(counts.get("current", 0)),
            baseline_source_count=(
                int(counts["baseline"]) if counts.get("baseline") is not None else None
            ),
        )
        if decision.status == "ADDED_SKILL":
            result.append(
                replace(
                    candidate,
                    predicate="ADDED_SKILL",
                    metadata={
                        **candidate.metadata,
                        "emergence_decision": decision,
                        "temporal_derived": True,
                    },
                )
            )
        else:
            result.append(candidate)
    return tuple(result)


__all__ = ["EmergenceDecision", "derive_added_skill_candidates", "detect_skill_emergence"]
