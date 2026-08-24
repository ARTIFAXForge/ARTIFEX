"""Deterministic, contamination-resistant role-capability evolution engine.

The engine deliberately consumes already-extracted Skill observations.  It
never edits extraction output and never calls an LLM or Web Search.  Those
systems may annotate the bounded events produced here, but publication remains
fully reproducible from the observation snapshot and versioned configuration.
"""

from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass, replace
from datetime import datetime, timedelta
from functools import lru_cache
from math import erfc, sqrt
import re
import unicodedata
from typing import Callable, Iterable

from artifex.evolution.capability_schema import (
    CapabilityAnalysisDiagnostics,
    CapabilityEvolutionConfig,
    CapabilityProfileAnalysis,
    CapabilityScope,
    CompositionBreakdown,
    ContextResolution,
    EvolutionEvent,
    ExtractionCohort,
    PostingObservation,
    PreviousProfileItem,
    ProfileItemCandidate,
    RequirementLevel,
    SkillObservation,
    SkillProfilePolicy,
    TrendState,
    WindowStats,
)
from artifex.evolution.pipeline import benjamini_hochberg_rejections


_GENERIC_CONTEXT_NAMES = frozenset(
    {
        "ai",
        "人工智能",
        "大模型",
        "llm",
        "大数据",
        "数字化",
        "云计算",
        "智能化",
    }
)
_AI_INFRA_SPECIFIC = frozenset(
    {
        "vllm",
        "sglang",
        "tritoninferenceserver",
        "tensorrtllm",
        "cuda",
        "gpu",
        "nccl",
        "rayserve",
    }
)
_AI_INFRA_OPERATIONS = frozenset(
    {
        "kubernetes",
        "k8s",
        "docker",
        "helm",
        "prometheus",
        "grafana",
        "弹性扩缩容",
        "故障排查",
        "监控",
        "运维",
    }
)
_AI_MODEL_RND = frozenset(
    {
        "pytorch",
        "tensorflow",
        "transformer",
        "模型训练",
        "微调",
        "模型评估",
        "分布式训练",
        "deepspeed",
    }
)
_AI_APPLICATION = frozenset(
    {
        "rag",
        "langchain",
        "向量数据库",
        "agent",
        "mcp",
        "promptengineering",
        "模型api",
    }
)
_AI_TOOL_USAGE = frozenset(
    {
        "copilot",
        "办公自动化",
        "ai辅助设计",
        "ai内容生成",
    }
)
_OPERATIONS_ROLE_RE = re.compile(
    r"运维|devops|sre|llmops|ai\s*infra|基础设施|云平台|平台工程",
    flags=re.IGNORECASE,
)
_AI_INFRA_ACTION_RE = re.compile(
    r"部署.{0,20}(?:模型|推理)|(?:模型|推理).{0,20}部署|"
    r"(?:模型|推理)服务.{0,20}(?:上线|监控|运维|故障|扩缩容)|"
    r"(?:管理|运维|监控).{0,20}gpu.{0,10}(?:集群|资源)|"
    r"gpu.{0,10}(?:集群|资源).{0,20}(?:管理|运维|监控)",
    flags=re.IGNORECASE,
)

_LEVEL_RANK: dict[RequirementLevel, int] = {
    "excluded": 0,
    "optional": 1,
    "common": 2,
    "core": 3,
}


@dataclass(frozen=True, slots=True)
class _WeightedPosting:
    observation: PostingObservation
    weight: float
    employer_key: str | None
    skill_by_id: dict[str, SkillObservation]


@dataclass(frozen=True, slots=True)
class _WindowSkillAggregate:
    name: str
    weighted_support: float
    posting_support_count: int
    companies: frozenset[str]
    sources: frozenset[str]


@dataclass(frozen=True, slots=True)
class _PreparedWindow:
    postings: tuple[_WeightedPosting, ...]
    skill_aggregates: dict[str, _WindowSkillAggregate]
    weighted_total: float
    effective_sample_size_value: float
    company_keys: frozenset[str]
    source_ids: frozenset[str]
    raw_count: int
    deduplicated_count: int
    duplicate_count: int
    cohort_coverage: float

    @property
    def effective_sample_size(self) -> float:
        return self.effective_sample_size_value

    @property
    def companies(self) -> frozenset[str]:
        return self.company_keys

    @property
    def sources(self) -> frozenset[str]:
        return self.source_ids


@dataclass(frozen=True, slots=True)
class _ContextSupport:
    resolution: ContextResolution
    predicate: Callable[[_WeightedPosting], bool] | None


