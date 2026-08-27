"""Combine JD statistics with reusable developer-ecosystem topic signals."""

from __future__ import annotations

from dataclasses import replace
from typing import Iterable

from artifex.evolution.capability_schema import (
    CapabilityProfileAnalysis,
    EvolutionEvent,
    PreviousProfileItem,
    ProfileItemCandidate,
    RequirementLevel,
    WindowStats,
)
from artifex.evolution.ecosystem_engine import assess_role_impacts
from artifex.evolution.ecosystem_schema import (
    CapabilityChangeType,
    RoleCapabilityImpact,
    TrendTopicSignal,
)


_LEVEL_RANK: dict[RequirementLevel, int] = {
    "excluded": 0,
    "optional": 1,
    "common": 2,
    "core": 3,
}
_LEVEL_BY_RANK: dict[int, RequirementLevel] = {
    value: key for key, value in _LEVEL_RANK.items()
}
_EVENT_TYPE_BY_CHANGE: dict[CapabilityChangeType, str] = {
    "ADD": "ITEM_ADDED",
    "UPGRADE": "ITEM_PROMOTED",
    "DOWNGRADE": "ITEM_DEMOTED",
    "REPLACE": "ITEM_REPLACED",
    "REMOVE": "ITEM_REMOVED",
    "MERGE": "ITEM_MERGED",
    "SPLIT": "ITEM_SPLIT",
}


def combine_ecosystem_with_jd_analysis(
    jd_analysis: CapabilityProfileAnalysis,
    *,
    topic_signals: Iterable[TrendTopicSignal],
    role_field: str = "",
    previous_items: Iterable[PreviousProfileItem] = (),
    jd_confirmation_items: Iterable[ProfileItemCandidate] | None = None,
) -> CapabilityProfileAnalysis:
    """Return a hybrid analysis without weakening JD quality safeguards.

    JD-derived candidates still require a comparable extraction cohort.  A
    robust ecosystem topic can independently create a reviewable, stable
    capability candidate for a mapped role scenario, so low JD counts are no
    longer a global hard gate.
    """
    signals = tuple(topic_signals)
    previous_values = tuple(previous_items)
    previous_by_item = {
        (item.item_type, item.item_id): item for item in previous_values
    }
    impacts = assess_role_impacts(
        signals,
        role_name=jd_analysis.role_name,
        role_field=role_field,
        previous_capability_ids=(item.item_id for item in previous_values),
        jd_items=(
            jd_analysis.items
            if jd_confirmation_items is None
            else jd_confirmation_items
        ),
    )
    ecosystem_items = tuple(
        _impact_candidate(
            impact,
            signal=next(item for item in signals if item.topic_id == impact.topic_id),
            previous=previous_by_item.get(("derived_capability", impact.capability_id)),
        )
        for impact in impacts
    )
    ecosystem_ready = any(item.publishable for item in ecosystem_items)
    if impacts and jd_analysis.diagnostics.linked_posting_count:
        evidence_mode = "hybrid"
    elif impacts:
        evidence_mode = "ecosystem_only"
    else:
        evidence_mode = "jd_only"
    reasons = list(jd_analysis.diagnostics.reason_codes)
    if impacts and not jd_analysis.diagnostics.ready:
        reasons.append("jd_readiness_soft_for_ecosystem_candidates")
    if signals and not impacts:
        reasons.append("no_role_relevant_ecosystem_topics")
    diagnostics = replace(
        jd_analysis.diagnostics,
        ready=jd_analysis.diagnostics.ready or ecosystem_ready,
        reason_codes=tuple(dict.fromkeys(reasons)),
        evidence_mode=evidence_mode,
        jd_ready=jd_analysis.diagnostics.ready,
        ecosystem_ready=ecosystem_ready,
        ecosystem_topic_count=len(signals),
        ecosystem_candidate_count=len(ecosystem_items),
    )
    items = _merge_candidates(jd_analysis.items, ecosystem_items)
    ecosystem_events = tuple(
        _impact_event(
            impact,
            candidate=next(
                item for item in ecosystem_items if item.item_id == impact.capability_id
            ),
            previous=previous_by_item.get(("derived_capability", impact.capability_id)),
        )
        for impact in impacts
    )
    events = tuple(
        sorted(
            (*jd_analysis.events, *ecosystem_events),
            key=lambda item: (item.item_id, item.event_type),
        )
    )
    return replace(
        jd_analysis,
        algorithm_version="capability-evolution/3.2",
        diagnostics=diagnostics,
        items=items,
        events=events,
    )


