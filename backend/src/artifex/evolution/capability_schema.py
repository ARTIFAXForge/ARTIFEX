"""Immutable contracts for deterministic role-capability evolution.

The extraction layer produces :class:`PostingObservation` values.  The
capability engine consumes them without mutating Jobs, JobVersions, Skills, or
their evidence.  Published capability profiles are a separate projection of
those observations.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from datetime import datetime
from hashlib import sha256
import json
from typing import Any, Literal


ItemType = Literal["skill", "derived_capability"]
RequirementLevel = Literal["core", "common", "optional", "excluded"]
TrendState = Literal[
    "emerging",
    "rising",
    "established",
    "stable",
    "declining",
    "obsolete",
]
CapabilityScope = Literal[
    "exact_role",
    "child_specialization",
    "context_only",
    "parent_generalized",
]
ContextType = Literal[
    "AI_MODEL_RND",
    "AI_APPLICATION_DEVELOPMENT",
    "AI_INFRASTRUCTURE",
    "AI_TOOL_USAGE",
    "BUSINESS_CONTEXT",
    "IRRELEVANT",
    "AMBIGUOUS",
]
EvolutionEventType = Literal[
    "ITEM_ADDED",
    "ITEM_PROMOTED",
    "ITEM_DEMOTED",
    "ITEM_DECLINING",
    "ITEM_REMOVED",
    "SPECIALIZATION_EMERGED",
    "CONTEXT_RECLASSIFIED",
    "PARENT_GENERALIZED",
    "ITEM_REPLACED",
    "ITEM_MERGED",
    "ITEM_SPLIT",
]


@dataclass(frozen=True, slots=True, order=True)
class ExtractionCohort:
    """Versions that must remain equal across compared observations."""

    model_name: str
    prompt_version: str
    schema_version: str
    normalizer_version: str | None

    @property
    def key(self) -> str:
        return "\x1f".join(
            (
                self.model_name,
                self.prompt_version,
                self.schema_version,
                self.normalizer_version or "",
            )
        )

    def to_dict(self) -> dict[str, str | None]:
        return asdict(self)


@dataclass(frozen=True, slots=True)
class SkillObservation:
    """One immutable, evidence-grounded JD-to-Skill observation."""

    skill_id: str
    skill_name: str
    confidence: float
    requirement_type: Literal["required", "preferred"] = "preferred"
    evidence_ids: tuple[str, ...] = ()
    evidence_texts: tuple[str, ...] = ()


@dataclass(frozen=True, slots=True)
class PostingObservation:
    """A role-classified JD and its already-extracted skills."""

    posting_id: str
    role_id: str
    role_name: str
    parent_role_id: str | None
    published_at: datetime | None
    collected_at: datetime
    source_id: str
    source_weight: float
    company: str | None
    content_hash: str
    role_confidence: float
    cohort: ExtractionCohort | None
    skills: tuple[SkillObservation, ...] = ()
    title: str = ""


@dataclass(frozen=True, slots=True)
class SkillProfilePolicy:
    """Profile eligibility policy kept outside the canonical Skill row."""

    skill_id: str
    semantic_class: Literal[
        "specific_technology",
        "knowledge",
        "tool",
        "broad_topic",
        "generic_context",
    ] = "specific_technology"
    generic_context: bool = False
    profile_eligible: bool = True
    requires_context_resolution: bool = False
    context_family: str | None = None
    rule_version: str = "skill-policy/1.0"


@dataclass(frozen=True, slots=True)
class PreviousProfileItem:
    item_type: ItemType
    item_id: str
    requirement_level: RequirementLevel
    trend_state: TrendState = "stable"
    scope: CapabilityScope = "exact_role"
    # 上一版画像里的可读名称；删除事件要显示它而不是机器 item_id
    name: str | None = None


@dataclass(frozen=True, slots=True)
class WindowStats:
    prevalence: float = 0.0
    employer_prevalence: float = 0.0
    posting_support_count: int = 0
    company_support_count: int = 0
    source_support_count: int = 0
    effective_sample_size: float = 0.0
    weighted_support: float = 0.0
    weighted_total: float = 0.0

    def to_dict(self) -> dict[str, int | float]:
        return {
            "prevalence": round(self.prevalence, 6),
            "employer_prevalence": round(self.employer_prevalence, 6),
            "posting_support_count": self.posting_support_count,
            "company_support_count": self.company_support_count,
            "source_support_count": self.source_support_count,
            "effective_sample_size": round(self.effective_sample_size, 4),
            "weighted_support": round(self.weighted_support, 6),
            "weighted_total": round(self.weighted_total, 6),
        }


@dataclass(frozen=True, slots=True)
class CompositionBreakdown:
    within_effect: float = 0.0
    composition_effect: float = 0.0
    interaction_effect: float = 0.0
    composition_ratio: float = 0.0
    dominant_child_role_id: str | None = None
    dominant_child_contribution: float = 0.0
    supporting_child_count: int = 0
    active_child_count: int = 0
    supporting_child_ratio: float = 0.0

    def to_dict(self) -> dict[str, Any]:
        value = asdict(self)
        for key, item in value.items():
            if isinstance(item, float):
                value[key] = round(item, 6)
        return value


@dataclass(frozen=True, slots=True)
class ContextResolution:
    context_type: ContextType
    context_score: float
    context_margin: float
    support_company_count: int
    evidence_grade: Literal["A", "B", "C"]
    derived_capability_id: str | None = None
    derived_capability_name: str | None = None
    llm_review_recommended: bool = False
    reason_codes: tuple[str, ...] = ()

    def to_dict(self) -> dict[str, Any]:
        return {
            "context_type": self.context_type,
            "context_score": round(self.context_score, 6),
            "context_margin": round(self.context_margin, 6),
            "support_company_count": self.support_company_count,
            "evidence_grade": self.evidence_grade,
            "derived_capability_id": self.derived_capability_id,
            "derived_capability_name": self.derived_capability_name,
            "llm_review_recommended": self.llm_review_recommended,
            "reason_codes": list(self.reason_codes),
        }


@dataclass(frozen=True, slots=True)
class ProfileItemCandidate:
    item_type: ItemType
    item_id: str
    name: str
    requirement_level: RequirementLevel
    trend_state: TrendState
    scope: CapabilityScope
    baseline: WindowStats
    current: WindowStats
    prevalence_30d: float
    prevalence_90d: float
    prevalence_180d: float
    prevalence_365d: float
    delta_pp: float
    growth_ratio: float
    trend_slope: float
    # ``confidence`` measures evidence strength for the profile item.  Change
    # significance is a separate statistical quantity so a stable, strongly
    # supported capability does not misleadingly receive confidence 0.
    confidence: float
    change_confidence: float
    change_p_value: float
    change_significant: bool
    publishable: bool
    reason_codes: tuple[str, ...]
    evidence_ids: tuple[str, ...] = ()
    source_posting_ids: tuple[str, ...] = ()
    specialization_role_id: str | None = None
    composition: CompositionBreakdown | None = None
    context: ContextResolution | None = None
    change_type: str | None = None
    role_relation: str | None = None
    usage_scenario: str | None = None
    responsibility: str | None = None
    related_item_ids: tuple[str, ...] = ()
    ecosystem_signal: dict[str, Any] | None = None
    jd_confirmation: dict[str, Any] | None = None

    def to_dict(self) -> dict[str, Any]:
        return {
            "item_type": self.item_type,
            "item_id": self.item_id,
            "name": self.name,
            "requirement_level": self.requirement_level,
            "trend_state": self.trend_state,
            "scope": self.scope,
            "baseline": self.baseline.to_dict(),
            "current": self.current.to_dict(),
            "prevalence_30d": round(self.prevalence_30d, 6),
            "prevalence_90d": round(self.prevalence_90d, 6),
            "prevalence_180d": round(self.prevalence_180d, 6),
            "prevalence_365d": round(self.prevalence_365d, 6),
            "delta_pp": round(self.delta_pp, 6),
            "growth_ratio": round(self.growth_ratio, 6),
            "trend_slope": round(self.trend_slope, 6),
            "confidence": round(self.confidence, 6),
            "change_confidence": round(self.change_confidence, 6),
            "change_p_value": round(self.change_p_value, 8),
            "change_significant": self.change_significant,
            "publishable": self.publishable,
            "reason_codes": list(self.reason_codes),
            "evidence_ids": list(self.evidence_ids),
            "source_posting_ids": list(self.source_posting_ids),
            "specialization_role_id": self.specialization_role_id,
            "composition": self.composition.to_dict() if self.composition else None,
            "context": self.context.to_dict() if self.context else None,
            "change_type": self.change_type,
            "role_relation": self.role_relation,
            "usage_scenario": self.usage_scenario,
            "responsibility": self.responsibility,
            "related_item_ids": list(self.related_item_ids),
            "ecosystem_signal": self.ecosystem_signal,
            "jd_confirmation": self.jd_confirmation,
        }


@dataclass(frozen=True, slots=True)
class EvolutionEvent:
    event_type: EvolutionEventType
    item_type: ItemType
    item_id: str
    name: str
    before_requirement_level: RequirementLevel
    after_requirement_level: RequirementLevel
    before_trend_state: TrendState
    after_trend_state: TrendState
    scope: CapabilityScope
    confidence: float
    reason_codes: tuple[str, ...]

    def to_dict(self) -> dict[str, Any]:
        value = asdict(self)
        value["reason_codes"] = list(self.reason_codes)
        value["confidence"] = round(self.confidence, 6)
        return value


@dataclass(frozen=True, slots=True)
class CapabilityAnalysisDiagnostics:
    ready: bool
    reason_codes: tuple[str, ...]
    linked_posting_count: int
    missing_published_at_count: int
    selected_cohort: ExtractionCohort | None
    baseline_selected_count: int
    current_selected_count: int
    baseline_effective_sample_size: float
    current_effective_sample_size: float
    baseline_company_count: int
    current_company_count: int
    baseline_source_count: int
    current_source_count: int
    baseline_cohort_coverage: float
    current_cohort_coverage: float
    source_mix_overlap: float
    duplicate_posting_count: int
    low_role_confidence_count: int
    global_hot_topic_skill_ids: tuple[str, ...] = ()
    evidence_mode: Literal["jd_only", "hybrid", "ecosystem_only"] = "jd_only"
    jd_ready: bool | None = None
    ecosystem_ready: bool = False
    ecosystem_topic_count: int = 0
    ecosystem_candidate_count: int = 0

    def to_dict(self) -> dict[str, Any]:
        return {
            "ready": self.ready,
            "reason_codes": list(self.reason_codes),
            "linked_posting_count": self.linked_posting_count,
            "missing_published_at_count": self.missing_published_at_count,
            "selected_cohort": (
                self.selected_cohort.to_dict() if self.selected_cohort else None
            ),
            "baseline_selected_count": self.baseline_selected_count,
            "current_selected_count": self.current_selected_count,
            "baseline_effective_sample_size": round(
                self.baseline_effective_sample_size, 4
            ),
            "current_effective_sample_size": round(
                self.current_effective_sample_size, 4
            ),
            "baseline_company_count": self.baseline_company_count,
            "current_company_count": self.current_company_count,
            "baseline_source_count": self.baseline_source_count,
            "current_source_count": self.current_source_count,
            "baseline_cohort_coverage": round(self.baseline_cohort_coverage, 6),
            "current_cohort_coverage": round(self.current_cohort_coverage, 6),
            "source_mix_overlap": round(self.source_mix_overlap, 6),
            "duplicate_posting_count": self.duplicate_posting_count,
            "low_role_confidence_count": self.low_role_confidence_count,
            "global_hot_topic_skill_ids": list(self.global_hot_topic_skill_ids),
            "evidence_mode": self.evidence_mode,
            "jd_ready": self.jd_ready,
            "ecosystem_ready": self.ecosystem_ready,
            "ecosystem_topic_count": self.ecosystem_topic_count,
            "ecosystem_candidate_count": self.ecosystem_candidate_count,
        }


@dataclass(frozen=True, slots=True)
class CapabilityProfileAnalysis:
    algorithm_version: str
    role_id: str
    role_name: str
    baseline_start: datetime
    baseline_end: datetime
    current_start: datetime
    current_end: datetime
    diagnostics: CapabilityAnalysisDiagnostics
    items: tuple[ProfileItemCandidate, ...] = field(default_factory=tuple)
    events: tuple[EvolutionEvent, ...] = field(default_factory=tuple)

    @property
    def profile_hash(self) -> str:
        payload = {
            "algorithm_version": self.algorithm_version,
            "role_id": self.role_id,
            "baseline_start": self.baseline_start.isoformat(),
            "baseline_end": self.baseline_end.isoformat(),
            "current_start": self.current_start.isoformat(),
            "current_end": self.current_end.isoformat(),
            "diagnostics": self.diagnostics.to_dict(),
            "items": [item.to_dict() for item in self.items],
            "events": [event.to_dict() for event in self.events],
        }
        encoded = json.dumps(
            payload,
            ensure_ascii=False,
            sort_keys=True,
            separators=(",", ":"),
            allow_nan=False,
        ).encode("utf-8")
        return sha256(encoded).hexdigest()


@dataclass(frozen=True, slots=True)
class CapabilityEvolutionConfig:
    """Versioned policy; defaults are calibration starting points, not truth."""

    version: str = "capability-evolution/3.2"
    time_decay_half_life_days: float = 180.0
    employer_weight_cap: float = 5.0
    minimum_role_confidence: float = 0.75
    minimum_skill_confidence: float = 0.50
    minimum_published_at_coverage: float = 0.90
    minimum_cohort_coverage: float = 0.80
    minimum_source_mix_overlap: float = 0.80
    optional_enter_prevalence: float = 0.10
    optional_exit_prevalence: float = 0.06
    optional_enter_windows: int = 2
    optional_exit_windows: int = 3
    common_enter_prevalence: float = 0.25
    common_exit_prevalence: float = 0.18
    common_enter_windows: int = 2
    common_exit_windows: int = 3
    core_enter_prevalence: float = 0.50
    core_exit_prevalence: float = 0.40
    core_enter_windows: int = 3
    core_exit_windows: int = 3
    emerging_minimum_prevalence: float = 0.08
    minimum_delta_pp: float = 0.05
    minimum_growth_ratio: float = 1.50
    trend_consecutive_windows: int = 2
    false_discovery_rate: float = 0.05
    z_critical: float = 1.96
    minimum_context_score: float = 0.45
    minimum_context_margin: float = 0.15
    llm_context_lower_trigger: float = 0.40
    llm_context_upper_trigger: float = 0.85
    parent_minimum_child_roles: int = 2
    parent_minimum_child_coverage_ratio: float = 0.40
    parent_maximum_single_child_contribution: float = 0.60
    parent_maximum_composition_effect_ratio: float = 0.40
    global_hot_topic_min_roles: int = 5
    evidence_limit: int = 20


__all__ = [
    "CapabilityAnalysisDiagnostics",
    "CapabilityEvolutionConfig",
    "CapabilityProfileAnalysis",
    "CapabilityScope",
    "CompositionBreakdown",
    "ContextResolution",
    "ContextType",
    "EvolutionEvent",
    "EvolutionEventType",
    "ExtractionCohort",
    "ItemType",
    "PostingObservation",
    "PreviousProfileItem",
    "ProfileItemCandidate",
    "RequirementLevel",
    "SkillObservation",
    "SkillProfilePolicy",
    "TrendState",
    "WindowStats",
]