def analyze_role_capabilities(
    observations: Iterable[PostingObservation],
    *,
    role_id: str,
    role_name: str,
    baseline_start: datetime,
    baseline_end: datetime,
    current_start: datetime,
    current_end: datetime,
    policies: Iterable[SkillProfilePolicy] = (),
    previous_items: Iterable[PreviousProfileItem] = (),
    config: CapabilityEvolutionConfig | None = None,
    preferred_cohort: ExtractionCohort | None = None,
) -> CapabilityProfileAnalysis:
    """Build a provisional role profile and deterministic evolution events.

    A target role includes direct observations and observations from explicitly
    linked children (``parent_role_id == role_id``).  Leaf observations are
    always calculated first; parent publication is then guarded by composition
    decomposition and child-coverage rules.
    """
    settings = config or CapabilityEvolutionConfig()
    _validate_request_windows(
        baseline_start=baseline_start,
        baseline_end=baseline_end,
        current_start=current_start,
        current_end=current_end,
    )
    all_observations = tuple(observations)
    all_targeted = tuple(
        item
        for item in all_observations
        if item.role_id == role_id or item.parent_role_id == role_id
    )
    child_observations = tuple(
        item for item in all_targeted if item.parent_role_id == role_id
    )
    has_children = bool(child_observations)
    # Parent roles are never calculated from coarse JDs mapped directly to the
    # parent.  Once an explicit taxonomy relation exists, only leaf-child
    # observations feed the parent decomposition/generalization calculation.
    targeted = (
        child_observations
        if has_children
        else tuple(item for item in all_targeted if item.role_id == role_id)
    )
    policy_by_skill = {item.skill_id: item for item in policies}
    previous_by_item = {(item.item_type, item.item_id): item for item in previous_items}

    linked_count = len(targeted)
    missing_published = sum(item.published_at is None for item in targeted)
    low_role_confidence = sum(
        item.role_confidence < settings.minimum_role_confidence
        for item in targeted
        if item.published_at is not None
    )
    eligible = tuple(
        item
        for item in targeted
        if item.published_at is not None
        and item.role_confidence >= settings.minimum_role_confidence
    )
    baseline_raw = _in_window(eligible, baseline_start, baseline_end)
    current_raw = _in_window(eligible, current_start, current_end)
    selected_cohort = _select_common_cohort(
        baseline_raw,
        current_raw,
        preferred_cohort=preferred_cohort,
    )
    baseline = _prepare_window(
        baseline_raw,
        cohort=selected_cohort,
        reference_time=current_end,
        settings=settings,
    )
    current = _prepare_window(
        current_raw,
        cohort=selected_cohort,
        reference_time=current_end,
        settings=settings,
    )
    overlap_hashes = {item.observation.content_hash for item in baseline.postings} & {
        item.observation.content_hash for item in current.postings
    }
    if overlap_hashes:
        baseline_postings = tuple(
            item
            for item in baseline.postings
            if item.observation.content_hash not in overlap_hashes
        )
        (
            weighted_total,
            effective_sample_size,
            company_keys,
            source_ids,
        ) = _window_metrics(baseline_postings)
        baseline = replace(
            baseline,
            postings=baseline_postings,
            skill_aggregates=_aggregate_window_skills(baseline_postings),
            weighted_total=weighted_total,
            effective_sample_size_value=effective_sample_size,
            company_keys=company_keys,
            source_ids=source_ids,
            duplicate_count=baseline.duplicate_count + len(overlap_hashes),
        )

    source_overlap = _source_mix_overlap(baseline, current)
    published_coverage = (
        (linked_count - missing_published) / linked_count if linked_count else 0.0
    )
    readiness_reasons = _readiness_reasons(
        selected_cohort=selected_cohort,
        baseline=baseline,
        current=current,
        source_overlap=source_overlap,
        published_coverage=published_coverage,
        settings=settings,
    )
    hot_skill_ids = _global_hot_topic_skill_ids(
        all_observations,
        baseline_start=baseline_start,
        baseline_end=baseline_end,
        current_start=current_start,
        current_end=current_end,
        policies=policy_by_skill,
        settings=settings,
    )
    diagnostics = CapabilityAnalysisDiagnostics(
        ready=not readiness_reasons,
        reason_codes=tuple(readiness_reasons),
        linked_posting_count=linked_count,
        missing_published_at_count=missing_published,
        selected_cohort=selected_cohort,
        baseline_selected_count=len(baseline.postings),
        current_selected_count=len(current.postings),
        baseline_effective_sample_size=baseline.effective_sample_size,
        current_effective_sample_size=current.effective_sample_size,
        baseline_company_count=len(baseline.companies),
        current_company_count=len(current.companies),
        baseline_source_count=len(baseline.sources),
        current_source_count=len(current.sources),
        baseline_cohort_coverage=baseline.cohort_coverage,
        current_cohort_coverage=current.cohort_coverage,
        source_mix_overlap=source_overlap,
        duplicate_posting_count=(baseline.duplicate_count + current.duplicate_count),
        low_role_confidence_count=low_role_confidence,
        global_hot_topic_skill_ids=hot_skill_ids,
    )

    rolling = {
        days: _prepare_rolling_window(
            eligible,
            cohort=selected_cohort,
            end=current_end,
            days=days,
            settings=settings,
        )
        for days in (30, 90, 180, 365)
    }
    buckets = _prepare_buckets(
        eligible,
        cohort=selected_cohort,
        end=current_end,
        settings=settings,
    )
    skill_ids = _skill_ids(baseline) | _skill_ids(current)
    p_values = {
        skill_id: _weighted_two_sided_p_value(
            _skill_stats(baseline, skill_id),
            _skill_stats(current, skill_id),
        )
        for skill_id in skill_ids
    }
    accepted_hypotheses = benjamini_hochberg_rejections(
        p_values,
        false_discovery_rate=settings.false_discovery_rate,
    )

    items: list[ProfileItemCandidate] = []
    for skill_id in sorted(skill_ids):
        name = _skill_name(skill_id, baseline, current)
        policy = policy_by_skill.get(skill_id)
        generic_context = _is_generic_context(name, policy)
        previous = previous_by_item.get(("skill", skill_id))
        previous_level = previous.requirement_level if previous else "excluded"
        previous_trend = previous.trend_state if previous else "stable"
        baseline_stats = _skill_stats(baseline, skill_id)
        current_stats = _skill_stats(current, skill_id)
        bucket_prevalences = tuple(
            _skill_stats(bucket, skill_id).prevalence for bucket in buckets
        )
        requirement = _requirement_level(
            current_stats,
            bucket_prevalences=bucket_prevalences,
            previous=previous_level,
            settings=settings,
        )
        trend = _trend_state(
            baseline_stats,
            current_stats,
            bucket_prevalences=bucket_prevalences,
            previous=previous_trend,
            settings=settings,
        )
        composition = (
            _composition_for_skill(
                baseline,
                current,
                skill_id=skill_id,
                settings=settings,
            )
            if has_children
            else None
        )
        scope, specialization_role_id, parent_allowed = _scope_for_item(
            has_children=has_children,
            generic_context=generic_context,
            composition=composition,
            settings=settings,
        )
        context_support = (
            _resolve_generic_context(
                skill_id=skill_id,
                skill_name=name,
                role_name=role_name,
                current=current,
                settings=settings,
            )
            if generic_context
            else None
        )
        reasons: list[str] = []
        p_value = p_values.get(skill_id, 1.0)
        change_significant = skill_id in accepted_hypotheses
        material_change = _material_delta(
            baseline_stats,
            current_stats,
            settings=settings,
        )
        if material_change and not change_significant:
            # Do not let a non-significant fluctuation promote, demote, or
            # change trend.  Stable initial profiles with no material delta are
            # still eligible for publication.
            requirement = previous_level
            trend = previous_trend
            reasons.append("fdr_not_significant")
        if generic_context:
            requirement = "excluded"
            scope = "context_only"
            parent_allowed = False
            reasons.append("generic_context_blocked")
        if policy is not None and not policy.profile_eligible:
            requirement = "excluded"
            reasons.append("skill_policy_ineligible")
        if skill_id in hot_skill_ids:
            requirement = "excluded"
            reasons.append("global_hot_topic")
        if has_children and not parent_allowed and not generic_context:
            requirement = "excluded"
            reasons.append("parent_generalization_blocked")
        if not diagnostics.ready:
            reasons.append("analysis_not_ready")
        if current_stats.company_support_count < settings.minimum_companies:
            reasons.append("company_support_low")
        if current_stats.source_support_count < settings.minimum_sources:
            reasons.append("source_support_low")
        evidence_ids, source_posting_ids = _skill_evidence(
            current,
            skill_id,
            limit=settings.evidence_limit,
        )
        delta = current_stats.prevalence - baseline_stats.prevalence
        item = ProfileItemCandidate(
            item_type="skill",
            item_id=skill_id,
            name=name,
            requirement_level=requirement,
            trend_state=trend,
            scope=scope,
            baseline=baseline_stats,
            current=current_stats,
            prevalence_30d=_skill_stats(rolling[30], skill_id).prevalence,
            prevalence_90d=_skill_stats(rolling[90], skill_id).prevalence,
            prevalence_180d=_skill_stats(rolling[180], skill_id).prevalence,
            prevalence_365d=_skill_stats(rolling[365], skill_id).prevalence,
            delta_pp=delta,
            growth_ratio=_growth_ratio(
                baseline_stats.prevalence,
                current_stats.prevalence,
            ),
            trend_slope=_linear_slope(bucket_prevalences),
            confidence=_evidence_confidence(current_stats, settings=settings),
            change_confidence=1.0 - p_value,
            change_p_value=p_value,
            change_significant=change_significant,
            publishable=(
                diagnostics.ready
                and requirement != "excluded"
                and not generic_context
                and parent_allowed
            ),
            reason_codes=tuple(dict.fromkeys(reasons)),
            evidence_ids=evidence_ids,
            source_posting_ids=source_posting_ids,
            specialization_role_id=specialization_role_id,
            composition=composition,
            context=(context_support.resolution if context_support else None),
        )
        items.append(item)

        if context_support is not None and context_support.predicate is not None:
            derived = _derived_item(
                context=context_support.resolution,
                predicate=context_support.predicate,
                role_name=role_name,
                baseline=baseline,
                current=current,
                rolling=rolling,
                buckets=buckets,
                previous=previous_by_item.get(
                    (
                        "derived_capability",
                        context_support.resolution.derived_capability_id or "",
                    )
                ),
                diagnostics_ready=diagnostics.ready,
                has_children=has_children,
                settings=settings,
            )
            if derived is not None:
                items.append(derived)

    items = _deduplicate_items(items)
    events = _build_events(items, previous_by_item, accepted_hypotheses)
    return CapabilityProfileAnalysis(
        algorithm_version=settings.version,
        role_id=role_id,
        role_name=role_name,
        baseline_start=baseline_start,
        baseline_end=baseline_end,
        current_start=current_start,
        current_end=current_end,
        diagnostics=diagnostics,
        items=tuple(items),
        events=tuple(events),
    )