def _impact_candidate(
    impact: RoleCapabilityImpact,
    *,
    signal: TrendTopicSignal,
    previous: PreviousProfileItem | None,
) -> ProfileItemCandidate:
    requirement = _requirement_level(impact, previous)
    jd_stats = WindowStats(
        prevalence=impact.jd_prevalence,
        posting_support_count=impact.jd_posting_count,
        company_support_count=impact.jd_company_count,
        source_support_count=impact.jd_source_count,
    )
    reasons = tuple(
        dict.fromkeys(
            (
                *impact.reason_codes,
                f"change_type_{impact.change_type.lower()}",
                "stable_capability_not_product_name",
            )
        )
    )
    return ProfileItemCandidate(
        item_type="derived_capability",
        item_id=impact.capability_id,
        name=impact.capability_name,
        requirement_level=requirement,
        trend_state=impact.lifecycle_state,
        scope="exact_role",
        baseline=WindowStats(),
        current=jd_stats,
        prevalence_30d=impact.jd_prevalence,
        prevalence_90d=impact.jd_prevalence,
        prevalence_180d=impact.jd_prevalence,
        prevalence_365d=impact.jd_prevalence,
        delta_pp=impact.jd_prevalence,
        growth_ratio=(1_000_000.0 if impact.jd_prevalence > 0 else 1.0),
        trend_slope=signal.momentum,
        confidence=impact.confidence,
        change_confidence=signal.confidence,
        change_p_value=max(0.0, 1.0 - signal.confidence),
        change_significant=signal.robust_cross_source,
        publishable=impact.publishable and requirement != "excluded",
        reason_codes=reasons,
        evidence_ids=tuple(
            dict.fromkeys((*impact.ecosystem_evidence_ids, *impact.jd_evidence_ids))
        ),
        source_posting_ids=impact.jd_source_posting_ids,
        change_type=impact.change_type,
        role_relation=impact.relation,
        usage_scenario=impact.usage_scenario,
        responsibility=impact.responsibility,
        related_item_ids=impact.related_capability_ids,
        ecosystem_signal=signal.to_dict(),
        jd_confirmation={
            "score": impact.jd_confirmation_score,
            "posting_count": impact.jd_posting_count,
            "company_count": impact.jd_company_count,
            "source_count": impact.jd_source_count,
            "prevalence": impact.jd_prevalence,
            "evidence_ids": list(impact.jd_evidence_ids),
            "source_posting_ids": list(impact.jd_source_posting_ids),
            "role": "lagging_confirmation_signal",
        },
    )


def _requirement_level(
    impact: RoleCapabilityImpact,
    previous: PreviousProfileItem | None,
) -> RequirementLevel:
    previous_level: RequirementLevel = (
        previous.requirement_level if previous is not None else "excluded"
    )
    if impact.change_type == "REMOVE":
        return "excluded"
    if impact.change_type == "DOWNGRADE":
        return _LEVEL_BY_RANK[max(0, _LEVEL_RANK[previous_level] - 1)]
    if impact.lifecycle_state == "emerging":
        return previous_level if previous is not None else "optional"
    if impact.lifecycle_state in {"established", "stable"} and (
        impact.jd_confirmation_score >= 0.60
    ):
        proposed: RequirementLevel = "common"
    else:
        proposed = "optional"
    if impact.change_type == "UPGRADE" and previous is not None:
        return _LEVEL_BY_RANK[
            min(3, max(_LEVEL_RANK[proposed], _LEVEL_RANK[previous_level] + 1))
        ]
    return _LEVEL_BY_RANK[max(_LEVEL_RANK[previous_level], _LEVEL_RANK[proposed])]


def _impact_event(
    impact: RoleCapabilityImpact,
    *,
    candidate: ProfileItemCandidate,
    previous: PreviousProfileItem | None,
) -> EvolutionEvent:
    return EvolutionEvent(
        event_type=_EVENT_TYPE_BY_CHANGE[impact.change_type],  # type: ignore[arg-type]
        item_type="derived_capability",
        item_id=impact.capability_id,
        name=impact.capability_name,
        before_requirement_level=(
            previous.requirement_level if previous is not None else "excluded"
        ),
        after_requirement_level=candidate.requirement_level,
        before_trend_state=(previous.trend_state if previous is not None else "stable"),
        after_trend_state=impact.lifecycle_state,
        scope="exact_role",
        confidence=impact.confidence,
        reason_codes=candidate.reason_codes,
    )


def _merge_candidates(
    jd_items: tuple[ProfileItemCandidate, ...],
    ecosystem_items: tuple[ProfileItemCandidate, ...],
) -> tuple[ProfileItemCandidate, ...]:
    values = {(item.item_type, item.item_id): item for item in jd_items}
    for item in ecosystem_items:
        key = (item.item_type, item.item_id)
        existing = values.get(key)
        if existing is None or item.confidence >= existing.confidence:
            values[key] = item
    return tuple(values[key] for key in sorted(values))


__all__ = ["combine_ecosystem_with_jd_analysis"]