def _validate_request_windows(
    *,
    baseline_start: datetime,
    baseline_end: datetime,
    current_start: datetime,
    current_end: datetime,
) -> None:
    if baseline_start > baseline_end or current_start > current_end:
        raise ValueError("时间窗口起点不得晚于终点")
    if baseline_end >= current_start:
        raise ValueError("基准窗口必须早于且不得重叠当前窗口")


def _in_window(
    observations: Iterable[PostingObservation],
    start: datetime,
    end: datetime,
) -> tuple[PostingObservation, ...]:
    return tuple(
        item
        for item in observations
        if item.published_at is not None and start <= item.published_at <= end
    )


def _select_common_cohort(
    baseline: tuple[PostingObservation, ...],
    current: tuple[PostingObservation, ...],
    *,
    preferred_cohort: ExtractionCohort | None = None,
) -> ExtractionCohort | None:
    # Supplementation pins the cohort it is actively building. Returning that
    # cohort even while one window is still empty prevents an older common
    # cohort from masking an incomplete replay.
    if preferred_cohort is not None:
        return preferred_cohort
    baseline_counts = _cohort_unique_counts(baseline)
    current_counts = _cohort_unique_counts(current)
    common = set(baseline_counts) & set(current_counts)
    if not common:
        return None
    return min(
        common,
        key=lambda cohort: (
            -min(baseline_counts[cohort], current_counts[cohort]),
            -(baseline_counts[cohort] + current_counts[cohort]),
            cohort.key,
        ),
    )


def _cohort_unique_counts(
    observations: Iterable[PostingObservation],
) -> dict[ExtractionCohort, int]:
    values: dict[ExtractionCohort, set[str]] = defaultdict(set)
    for item in observations:
        if item.cohort is not None:
            values[item.cohort].add(item.content_hash)
    return {cohort: len(hashes) for cohort, hashes in values.items()}


def _prepare_window(
    observations: tuple[PostingObservation, ...],
    *,
    cohort: ExtractionCohort | None,
    reference_time: datetime,
    settings: CapabilityEvolutionConfig,
) -> _PreparedWindow:
    unique_all = {item.content_hash for item in observations}
    selected = tuple(item for item in observations if item.cohort == cohort)
    representatives: dict[str, PostingObservation] = {}
    for item in sorted(selected, key=_representative_order):
        representatives.setdefault(item.content_hash, item)
    raw_weights: dict[str, float] = {}
    employer_by_posting: dict[str, str | None] = {}
    employer_totals: dict[str, float] = defaultdict(float)
    for item in representatives.values():
        age_days = max(
            0.0, (reference_time - item.published_at).total_seconds() / 86400
        )
        decay = 2 ** (-age_days / settings.time_decay_half_life_days)
        value = max(0.0, item.source_weight) * item.role_confidence * decay
        raw_weights[item.posting_id] = value
        employer = _employer_key(item.company)
        employer_by_posting[item.posting_id] = employer
        if employer is not None:
            employer_totals[employer] += value
    weighted: list[_WeightedPosting] = []
    for item in sorted(representatives.values(), key=lambda value: value.posting_id):
        weight = raw_weights[item.posting_id]
        employer = employer_by_posting[item.posting_id]
        if (
            employer is not None
            and employer_totals[employer] > settings.employer_weight_cap
        ):
            weight *= settings.employer_weight_cap / employer_totals[employer]
        weighted.append(
            _WeightedPosting(
                observation=item,
                weight=weight,
                employer_key=employer,
                skill_by_id=_eligible_skill_map(
                    item.skills,
                    minimum_confidence=settings.minimum_skill_confidence,
                ),
            )
        )
    skill_aggregates = _aggregate_window_skills(weighted)
    weighted_total, effective_sample_size, company_keys, source_ids = _window_metrics(
        weighted
    )
    coverage = len(representatives) / len(unique_all) if unique_all else 0.0
    return _PreparedWindow(
        postings=tuple(weighted),
        skill_aggregates=skill_aggregates,
        weighted_total=weighted_total,
        effective_sample_size_value=effective_sample_size,
        company_keys=company_keys,
        source_ids=source_ids,
        raw_count=len(observations),
        deduplicated_count=len(unique_all),
        duplicate_count=max(0, len(observations) - len(unique_all)),
        cohort_coverage=coverage,
    )


def _representative_order(item: PostingObservation) -> tuple[float, datetime, str]:
    return (
        -(item.source_weight * item.role_confidence),
        item.collected_at,
        item.posting_id,
    )


def _eligible_skill_map(
    skills: tuple[SkillObservation, ...],
    *,
    minimum_confidence: float,
) -> dict[str, SkillObservation]:
    """Select one deterministic, eligible observation for each Skill."""
    selected: dict[str, SkillObservation] = {}
    for item in sorted(
        skills,
        key=lambda value: (
            value.skill_id,
            -value.confidence,
            _normalized(value.skill_name),
            value.skill_name,
        ),
    ):
        if item.confidence >= minimum_confidence:
            selected.setdefault(item.skill_id, item)
    return selected


def _aggregate_window_skills(
    postings: Iterable[_WeightedPosting],
) -> dict[str, _WindowSkillAggregate]:
    weighted_support: dict[str, float] = defaultdict(float)
    posting_counts: dict[str, int] = defaultdict(int)
    companies: dict[str, set[str]] = defaultdict(set)
    sources: dict[str, set[str]] = defaultdict(set)
    names: dict[str, set[str]] = defaultdict(set)
    for posting in postings:
        for skill_id, skill in posting.skill_by_id.items():
            weighted_support[skill_id] += posting.weight * max(
                0.0, min(1.0, skill.confidence)
            )
            posting_counts[skill_id] += 1
            if posting.employer_key is not None:
                companies[skill_id].add(posting.employer_key)
            sources[skill_id].add(posting.observation.source_id)
            names[skill_id].add(skill.skill_name)
    return {
        skill_id: _WindowSkillAggregate(
            name=min(
                names[skill_id],
                key=lambda value: (_normalized(value), value),
            ),
            weighted_support=weighted_support[skill_id],
            posting_support_count=posting_counts[skill_id],
            companies=frozenset(companies[skill_id]),
            sources=frozenset(sources[skill_id]),
        )
        for skill_id in sorted(weighted_support)
    }


def _window_metrics(
    postings: Iterable[_WeightedPosting],
) -> tuple[float, float, frozenset[str], frozenset[str]]:
    values = tuple(postings)
    weighted_total = sum(item.weight for item in values)
    squared_total = sum(item.weight * item.weight for item in values)
    effective_sample_size = (
        weighted_total * weighted_total / squared_total if squared_total > 0 else 0.0
    )
    return (
        weighted_total,
        effective_sample_size,
        frozenset(
            item.employer_key for item in values if item.employer_key is not None
        ),
        frozenset(item.observation.source_id for item in values),
    )


def _prepare_rolling_window(
    observations: tuple[PostingObservation, ...],
    *,
    cohort: ExtractionCohort | None,
    end: datetime,
    days: int,
    settings: CapabilityEvolutionConfig,
) -> _PreparedWindow:
    start = end - timedelta(days=days) + timedelta(microseconds=1)
    return _prepare_window(
        _in_window(observations, start, end),
        cohort=cohort,
        reference_time=end,
        settings=settings,
    )


def _prepare_buckets(
    observations: tuple[PostingObservation, ...],
    *,
    cohort: ExtractionCohort | None,
    end: datetime,
    settings: CapabilityEvolutionConfig,
) -> tuple[_PreparedWindow, ...]:
    buckets: list[_PreparedWindow] = []
    for offset in reversed(range(6)):
        bucket_end = end - timedelta(days=30 * offset)
        bucket_start = bucket_end - timedelta(days=30) + timedelta(microseconds=1)
        buckets.append(
            _prepare_window(
                _in_window(observations, bucket_start, bucket_end),
                cohort=cohort,
                reference_time=end,
                settings=settings,
            )
        )
    return tuple(buckets)


def _source_mix_overlap(
    baseline: _PreparedWindow,
    current: _PreparedWindow,
) -> float:
    baseline_counts: dict[str, float] = defaultdict(float)
    current_counts: dict[str, float] = defaultdict(float)
    for item in baseline.postings:
        baseline_counts[item.observation.source_id] += item.weight
    for item in current.postings:
        current_counts[item.observation.source_id] += item.weight
    baseline_total = sum(baseline_counts.values())
    current_total = sum(current_counts.values())
    if baseline_total <= 0 or current_total <= 0:
        return 0.0
    return sum(
        min(
            baseline_counts.get(source_id, 0.0) / baseline_total,
            current_counts.get(source_id, 0.0) / current_total,
        )
        for source_id in baseline_counts.keys() | current_counts.keys()
    )


def _readiness_reasons(
    *,
    selected_cohort: ExtractionCohort | None,
    baseline: _PreparedWindow,
    current: _PreparedWindow,
    source_overlap: float,
    published_coverage: float,
    settings: CapabilityEvolutionConfig,
) -> list[str]:
    reasons: list[str] = []
    if selected_cohort is None:
        reasons.append("no_common_extraction_cohort")
    elif selected_cohort.normalizer_version is None:
        reasons.append("unversioned_normalizer")
    if baseline.effective_sample_size < settings.minimum_effective_sample_size:
        reasons.append("baseline_effective_sample_too_small")
    if current.effective_sample_size < settings.minimum_effective_sample_size:
        reasons.append("current_effective_sample_too_small")
    if len(baseline.companies) < settings.minimum_companies:
        reasons.append("baseline_company_support_low")
    if len(current.companies) < settings.minimum_companies:
        reasons.append("current_company_support_low")
    if len(baseline.sources) < settings.minimum_sources:
        reasons.append("baseline_source_support_low")
    if len(current.sources) < settings.minimum_sources:
        reasons.append("current_source_support_low")
    if baseline.cohort_coverage < settings.minimum_cohort_coverage:
        reasons.append("baseline_cohort_coverage_low")
    if current.cohort_coverage < settings.minimum_cohort_coverage:
        reasons.append("current_cohort_coverage_low")
    if source_overlap < settings.minimum_source_mix_overlap:
        reasons.append("source_mix_shift_high")
    if published_coverage < settings.minimum_published_at_coverage:
        reasons.append("published_at_coverage_low")
    return reasons


def _skill_ids(window: _PreparedWindow) -> set[str]:
    return set(window.skill_aggregates)


def _skill_name(
    skill_id: str,
    baseline: _PreparedWindow,
    current: _PreparedWindow,
) -> str:
    values = [
        aggregate.name
        for window in (current, baseline)
        if (aggregate := window.skill_aggregates.get(skill_id)) is not None
    ]
    return (
        min(values, key=lambda value: (_normalized(value), value))
        if values
        else skill_id
    )


def _skill_stats(
    window: _PreparedWindow,
    skill_id: str,
) -> WindowStats:
    aggregate = window.skill_aggregates.get(skill_id)
    weighted_total = window.weighted_total
    return WindowStats(
        prevalence=(
            aggregate.weighted_support / weighted_total
            if aggregate is not None and weighted_total > 0
            else 0.0
        ),
        employer_prevalence=(
            len(aggregate.companies) / len(window.companies)
            if aggregate is not None and window.companies
            else 0.0
        ),
        posting_support_count=(
            aggregate.posting_support_count if aggregate is not None else 0
        ),
        company_support_count=(
            len(aggregate.companies) if aggregate is not None else 0
        ),
        source_support_count=(len(aggregate.sources) if aggregate is not None else 0),
        effective_sample_size=window.effective_sample_size,
        weighted_support=(aggregate.weighted_support if aggregate is not None else 0.0),
        weighted_total=weighted_total,
    )


def _predicate_stats(
    window: _PreparedWindow,
    *,
    predicate: Callable[[_WeightedPosting], bool],
    confidence: Callable[[_WeightedPosting], float] | None = None,
) -> WindowStats:
    total = window.weighted_total
    supported = [item for item in window.postings if predicate(item)]
    weighted_support = sum(
        item.weight * max(0.0, min(1.0, confidence(item) if confidence else 1.0))
        for item in supported
    )
    all_companies = window.companies
    supported_companies = {
        item.employer_key for item in supported if item.employer_key is not None
    }
    supported_sources = {item.observation.source_id for item in supported}
    return WindowStats(
        prevalence=(weighted_support / total if total > 0 else 0.0),
        employer_prevalence=(
            len(supported_companies) / len(all_companies) if all_companies else 0.0
        ),
        posting_support_count=len(supported),
        company_support_count=len(supported_companies),
        source_support_count=len(supported_sources),
        effective_sample_size=window.effective_sample_size,
        weighted_support=weighted_support,
        weighted_total=total,
    )


def _weighted_two_sided_p_value(
    baseline: WindowStats,
    current: WindowStats,
) -> float:
    n0 = baseline.effective_sample_size
    n1 = current.effective_sample_size
    if n0 <= 0 or n1 <= 0:
        return 1.0
    pooled = (baseline.prevalence * n0 + current.prevalence * n1) / (n0 + n1)
    if pooled <= 0 or pooled >= 1:
        return 1.0
    standard_error = sqrt(pooled * (1 - pooled) * (1 / n0 + 1 / n1))
    if standard_error <= 0:
        return 1.0
    z_score = (current.prevalence - baseline.prevalence) / standard_error
    return erfc(abs(z_score) / sqrt(2.0))


def _evidence_confidence(
    current: WindowStats,
    *,
    settings: CapabilityEvolutionConfig,
) -> float:
    """Score profile evidence independently from temporal change significance.

    The score rewards effective sample size, independent employers, source
    diversity, and a narrow prevalence interval.  Thresholds are versioned in
    ``CapabilityEvolutionConfig`` and the exact inputs remain in the payload.
    """
    if current.weighted_total <= 0 or current.effective_sample_size <= 0:
        return 0.0
    sample_score = min(
        1.0,
        current.effective_sample_size
        / max(1.0, 2.0 * settings.minimum_effective_sample_size),
    )
    company_score = min(
        1.0,
        current.company_support_count / max(1, 2 * settings.minimum_companies),
    )
    source_score = min(
        1.0,
        current.source_support_count / max(3, settings.minimum_sources + 1),
    )
    standard_error = sqrt(
        max(0.0, current.prevalence * (1.0 - current.prevalence))
        / current.effective_sample_size
    )
    precision_score = 1.0 - min(1.0, 2.0 * 1.96 * standard_error)
    return max(
        0.0,
        min(
            1.0,
            0.30 * sample_score
            + 0.30 * company_score
            + 0.20 * source_score
            + 0.20 * precision_score,
        ),
    )


def _requirement_level(
    current: WindowStats,
    *,
    bucket_prevalences: tuple[float, ...],
    previous: RequirementLevel,
    settings: CapabilityEvolutionConfig,
) -> RequirementLevel:
    support_ready = not (
        current.company_support_count < settings.minimum_companies
        or current.source_support_count < settings.minimum_sources
    )
    if previous == "core" and not _trailing_below(
        bucket_prevalences,
        settings.core_exit_prevalence,
        settings.core_exit_windows,
    ):
        return "core"
    if (
        support_ready
        and _trailing_threshold(
            bucket_prevalences,
            settings.core_enter_prevalence,
            settings.core_enter_windows,
        )
        and current.company_support_count >= settings.core_minimum_companies
    ):
        return "core"
    if previous in {"core", "common"} and not _trailing_below(
        bucket_prevalences,
        settings.common_exit_prevalence,
        settings.common_exit_windows,
    ):
        return "common"
    if (
        support_ready
        and _trailing_threshold(
            bucket_prevalences,
            settings.common_enter_prevalence,
            settings.common_enter_windows,
        )
        and current.company_support_count >= settings.common_minimum_companies
    ):
        return "common"
    if previous in {"core", "common", "optional"} and not _trailing_below(
        bucket_prevalences,
        settings.optional_exit_prevalence,
        settings.optional_exit_windows,
    ):
        return "optional"
    if support_ready and _trailing_threshold(
        bucket_prevalences,
        settings.optional_enter_prevalence,
        settings.optional_enter_windows,
    ):
        return "optional"
    return "excluded"


def _trend_state(
    baseline: WindowStats,
    current: WindowStats,
    *,
    bucket_prevalences: tuple[float, ...],
    previous: TrendState,
    settings: CapabilityEvolutionConfig,
) -> TrendState:
    delta = current.prevalence - baseline.prevalence
    ratio = _growth_ratio(baseline.prevalence, current.prevalence)
    if (
        current.prevalence >= settings.emerging_minimum_prevalence
        and delta >= settings.minimum_delta_pp
        and (ratio >= settings.minimum_growth_ratio or baseline.prevalence == 0)
        and _consecutive_direction(
            bucket_prevalences,
            direction=1,
            count=settings.trend_consecutive_windows,
        )
    ):
        return "emerging"
    if delta <= -settings.minimum_delta_pp and _consecutive_direction(
        bucket_prevalences,
        direction=-1,
        count=settings.trend_consecutive_windows,
    ):
        return "declining"
    if previous == "declining" and delta < 0:
        return "declining"
    return "stable"


def _trailing_threshold(
    values: tuple[float, ...], threshold: float, count: int
) -> bool:
    return len(values) >= count and all(value >= threshold for value in values[-count:])


def _trailing_below(values: tuple[float, ...], threshold: float, count: int) -> bool:
    return len(values) >= count and all(value < threshold for value in values[-count:])


def _consecutive_direction(
    values: tuple[float, ...], *, direction: int, count: int
) -> bool:
    if len(values) < count + 1:
        return False
    differences = [right - left for left, right in zip(values, values[1:])]
    trailing = differences[-count:]
    return all(value > 0 if direction > 0 else value < 0 for value in trailing)


def _linear_slope(values: tuple[float, ...]) -> float:
    if len(values) < 2:
        return 0.0
    mean_x = (len(values) - 1) / 2
    mean_y = sum(values) / len(values)
    denominator = sum((index - mean_x) ** 2 for index in range(len(values)))
    if denominator <= 0:
        return 0.0
    return (
        sum((index - mean_x) * (value - mean_y) for index, value in enumerate(values))
        / denominator
    )


def _growth_ratio(baseline: float, current: float) -> float:
    if baseline <= 0:
        # JSONB and strict JSON hashes cannot represent Infinity.  A bounded
        # sentinel still preserves the only decision-relevant fact: growth is
        # far above every configured entry threshold.
        return 1_000_000.0 if current > 0 else 1.0
    return current / baseline


def _material_delta(
    baseline: WindowStats,
    current: WindowStats,
    *,
    settings: CapabilityEvolutionConfig,
) -> bool:
    return abs(current.prevalence - baseline.prevalence) >= settings.minimum_delta_pp


def _composition_for_skill(
    baseline: _PreparedWindow,
    current: _PreparedWindow,
    *,
    skill_id: str,
    settings: CapabilityEvolutionConfig,
) -> CompositionBreakdown:
    return _composition_for_predicate(
        baseline,
        current,
        predicate=lambda item: skill_id in item.skill_by_id,
        settings=settings,
    )


def _composition_for_predicate(
    baseline: _PreparedWindow,
    current: _PreparedWindow,
    *,
    predicate: Callable[[_WeightedPosting], bool],
    settings: CapabilityEvolutionConfig,
) -> CompositionBreakdown:
    child_ids = {
        item.observation.role_id
        for window in (baseline, current)
        for item in window.postings
    }
    totals0 = _child_weights(baseline)
    totals1 = _child_weights(current)
    grand0 = sum(totals0.values())
    grand1 = sum(totals1.values())
    within = 0.0
    composition = 0.0
    interaction = 0.0
    current_support: dict[str, float] = {}
    supporting_children: set[str] = set()
    for child_id in child_ids:
        pi0 = totals0.get(child_id, 0.0) / grand0 if grand0 > 0 else 0.0
        pi1 = totals1.get(child_id, 0.0) / grand1 if grand1 > 0 else 0.0
        p0 = _child_prevalence(baseline, child_id, predicate)
        p1 = _child_prevalence(current, child_id, predicate)
        within += pi0 * (p1 - p0)
        composition += (pi1 - pi0) * p0
        interaction += (pi1 - pi0) * (p1 - p0)
        support = sum(
            item.weight
            for item in current.postings
            if item.observation.role_id == child_id and predicate(item)
        )
        current_support[child_id] = support
        child_companies = {
            item.employer_key
            for item in current.postings
            if item.observation.role_id == child_id
            and predicate(item)
            and item.employer_key is not None
        }
        if p1 >= settings.optional_enter_prevalence and len(child_companies) >= 2:
            supporting_children.add(child_id)
    total_delta = within + composition + interaction
    mix_change = composition + interaction
    composition_ratio = (
        abs(mix_change) / abs(total_delta) if abs(total_delta) > 1e-12 else 0.0
    )
    total_support = sum(current_support.values())
    dominant_child = max(
        current_support,
        key=lambda item: (current_support[item], item),
        default=None,
    )
    dominant_contribution = (
        current_support.get(dominant_child, 0.0) / total_support
        if total_support > 0 and dominant_child is not None
        else 0.0
    )
    active_child_count = len(child_ids)
    return CompositionBreakdown(
        within_effect=within,
        composition_effect=composition,
        interaction_effect=interaction,
        composition_ratio=composition_ratio,
        dominant_child_role_id=dominant_child,
        dominant_child_contribution=dominant_contribution,
        supporting_child_count=len(supporting_children),
        active_child_count=active_child_count,
        supporting_child_ratio=(
            len(supporting_children) / active_child_count if active_child_count else 0.0
        ),
    )


def _child_weights(window: _PreparedWindow) -> dict[str, float]:
    values: dict[str, float] = defaultdict(float)
    for item in window.postings:
        values[item.observation.role_id] += item.weight
    return dict(values)


def _child_prevalence(
    window: _PreparedWindow,
    child_id: str,
    predicate: Callable[[_WeightedPosting], bool],
) -> float:
    total = sum(
        item.weight for item in window.postings if item.observation.role_id == child_id
    )
    support = sum(
        item.weight
        for item in window.postings
        if item.observation.role_id == child_id and predicate(item)
    )
    return support / total if total > 0 else 0.0


def _scope_for_item(
    *,
    has_children: bool,
    generic_context: bool,
    composition: CompositionBreakdown | None,
    settings: CapabilityEvolutionConfig,
) -> tuple[CapabilityScope, str | None, bool]:
    if generic_context:
        return "context_only", None, False
    if not has_children or composition is None:
        return "exact_role", None, True
    generalized = (
        (
            composition.supporting_child_count >= settings.parent_minimum_child_roles
            or composition.supporting_child_ratio
            >= settings.parent_minimum_child_coverage_ratio
        )
        and composition.dominant_child_contribution
        <= settings.parent_maximum_single_child_contribution
        and composition.composition_ratio
        <= settings.parent_maximum_composition_effect_ratio
        and (
            abs(composition.composition_effect + composition.interaction_effect) <= 0.01
            or abs(composition.within_effect)
            > abs(composition.composition_effect + composition.interaction_effect)
        )
    )
    if generalized:
        return "parent_generalized", None, True
    return (
        "child_specialization",
        composition.dominant_child_role_id,
        False,
    )


def _is_generic_context(
    skill_name: str,
    policy: SkillProfilePolicy | None,
) -> bool:
    if policy is not None and (
        policy.generic_context or policy.semantic_class == "generic_context"
    ):
        return True
    return _normalized(skill_name) in _GENERIC_CONTEXT_NAMES


def _resolve_generic_context(
    *,
    skill_id: str,
    skill_name: str,
    role_name: str,
    current: _PreparedWindow,
    settings: CapabilityEvolutionConfig,
) -> _ContextSupport:
    generic_postings = [
        item for item in current.postings if skill_id in item.skill_by_id
    ]
    generic_weight = sum(item.weight for item in generic_postings)
    if generic_weight <= 0:
        return _ContextSupport(
            resolution=ContextResolution(
                context_type="AMBIGUOUS",
                context_score=0.0,
                context_margin=0.0,
                support_company_count=0,
                evidence_grade="C",
                llm_review_recommended=False,
                reason_codes=("no_generic_context_support",),
            ),
            predicate=None,
        )

    predicates: dict[str, Callable[[_WeightedPosting], bool]] = {
        "AI_INFRASTRUCTURE": _is_ai_infrastructure_posting,
        "AI_MODEL_RND": lambda item: bool(_posting_skill_names(item) & _AI_MODEL_RND),
        "AI_APPLICATION_DEVELOPMENT": lambda item: bool(
            _posting_skill_names(item) & _AI_APPLICATION
        ),
        "AI_TOOL_USAGE": lambda item: bool(_posting_skill_names(item) & _AI_TOOL_USAGE),
    }
    weighted_scores = {
        context_type: sum(item.weight for item in generic_postings if predicate(item))
        / generic_weight
        for context_type, predicate in predicates.items()
    }
    ordered = sorted(
        weighted_scores.items(),
        key=lambda item: (-item[1], item[0]),
    )
    top_type, top_score = ordered[0]
    second_score = ordered[1][1] if len(ordered) > 1 else 0.0
    margin = top_score - second_score
    top_predicate = predicates[top_type]
    companies = {
        item.employer_key
        for item in generic_postings
        if top_predicate(item) and item.employer_key is not None
    }
    action_evidence = any(
        _AI_INFRA_ACTION_RE.search(_posting_evidence_text(item))
        for item in generic_postings
        if top_predicate(item)
    )
    evidence_grade = "A" if action_evidence else "B" if top_score > 0 else "C"
    role_allowed = bool(_OPERATIONS_ROLE_RE.search(role_name))
    passes = (
        top_type == "AI_INFRASTRUCTURE"
        and role_allowed
        and top_score >= settings.minimum_context_score
        and margin >= settings.minimum_context_margin
        and len(companies) >= settings.minimum_context_companies
    )
    reason_codes: list[str] = []
    if not role_allowed:
        reason_codes.append("role_context_mismatch")
    if top_score < settings.minimum_context_score:
        reason_codes.append("context_score_low")
    if margin < settings.minimum_context_margin:
        reason_codes.append("context_margin_low")
    if len(companies) < settings.minimum_context_companies:
        reason_codes.append("context_company_support_low")
    if evidence_grade == "C":
        reason_codes.append("generic_term_only")
    llm_recommended = (
        settings.llm_context_lower_trigger
        <= top_score
        <= settings.llm_context_upper_trigger
        and not passes
    )
    return _ContextSupport(
        resolution=ContextResolution(
            context_type=top_type,  # type: ignore[arg-type]
            context_score=top_score,
            context_margin=margin,
            support_company_count=len(companies),
            evidence_grade=evidence_grade,
            derived_capability_id=(
                "cap_ai_model_service_operations" if passes else None
            ),
            derived_capability_name=(
                "AI模型服务部署与运维"
                if passes and evidence_grade == "A"
                else "AI基础设施技术能力"
                if passes
                else None
            ),
            llm_review_recommended=llm_recommended,
            reason_codes=tuple(reason_codes),
        ),
        predicate=top_predicate if passes else None,
    )


def _is_ai_infrastructure_posting(item: _WeightedPosting) -> bool:
    names = _posting_skill_names(item)
    return bool(names & _AI_INFRA_SPECIFIC) and bool(names & _AI_INFRA_OPERATIONS)


def _posting_skill_names(item: _WeightedPosting) -> frozenset[str]:
    return frozenset(
        _normalized(skill.skill_name) for skill in item.skill_by_id.values()
    )


def _posting_evidence_text(item: _WeightedPosting) -> str:
    return "\n".join(
        (
            item.observation.title,
            *(
                text
                for skill in item.skill_by_id.values()
                for text in skill.evidence_texts
            ),
        )
    )


def _derived_item(
    *,
    context: ContextResolution,
    predicate: Callable[[_WeightedPosting], bool],
    role_name: str,
    baseline: _PreparedWindow,
    current: _PreparedWindow,
    rolling: dict[int, _PreparedWindow],
    buckets: tuple[_PreparedWindow, ...],
    previous: PreviousProfileItem | None,
    diagnostics_ready: bool,
    has_children: bool,
    settings: CapabilityEvolutionConfig,
) -> ProfileItemCandidate | None:
    if context.derived_capability_id is None or context.derived_capability_name is None:
        return None
    previous_level = previous.requirement_level if previous else "excluded"
    previous_trend = previous.trend_state if previous else "stable"
    baseline_stats = _predicate_stats(baseline, predicate=predicate)
    current_stats = _predicate_stats(current, predicate=predicate)
    p_value = _weighted_two_sided_p_value(baseline_stats, current_stats)
    change_significant = p_value <= settings.false_discovery_rate
    bucket_values = tuple(
        _predicate_stats(bucket, predicate=predicate).prevalence for bucket in buckets
    )
    requirement = _requirement_level(
        current_stats,
        bucket_prevalences=bucket_values,
        previous=previous_level,
        settings=settings,
    )
    trend = _trend_state(
        baseline_stats,
        current_stats,
        bucket_prevalences=bucket_values,
        previous=previous_trend,
        settings=settings,
    )
    composition = (
        _composition_for_predicate(
            baseline,
            current,
            predicate=predicate,
            settings=settings,
        )
        if has_children
        else None
    )
    scope, specialization_role_id, parent_allowed = _scope_for_item(
        has_children=has_children,
        generic_context=False,
        composition=composition,
        settings=settings,
    )
    reasons: list[str] = ["derived_from_context_anchors"]
    if (
        _material_delta(
            baseline_stats,
            current_stats,
            settings=settings,
        )
        and not change_significant
    ):
        requirement = previous_level
        trend = previous_trend
        reasons.append("change_not_significant")
    if not parent_allowed:
        requirement = "excluded"
        reasons.append("parent_generalization_blocked")
    if not diagnostics_ready:
        reasons.append("analysis_not_ready")
    evidence_ids, posting_ids = _predicate_evidence(
        current,
        predicate=predicate,
        limit=settings.evidence_limit,
    )
    return ProfileItemCandidate(
        item_type="derived_capability",
        item_id=context.derived_capability_id,
        name=context.derived_capability_name,
        requirement_level=requirement,
        trend_state=trend,
        scope=scope,
        baseline=baseline_stats,
        current=current_stats,
        prevalence_30d=_predicate_stats(rolling[30], predicate=predicate).prevalence,
        prevalence_90d=_predicate_stats(rolling[90], predicate=predicate).prevalence,
        prevalence_180d=_predicate_stats(rolling[180], predicate=predicate).prevalence,
        prevalence_365d=_predicate_stats(rolling[365], predicate=predicate).prevalence,
        delta_pp=current_stats.prevalence - baseline_stats.prevalence,
        growth_ratio=_growth_ratio(
            baseline_stats.prevalence,
            current_stats.prevalence,
        ),
        trend_slope=_linear_slope(bucket_values),
        confidence=_evidence_confidence(current_stats, settings=settings),
        change_confidence=1.0 - p_value,
        change_p_value=p_value,
        change_significant=change_significant,
        publishable=(
            diagnostics_ready and requirement != "excluded" and parent_allowed
        ),
        reason_codes=tuple(reasons),
        evidence_ids=evidence_ids,
        source_posting_ids=posting_ids,
        specialization_role_id=specialization_role_id,
        composition=composition,
        context=context,
    )


def _skill_evidence(
    window: _PreparedWindow,
    skill_id: str,
    *,
    limit: int,
) -> tuple[tuple[str, ...], tuple[str, ...]]:
    evidence: set[str] = set()
    postings: set[str] = set()
    for item in window.postings:
        skill = item.skill_by_id.get(skill_id)
        if skill is None:
            continue
        evidence.update(skill.evidence_ids)
        postings.add(item.observation.posting_id)
    return tuple(sorted(evidence)[:limit]), tuple(sorted(postings)[:limit])


def _predicate_evidence(
    window: _PreparedWindow,
    *,
    predicate: Callable[[_WeightedPosting], bool],
    limit: int,
) -> tuple[tuple[str, ...], tuple[str, ...]]:
    evidence = {
        evidence_id
        for item in window.postings
        if predicate(item)
        for skill in item.skill_by_id.values()
        for evidence_id in skill.evidence_ids
    }
    postings = {
        item.observation.posting_id for item in window.postings if predicate(item)
    }
    return tuple(sorted(evidence)[:limit]), tuple(sorted(postings)[:limit])


def _deduplicate_items(
    items: list[ProfileItemCandidate],
) -> list[ProfileItemCandidate]:
    selected: dict[tuple[str, str], ProfileItemCandidate] = {}
    for item in items:
        key = (item.item_type, item.item_id)
        existing = selected.get(key)
        if existing is None or (
            item.confidence,
            item.current.prevalence,
            item.name,
        ) > (
            existing.confidence,
            existing.current.prevalence,
            existing.name,
        ):
            selected[key] = item
    return [selected[key] for key in sorted(selected)]


def _build_events(
    items: list[ProfileItemCandidate],
    previous: dict[tuple[str, str], PreviousProfileItem],
    accepted_hypotheses: frozenset[str],
) -> list[EvolutionEvent]:
    events: list[EvolutionEvent] = []
    seen = {(item.item_type, item.item_id) for item in items}
    for item in items:
        old = previous.get((item.item_type, item.item_id))
        old_level = old.requirement_level if old else "excluded"
        old_trend = old.trend_state if old else "stable"
        event_type = None
        if item.scope == "child_specialization" and item.delta_pp > 0:
            event_type = "SPECIALIZATION_EMERGED"
        elif item.scope == "context_only" and (
            item.item_id in accepted_hypotheses or item.trend_state == "emerging"
        ):
            event_type = "CONTEXT_RECLASSIFIED"
        elif item.scope == "parent_generalized" and old_level == "excluded":
            event_type = "PARENT_GENERALIZED"
        elif _LEVEL_RANK[item.requirement_level] > _LEVEL_RANK[old_level]:
            event_type = "ITEM_ADDED" if old_level == "excluded" else "ITEM_PROMOTED"
        elif _LEVEL_RANK[item.requirement_level] < _LEVEL_RANK[old_level]:
            event_type = (
                "ITEM_REMOVED"
                if item.requirement_level == "excluded"
                else "ITEM_DEMOTED"
            )
        elif item.trend_state == "declining" and old_trend != "declining":
            event_type = "ITEM_DECLINING"
        if event_type is None:
            continue
        events.append(
            EvolutionEvent(
                event_type=event_type,  # type: ignore[arg-type]
                item_type=item.item_type,
                item_id=item.item_id,
                name=item.name,
                before_requirement_level=old_level,
                after_requirement_level=item.requirement_level,
                before_trend_state=old_trend,
                after_trend_state=item.trend_state,
                scope=item.scope,
                confidence=item.change_confidence,
                reason_codes=item.reason_codes,
            )
        )
    for key, old in previous.items():
        if key in seen or old.requirement_level == "excluded":
            continue
        events.append(
            EvolutionEvent(
                event_type="ITEM_REMOVED",
                item_type=old.item_type,
                item_id=old.item_id,
                name=old.item_id,
                before_requirement_level=old.requirement_level,
                after_requirement_level="excluded",
                before_trend_state=old.trend_state,
                after_trend_state="declining",
                scope=old.scope,
                confidence=0.0,
                reason_codes=("no_current_support",),
            )
        )
    return sorted(
        events, key=lambda item: (item.event_type, item.item_type, item.item_id)
    )


def _global_hot_topic_skill_ids(
    observations: tuple[PostingObservation, ...],
    *,
    baseline_start: datetime,
    baseline_end: datetime,
    current_start: datetime,
    current_end: datetime,
    policies: dict[str, SkillProfilePolicy],
    settings: CapabilityEvolutionConfig,
) -> tuple[str, ...]:
    generic_ids: set[str] = set()
    names: dict[str, str] = {}
    for posting in observations:
        for skill in posting.skills:
            names.setdefault(skill.skill_id, skill.skill_name)
            if _is_generic_context(skill.skill_name, policies.get(skill.skill_id)):
                generic_ids.add(skill.skill_id)
    hot: list[str] = []
    role_ids = {item.role_id for item in observations}
    for skill_id in sorted(generic_ids):
        growing_roles = 0
        for child_role_id in role_ids:
            role_observations = tuple(
                item
                for item in observations
                if item.role_id == child_role_id and item.published_at is not None
            )
            early = _simple_prevalence(
                role_observations,
                skill_id=skill_id,
                start=baseline_start,
                end=baseline_end,
            )
            recent = _simple_prevalence(
                role_observations,
                skill_id=skill_id,
                start=current_start,
                end=current_end,
            )
            if (
                recent >= settings.emerging_minimum_prevalence
                and recent - early >= settings.minimum_delta_pp
            ):
                growing_roles += 1
        if growing_roles >= settings.global_hot_topic_min_roles:
            hot.append(skill_id)
    return tuple(hot)


def _simple_prevalence(
    observations: tuple[PostingObservation, ...],
    *,
    skill_id: str,
    start: datetime,
    end: datetime,
) -> float:
    values = {
        item.content_hash: item
        for item in observations
        if item.published_at is not None and start <= item.published_at <= end
    }
    if not values:
        return 0.0
    support = sum(
        any(skill.skill_id == skill_id for skill in item.skills)
        for item in values.values()
    )
    return support / len(values)


@lru_cache(maxsize=16_384)
def _employer_key(company: str | None) -> str | None:
    if company is None:
        return None
    value = _normalized(company)
    return value or None


@lru_cache(maxsize=16_384)
def _normalized(value: str) -> str:
    normalized = unicodedata.normalize("NFKC", value).casefold()
    return "".join(
        char for char in normalized if char.isalnum() or "\u4e00" <= char <= "\u9fff"
    )


__all__ = ["analyze_role_capabilities"]
