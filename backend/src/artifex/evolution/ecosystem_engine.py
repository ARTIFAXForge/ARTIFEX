"""Evidence deduplication, topic trend scoring, and role-impact retrieval."""

from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass, replace
from datetime import datetime
from hashlib import sha256
from math import exp, log1p
import re
import unicodedata
from typing import Iterable
from urllib.parse import urlsplit

from artifex.evolution.ecosystem_discovery import (
    TopicDiscoveryReport,
    discover_topics,
    evidence_engagement_score,
)
from artifex.evolution.ecosystem_schema import (
    EcosystemEvent,
    EcosystemEvidence,
    RoleCapabilityImpact,
    TrendLifecycleState,
    TrendScoreBreakdown,
    TrendTopicSignal,
)
from artifex.evolution.ecosystem_topics import (
    TOPIC_DEFINITIONS,
    TopicDefinition,
    lifecycle_at_least,
    matched_topic_aliases,
    resolve_role_family,
    select_change_type,
)


_PRACTICE_SOURCE_ROLES = frozenset(
    {"usage_confirmation", "practitioner_adoption", "package_adoption"}
)
_CURRENT_ROLE_CONTEXT_TERMS: dict[str, tuple[str, ...]] = {
    "agent_interoperability": (
        "agent",
        "智能体",
        "mcp",
        "langgraph",
        "langchain",
    ),
    "frontend_application_architecture": (
        "react",
        "vue",
        "angular",
        "javascript",
        "typescript",
        "html",
        "css",
        "前端",
    ),
    "llm_inference_infrastructure": (
        "vllm",
        "sglang",
        "tensorrt-llm",
        "模型推理",
        "推理服务",
        "gpu",
        "cuda",
        "模型服务",
    ),
    "modern_observability": (
        "prometheus",
        "grafana",
        "可观测",
        "监控",
        "日志",
        "追踪",
        "遥测",
        "告警",
    ),
    "platform_engineering": (
        "kubernetes",
        "docker",
        "gitops",
        "devops",
        "容器",
        "云计算",
        "平台运维",
        "交付",
    ),
    "retrieval_augmented_systems": (
        "rag",
        "向量检索",
        "向量数据库",
        "检索增强",
        "pgvector",
        "qdrant",
        "milvus",
    ),
    "rust_systems_engineering": ("rust", "cargo", "tokio", "axum"),
}
_TITLE_STOPWORDS = frozenset(
    {
        "a",
        "an",
        "and",
        "are",
        "for",
        "from",
        "in",
        "is",
        "of",
        "on",
        "the",
        "to",
        "with",
        "using",
        "new",
        "release",
        "released",
        "introducing",
    }
)


@dataclass(frozen=True, slots=True)
class _EvidenceMatch:
    definition: TopicDefinition
    evidence: EcosystemEvidence
    event_key: str
    title_tokens: frozenset[str]


@dataclass(frozen=True, slots=True)
class _JdConfirmation:
    score: float
    company_count: int
    source_count: int
    posting_count: int
    prevalence: float
    evidence_ids: tuple[str, ...]
    source_posting_ids: tuple[str, ...]


def build_trend_signals(
    evidence: Iterable[EcosystemEvidence],
    *,
    now: datetime,
    previous_signals: Iterable[TrendTopicSignal] = (),
    unavailable_source_types: Iterable[str] = (),
    definitions: tuple[TopicDefinition, ...] = TOPIC_DEFINITIONS,
    discovery_report: TopicDiscoveryReport | None = None,
    freeze_unobserved_topics: bool = False,
) -> tuple[TrendTopicSignal, ...]:
    """Build one bounded topic snapshot from a global evidence pool.

    Duplicate reposts are collapsed into an :class:`EcosystemEvent`.  Source
    diversity is reported, but several sources repeating one repository launch
    still contribute only one independent event to confidence.
    """
    if now.tzinfo is None:
        raise ValueError("trend analysis time must be timezone-aware")
    evidence_values = tuple(evidence)
    previous_values = tuple(previous_signals)
    discovery = discovery_report or discover_topics(
        evidence_values,
        now=now,
        definitions=definitions,
        previous_signals=previous_values,
    )
    previous_by_topic = {item.topic_id: item for item in previous_values}
    unavailable_sources = frozenset(unavailable_source_types)
    definition_by_id = {item.topic_id: item for item in discovery.definitions}
    analyses_by_id = {item.evidence_id: item for item in discovery.analyses}
    matches: dict[str, list[_EvidenceMatch]] = defaultdict(list)
    for item in sorted(evidence_values, key=lambda value: value.evidence_id):
        for topic_id in discovery.assignments.get(item.evidence_id, ()):
            definition = definition_by_id.get(topic_id)
            if definition is None:
                continue
            matches[definition.topic_id].append(
                _EvidenceMatch(
                    definition=definition,
                    evidence=item,
                    event_key=_event_key(definition, item),
                    title_tokens=_title_tokens(item.title),
                )
            )

    signals: list[TrendTopicSignal] = []
    for topic_id in sorted(matches):
        topic_matches = matches[topic_id]
        definition = topic_matches[0].definition
        events = _deduplicate_events(topic_matches)
        if not events:
            continue
        weekly_score = _window_score(events, topic_matches, now=now, days=7)
        monthly_score = _window_score(events, topic_matches, now=now, days=30)
        quarterly_score = _window_score(events, topic_matches, now=now, days=90)
        sources = tuple(sorted({item.evidence.source_type for item in topic_matches}))
        source_roles = tuple(
            sorted({item.evidence.source_role for item in topic_matches})
        )
        entities = tuple(sorted({item.canonical_entity for item in events}))
        practice_source_count = len(
            {value for value in source_roles if value in _PRACTICE_SOURCE_ROLES}
        )
        momentum = _momentum(
            weekly=weekly_score,
            monthly=monthly_score,
            quarterly=quarterly_score,
            previous=previous_by_topic.get(topic_id),
        )
        lifecycle, lifecycle_reasons = _lifecycle_state(
            weekly=weekly_score,
            monthly=monthly_score,
            quarterly=quarterly_score,
            momentum=momentum,
            event_count=len(events),
            entity_count=len(entities),
            source_role_count=len(source_roles),
            practice_source_count=practice_source_count,
            previous=previous_by_topic.get(topic_id),
        )
        confidence = _topic_confidence(
            weekly=weekly_score,
            monthly=monthly_score,
            quarterly=quarterly_score,
            event_count=len(events),
            entity_count=len(entities),
            source_role_count=len(source_roles),
            practice_source_count=practice_source_count,
        )
        if (
            any(
                analyses_by_id[item.evidence.evidence_id].strong_singleton
                for item in topic_matches
                if item.evidence.evidence_id in analyses_by_id
            )
            and definition.created_by != "seed"
            and len(events) == 1
            and previous_by_topic.get(topic_id) is None
        ):
            lifecycle = "discovered"
            lifecycle_reasons = (
                "authoritative_singleton_discovery",
                "independent_confirmation_pending",
            )
            confidence = max(confidence, definition.discovery_confidence * 0.70)
        observed = tuple(item.evidence.observed_at for item in topic_matches)
        previous_signal = previous_by_topic.get(topic_id)
        evidence_ids = tuple(
            sorted(
                {evidence_id for event in events for evidence_id in event.evidence_ids}
            )
        )
        event_ids = tuple(event.event_id for event in events)
        first_seen_at = min(observed)
        last_seen_at = max(observed)
        if lifecycle in {"declining", "obsolete"} and previous_signal is not None:
            sources = tuple(sorted(set(sources) | set(previous_signal.source_types)))
            source_roles = tuple(
                sorted(set(source_roles) | set(previous_signal.source_roles))
            )
            entities = tuple(sorted(set(entities) | set(previous_signal.entities)))
            practice_source_count = len(
                {value for value in source_roles if value in _PRACTICE_SOURCE_ROLES}
            )
            confidence = max(confidence, previous_signal.confidence * 0.90)
            evidence_ids = tuple(
                sorted(set(evidence_ids) | set(previous_signal.evidence_ids))
            )
            event_ids = tuple(sorted(set(event_ids) | set(previous_signal.event_ids)))
            first_seen_at = min(first_seen_at, previous_signal.first_seen_at)
            last_seen_at = max(last_seen_at, previous_signal.last_seen_at)
        breakdown = _trend_score_breakdown(
            definition=definition,
            matches=topic_matches,
            events=events,
            previous=previous_signal,
            weekly=weekly_score,
            monthly=monthly_score,
            quarterly=quarterly_score,
            momentum=momentum,
            source_role_count=len(source_roles),
            analyses=analyses_by_id,
        )
        signals.append(
            TrendTopicSignal(
                topic_id=definition.topic_id,
                topic_name=definition.topic_name,
                capability_id=definition.capability_id,
                capability_name=definition.capability_name,
                lifecycle_state=lifecycle,
                weekly_score=weekly_score,
                monthly_score=monthly_score,
                quarterly_score=quarterly_score,
                momentum=momentum,
                confidence=confidence,
                independent_event_count=len(events),
                source_count=len(sources),
                source_role_count=len(source_roles),
                practice_source_count=practice_source_count,
                entity_count=len(entities),
                evidence_ids=evidence_ids,
                event_ids=event_ids,
                source_types=sources,
                source_roles=source_roles,
                entities=entities,
                first_seen_at=first_seen_at,
                last_seen_at=last_seen_at,
                reason_codes=tuple(lifecycle_reasons),
                canonical_name=definition.canonical_name or definition.topic_name,
                description=definition.description,
                topic_type=definition.topic_type,
                parent_topic_id=definition.parent_topic_id,
                aliases=definition.aliases,
                ecosystems=definition.ecosystems,
                categories=definition.categories,
                concepts=definition.concepts,
                use_cases=definition.use_cases,
                discovery_method=definition.discovery_method,  # type: ignore[arg-type]
                created_by=definition.created_by,
                score_breakdown=breakdown,
            )
        )
    for topic_id in sorted(set(previous_by_topic) - set(matches)):
        previous_signal = previous_by_topic[topic_id]
        definition = definition_by_id.get(topic_id)
        if (
            freeze_unobserved_topics
            and definition is not None
            and previous_signal.lifecycle_state not in {"dormant", "obsolete"}
        ):
            signals.append(
                replace(
                    previous_signal,
                    reason_codes=tuple(
                        dict.fromkeys(
                            (
                                *previous_signal.reason_codes,
                                "topic_modeling_incomplete",
                            )
                        )
                    ),
                )
            )
            continue
        if definition is None or previous_signal.lifecycle_state not in {
            "established",
            "stable",
            "declining",
        }:
            continue
        if unavailable_sources.intersection(previous_signal.source_types):
            signals.append(
                replace(
                    previous_signal,
                    reason_codes=tuple(
                        dict.fromkeys(
                            (
                                *previous_signal.reason_codes,
                                "source_coverage_incomplete",
                            )
                        )
                    ),
                )
            )
            continue
        momentum = _momentum(
            weekly=0.0,
            monthly=0.0,
            quarterly=0.0,
            previous=previous_signal,
        )
        lifecycle, lifecycle_reasons = _lifecycle_state(
            weekly=0.0,
            monthly=0.0,
            quarterly=0.0,
            momentum=momentum,
            event_count=0,
            entity_count=0,
            source_role_count=0,
            practice_source_count=0,
            previous=previous_signal,
        )
        if lifecycle == "obsolete" and previous_signal.created_by != "seed":
            lifecycle = "dormant"
            lifecycle_reasons = (
                "second_persistent_decline",
                "dynamic_topic_retained_for_future_reactivation",
            )
        signals.append(
            TrendTopicSignal(
                topic_id=definition.topic_id,
                topic_name=definition.topic_name,
                capability_id=definition.capability_id,
                capability_name=definition.capability_name,
                lifecycle_state=lifecycle,
                weekly_score=0.0,
                monthly_score=0.0,
                quarterly_score=0.0,
                momentum=momentum,
                confidence=previous_signal.confidence * 0.90,
                independent_event_count=previous_signal.independent_event_count,
                source_count=previous_signal.source_count,
                source_role_count=previous_signal.source_role_count,
                practice_source_count=previous_signal.practice_source_count,
                entity_count=previous_signal.entity_count,
                evidence_ids=previous_signal.evidence_ids,
                event_ids=previous_signal.event_ids,
                source_types=previous_signal.source_types,
                source_roles=previous_signal.source_roles,
                entities=previous_signal.entities,
                first_seen_at=previous_signal.first_seen_at,
                last_seen_at=previous_signal.last_seen_at,
                reason_codes=tuple(lifecycle_reasons),
                canonical_name=previous_signal.canonical_name,
                description=previous_signal.description,
                topic_type=previous_signal.topic_type,
                parent_topic_id=previous_signal.parent_topic_id,
                aliases=previous_signal.aliases,
                ecosystems=previous_signal.ecosystems,
                categories=previous_signal.categories,
                concepts=previous_signal.concepts,
                use_cases=previous_signal.use_cases,
                discovery_method=previous_signal.discovery_method,
                created_by=previous_signal.created_by,
                score_breakdown=previous_signal.score_breakdown,
            )
        )
    return tuple(sorted(signals, key=lambda item: item.topic_id))


def assess_role_impacts(
    signals: Iterable[TrendTopicSignal],
    *,
    role_name: str,
    role_field: str = "",
    previous_capability_ids: Iterable[str] = (),
    jd_items: Iterable[object] = (),
    definitions: tuple[TopicDefinition, ...] = TOPIC_DEFINITIONS,
) -> tuple[RoleCapabilityImpact, ...]:
    """Retrieve and assess only mapped ``Role x Trend`` pairs.

    The function is intentionally O(topics), not O(jobs * evidence).  Callers
    run it only after the global scanner has produced a small topic pool.
    """
    role_family = resolve_role_family(role_name, role_field)
    definition_by_id = {item.topic_id: item for item in definitions}
    previous = frozenset(previous_capability_ids)
    jd_values = tuple(jd_items)
    impacts: list[RoleCapabilityImpact] = []
    for signal in sorted(signals, key=lambda item: item.topic_id):
        if signal.lifecycle_state in {"discovered", "dormant"}:
            continue
        definition = definition_by_id.get(signal.topic_id)
        if definition is None and signal.parent_topic_id is not None:
            definition = definition_by_id.get(signal.parent_topic_id)
        if definition is None:
            continue
        rule = definition.impact_for(role_family)
        if rule is None or rule.relation == "IRRELEVANT":
            continue
        if signal.lifecycle_state in {"declining", "obsolete"} and (
            rule.capability_id not in previous
            and not previous.intersection(definition.replaces_capability_ids)
        ):
            continue
        context_definition = definition
        while context_definition.parent_topic_id is not None:
            inherited = definition_by_id.get(context_definition.parent_topic_id)
            inherited_rule = (
                inherited.impact_for(role_family) if inherited is not None else None
            )
            if (
                inherited is None
                or inherited_rule is None
                or inherited_rule.capability_id != rule.capability_id
            ):
                break
            context_definition = inherited
        jd = _jd_confirmation(context_definition, rule.capability_id, jd_values)
        current_role_supported = not jd_values or _current_role_context_matches(
            context_definition,
            rule.capability_name,
            jd_values,
        )
        change_type, related = select_change_type(
            lifecycle_state=signal.lifecycle_state,
            capability_id=rule.capability_id,
            previous_capability_ids=previous,
            definition=definition,
        )
        reasons: list[str] = [
            "ecosystem_evidence",
            f"role_relation_{rule.relation.lower()}",
        ]
        is_decline = signal.lifecycle_state in {"declining", "obsolete"}
        state_ready = is_decline or lifecycle_at_least(
            signal.lifecycle_state,
            rule.minimum_publish_state,
        )
        if not state_ready:
            reasons.append("trend_state_observation_only")
        if not signal.robust_cross_source:
            reasons.append("independent_cross_source_support_low")
        if rule.requires_practice_signal and signal.practice_source_count == 0:
            reasons.append("practice_signal_missing")
        if rule.requires_jd_confirmation and jd.score < 0.35:
            reasons.append("jd_confirmation_low")
        if not current_role_supported:
            reasons.append("role_family_transfer_without_current_keyword")
        if rule.relation == "TOOL":
            reasons.append("tool_not_stable_capability")
        confidence = _impact_confidence(signal, rule.relevance_score, jd.score)
        publishable = bool(
            state_ready
            and signal.robust_cross_source
            and (not rule.requires_practice_signal or signal.practice_source_count > 0)
            and (not rule.requires_jd_confirmation or jd.score >= 0.35)
            and (rule.relation != "TOOL" or current_role_supported)
            and not (
                rule.relation == "TOOL"
                and (
                    signal.lifecycle_state not in {"established", "stable"}
                    or jd.score < 0.50
                )
            )
            and confidence >= 0.65
        )
        if is_decline:
            # A downgrade/removal needs durable history.  One quiet scan does
            # not erase a previously published capability.
            publishable = bool(
                signal.robust_cross_source
                and (
                    not rule.requires_practice_signal
                    or signal.practice_source_count > 0
                )
                and confidence >= 0.65
                and signal.quarterly_score <= 0.20
                and change_type in {"DOWNGRADE", "REMOVE"}
                and (not rule.requires_jd_confirmation or jd.score < 0.50)
            )
            if not publishable:
                reasons.append("decline_not_persistent")
            if rule.requires_jd_confirmation and jd.score >= 0.50:
                reasons.append("jd_still_confirms_capability")
        impacts.append(
            RoleCapabilityImpact(
                topic_id=signal.topic_id,
                capability_id=rule.capability_id,
                capability_name=rule.capability_name,
                relation=rule.relation,
                usage_scenario=rule.usage_scenario,
                responsibility=rule.responsibility,
                relevance_score=rule.relevance_score,
                lifecycle_state=signal.lifecycle_state,
                change_type=change_type,
                confidence=confidence,
                publishable=publishable,
                ecosystem_evidence_ids=signal.evidence_ids,
                ecosystem_source_types=signal.source_types,
                jd_confirmation_score=jd.score,
                jd_company_count=jd.company_count,
                jd_source_count=jd.source_count,
                jd_posting_count=jd.posting_count,
                jd_prevalence=jd.prevalence,
                jd_evidence_ids=jd.evidence_ids,
                jd_source_posting_ids=jd.source_posting_ids,
                related_capability_ids=related,
                reason_codes=tuple(dict.fromkeys(reasons)),
            )
        )
    by_capability: dict[str, RoleCapabilityImpact] = {}
    for impact in impacts:
        previous_impact = by_capability.get(impact.capability_id)
        if previous_impact is None:
            by_capability[impact.capability_id] = impact
            continue
        preferred, additional = sorted(
            (previous_impact, impact),
            key=lambda item: (
                item.publishable,
                item.confidence,
                len(item.ecosystem_evidence_ids),
                item.relevance_score,
            ),
            reverse=True,
        )
        by_capability[impact.capability_id] = replace(
            preferred,
            ecosystem_evidence_ids=tuple(
                dict.fromkeys(
                    (
                        *preferred.ecosystem_evidence_ids,
                        *additional.ecosystem_evidence_ids,
                    )
                )
            ),
            ecosystem_source_types=tuple(
                dict.fromkeys(
                    (
                        *preferred.ecosystem_source_types,
                        *additional.ecosystem_source_types,
                    )
                )
            ),
            reason_codes=tuple(
                dict.fromkeys(
                    (
                        *preferred.reason_codes,
                        *additional.reason_codes,
                        "hierarchical_topic_capability_deduplicated",
                    )
                )
            ),
        )
    return tuple(sorted(by_capability.values(), key=lambda item: item.topic_id))


def _deduplicate_events(matches: list[_EvidenceMatch]) -> tuple[EcosystemEvent, ...]:
    groups: list[list[_EvidenceMatch]] = []
    for item in sorted(
        matches,
        key=lambda value: (
            value.event_key,
            value.evidence.observed_at,
            value.evidence.evidence_id,
        ),
    ):
        destination: list[_EvidenceMatch] | None = next(
            (group for group in groups if group[0].event_key == item.event_key),
            None,
        )
        if destination is None:
            destination = next(
                (
                    group
                    for group in groups
                    if abs(
                        (
                            group[0].evidence.observed_at - item.evidence.observed_at
                        ).total_seconds()
                    )
                    <= 7 * 24 * 60 * 60
                    and _jaccard(group[0].title_tokens, item.title_tokens) >= 0.78
                ),
                None,
            )
        if destination is None:
            groups.append([item])
        else:
            destination.append(item)

    events: list[EcosystemEvent] = []
    for group in groups:
        definition = group[0].definition
        evidence_values = tuple(item.evidence for item in group)
        entity = _representative_entity(evidence_values)
        source_types = tuple(sorted({item.source_type for item in evidence_values}))
        source_roles = tuple(sorted({item.source_role for item in evidence_values}))
        evidence_ids = tuple(sorted({item.evidence_id for item in evidence_values}))
        base_strength = max(_evidence_strength(item) for item in evidence_values)
        corroboration = min(0.12, 0.03 * max(0, len(source_roles) - 1))
        event_id = (
            "eco_event_"
            + sha256(
                f"{definition.topic_id}\x1f{group[0].event_key}".encode()
            ).hexdigest()[:24]
        )
        events.append(
            EcosystemEvent(
                event_id=event_id,
                topic_id=definition.topic_id,
                canonical_entity=entity,
                evidence_ids=evidence_ids,
                source_types=source_types,
                source_roles=source_roles,
                observed_at=max(item.observed_at for item in evidence_values),
                strength=min(1.0, base_strength + corroboration),
            )
        )
    return tuple(sorted(events, key=lambda item: item.event_id))


def _window_score(
    events: tuple[EcosystemEvent, ...],
    matches: list[_EvidenceMatch],
    *,
    now: datetime,
    days: int,
) -> float:
    evidence_by_id = {item.evidence.evidence_id: item.evidence for item in matches}
    contributions: list[float] = []
    for event in events:
        values = tuple(evidence_by_id[value] for value in event.evidence_ids)
        explicit = any(_window_days(item.time_window) <= days for item in values)
        age_days = max(
            0.0,
            (now - max(item.observed_at for item in values)).total_seconds() / 86400,
        )
        if not explicit and age_days > days:
            continue
        recency = 0.5 ** (age_days / max(1.0, days))
        contributions.append(event.strength * recency)
    if not contributions:
        return 0.0
    # Saturating evidence accumulation: ten reposts of one event remain one
    # contribution, while several independent projects can establish a topic.
    return min(1.0, 1.0 - exp(-sum(contributions) / 2.5))


def _momentum(
    *,
    weekly: float,
    monthly: float,
    quarterly: float,
    previous: TrendTopicSignal | None,
) -> float:
    current = 0.45 * weekly + 0.35 * monthly + 0.20 * quarterly
    if previous is None:
        persistence_baseline = 0.55 * quarterly + 0.45 * monthly
        return max(-1.0, min(1.0, current - 0.55 * persistence_baseline))
    prior = (
        0.45 * previous.weekly_score
        + 0.35 * previous.monthly_score
        + 0.20 * previous.quarterly_score
    )
    return max(-1.0, min(1.0, current - prior))


def _trend_score_breakdown(
    *,
    definition: TopicDefinition,
    matches: list[_EvidenceMatch],
    events: tuple[EcosystemEvent, ...],
    previous: TrendTopicSignal | None,
    weekly: float,
    monthly: float,
    quarterly: float,
    momentum: float,
    source_role_count: int,
    analyses: dict[str, object],
) -> TrendScoreBreakdown:
    volume = min(1.0, log1p(len(events)) / log1p(12))
    if previous is None:
        velocity = min(1.0, max(0.0, weekly - monthly * 0.65 + 0.35))
        acceleration = min(1.0, max(0.0, momentum + 0.35))
    else:
        prior = max(0.05, previous.weekly_score)
        velocity = min(1.0, max(0.0, (weekly - prior) / (prior + 0.25) + 0.35))
        acceleration = min(1.0, max(0.0, momentum - previous.momentum + 0.35))
    diversity = min(1.0, source_role_count / 4)
    engagement = max(
        (evidence_engagement_score(item.evidence) for item in matches),
        default=0.0,
    )
    understanding = [
        analyses[item.evidence.evidence_id]
        for item in matches
        if item.evidence.evidence_id in analyses
    ]
    novelty = max(
        (float(getattr(item, "novelty_hint", 0.0)) for item in understanding),
        default=0.0,
    )
    if definition.created_by != "seed" and previous is None:
        novelty = max(novelty, 0.78)
    persistence = min(1.0, 0.50 * monthly + 0.50 * quarterly)
    source_quality = max(
        (float(getattr(item, "source_quality_score", 0.0)) for item in understanding),
        default=max((item.evidence.source_weight for item in matches), default=0.0),
    )
    total = min(
        1.0,
        0.10 * volume
        + 0.19 * velocity
        + 0.15 * acceleration
        + 0.10 * diversity
        + 0.08 * engagement
        + 0.16 * novelty
        + 0.12 * persistence
        + 0.10 * source_quality,
    )
    return TrendScoreBreakdown(
        volume_score=volume,
        velocity_score=velocity,
        acceleration_score=acceleration,
        source_diversity_score=diversity,
        engagement_score=engagement,
        novelty_score=novelty,
        persistence_score=persistence,
        source_quality_score=source_quality,
        total_score=total,
    )


def _lifecycle_state(
    *,
    weekly: float,
    monthly: float,
    quarterly: float,
    momentum: float,
    event_count: int,
    entity_count: int,
    source_role_count: int,
    practice_source_count: int,
    previous: TrendTopicSignal | None,
) -> tuple[TrendLifecycleState, tuple[str, ...]]:
    reasons: list[str] = []
    if previous is not None and previous.lifecycle_state in {
        "established",
        "stable",
        "declining",
    }:
        if quarterly <= 0.10 and monthly <= 0.08:
            if previous.lifecycle_state == "declining":
                return "obsolete", ("second_persistent_decline",)
            return "declining", ("quarterly_signal_collapsed",)
        if momentum <= -0.20 and monthly < previous.monthly_score * 0.60:
            return "declining", ("sustained_negative_momentum",)
    if (
        quarterly >= 0.62
        and entity_count >= 3
        and source_role_count >= 3
        and practice_source_count >= 1
    ):
        if (
            previous is not None
            and previous.lifecycle_state in {"established", "stable"}
            and abs(momentum) <= 0.035
        ):
            return "stable", ("durable_established_signal",)
        reasons.append("persistent_cross_role_adoption")
        return "established", tuple(reasons)
    if (
        monthly >= 0.38
        and quarterly >= 0.25
        and event_count >= 2
        and entity_count >= 2
        and source_role_count >= 2
        and practice_source_count >= 1
    ):
        reasons.append("multi_window_cross_source_growth")
        return "rising", tuple(reasons)
    if max(weekly, monthly, quarterly) > 0:
        reasons.append("candidate_observation")
        if entity_count < 2:
            reasons.append("single_entity_hype_risk")
        if source_role_count < 2:
            reasons.append("source_correlation_risk")
        return "emerging", tuple(reasons)
    return "emerging", ("insufficient_signal",)


def _topic_confidence(
    *,
    weekly: float,
    monthly: float,
    quarterly: float,
    event_count: int,
    entity_count: int,
    source_role_count: int,
    practice_source_count: int,
) -> float:
    value = (
        0.10 * weekly
        + 0.22 * monthly
        + 0.28 * quarterly
        + 0.14 * min(1.0, event_count / 4)
        + 0.10 * min(1.0, entity_count / 3)
        + 0.10 * min(1.0, source_role_count / 3)
        + 0.06 * min(1.0, practice_source_count / 2)
    )
    return max(0.0, min(1.0, value))


def _impact_confidence(
    signal: TrendTopicSignal,
    relevance: float,
    jd_confirmation: float,
) -> float:
    value = (
        0.58 * signal.confidence
        + 0.27 * relevance
        + 0.10 * jd_confirmation
        + 0.05 * min(1.0, signal.practice_source_count)
    )
    return max(0.0, min(1.0, value))


def _jd_confirmation(
    definition: TopicDefinition,
    capability_id: str,
    items: tuple[object, ...],
) -> _JdConfirmation:
    matched: list[object] = []
    aliases = tuple(_normalize(value) for value in definition.aliases)
    for item in items:
        item_id = str(getattr(item, "item_id", ""))
        name = _normalize(str(getattr(item, "name", "")))
        if item_id == capability_id or any(
            alias and alias in name for alias in aliases
        ):
            matched.append(item)
    if not matched:
        return _JdConfirmation(0.0, 0, 0, 0, 0.0, (), ())
    current_values = [getattr(item, "current", None) for item in matched]
    current_values = [item for item in current_values if item is not None]
    if not current_values:
        return _JdConfirmation(0.0, 0, 0, 0, 0.0, (), ())
    company_count = max(
        int(getattr(value, "company_support_count", 0)) for value in current_values
    )
    source_count = max(
        int(getattr(value, "source_support_count", 0)) for value in current_values
    )
    posting_count = max(
        int(getattr(value, "posting_support_count", 0)) for value in current_values
    )
    prevalence = max(
        float(getattr(value, "prevalence", 0.0)) for value in current_values
    )
    evidence_ids = tuple(
        sorted(
            {
                str(value)
                for item in matched
                for value in getattr(item, "evidence_ids", ())
            }
        )
    )
    source_posting_ids = tuple(
        sorted(
            {
                str(value)
                for item in matched
                for value in getattr(item, "source_posting_ids", ())
            }
        )
    )
    # Counts add confidence gradually.  They never veto an ecosystem candidate.
    score = (
        0.40 * min(1.0, prevalence / 0.25)
        + 0.25 * min(1.0, log1p(company_count) / log1p(5))
        + 0.15 * min(1.0, source_count / 2)
        + 0.20 * min(1.0, log1p(posting_count) / log1p(10))
    )
    return _JdConfirmation(
        max(0.0, min(1.0, score)),
        company_count,
        source_count,
        posting_count,
        prevalence,
        evidence_ids,
        source_posting_ids,
    )


def _current_role_context_matches(
    definition: TopicDefinition,
    capability_name: str,
    items: tuple[object, ...],
) -> bool:
    terms = tuple(
        _normalize(value)
        for value in (
            *definition.aliases,
            definition.capability_name,
            capability_name,
            *_CURRENT_ROLE_CONTEXT_TERMS.get(definition.topic_id, ()),
        )
        if value
    )
    for item in items:
        name = _normalize(str(getattr(item, "name", "")))
        if name and any(term and term in name for term in terms):
            return True
    return False


def _event_key(definition: TopicDefinition, item: EcosystemEvidence) -> str:
    topic_id = definition.topic_id
    if item.source_type in {"npm", "pypi", "crates"}:
        aliases = matched_topic_aliases(item, definition, identity_only=True)
        if aliases:
            # Ten Vite plugins are one framework-family event, not ten
            # independent confirmations of frontend architecture adoption.
            canonical_alias = max(aliases, key=lambda value: len(_normalize(value)))
            return f"{topic_id}\x1fpackage_alias\x1f{_normalize(canonical_alias)}"
    entity = _normalize(item.canonical_entity or "")
    if entity:
        return f"{topic_id}\x1fentity\x1f{entity}"
    parsed = urlsplit(item.canonical_url)
    if item.source_type in {"hackernews", "reddit", "devto", "lobsters"}:
        url_identity = f"{parsed.hostname or ''}{parsed.path}".casefold()
        if url_identity:
            return f"{topic_id}\x1furl\x1f{url_identity}"
    tokens = " ".join(sorted(_title_tokens(item.title)))
    return f"{topic_id}\x1ftitle\x1f{tokens}"


def _representative_entity(values: tuple[EcosystemEvidence, ...]) -> str:
    entities = sorted(
        {
            _normalize(item.canonical_entity or "")
            for item in values
            if item.canonical_entity
        }
    )
    if entities:
        return entities[0]
    parsed = urlsplit(values[0].canonical_url)
    path = parsed.path.rstrip("/")
    return f"{parsed.hostname or 'web'}{path}".casefold()


def _evidence_strength(item: EcosystemEvidence) -> float:
    rank_strength = 1.0 if item.rank is None else 1 / (1 + 0.08 * (item.rank - 1))
    numeric_values = [
        float(value)
        for value in item.metrics.values()
        if isinstance(value, (int, float)) and not isinstance(value, bool) and value > 0
    ]
    metric_strength = (
        min(1.0, log1p(max(numeric_values)) / log1p(10_000)) if numeric_values else 0.35
    )
    return min(
        1.0,
        item.source_weight * (0.55 * rank_strength + 0.45 * metric_strength),
    )


def _window_days(value: str) -> int:
    return {
        "daily": 1,
        "weekly": 7,
        "monthly": 30,
        "quarterly": 90,
        "snapshot": 10_000,
    }[value]


def _title_tokens(value: str) -> frozenset[str]:
    return frozenset(
        token
        for token in re.findall(
            r"[a-z0-9+#.]{2,}|[\u4e00-\u9fff]{2,}", _normalize(value)
        )
        if token not in _TITLE_STOPWORDS
    )


def _jaccard(left: frozenset[str], right: frozenset[str]) -> float:
    if not left or not right:
        return 0.0
    return len(left & right) / len(left | right)


def _normalize(value: str) -> str:
    folded = unicodedata.normalize("NFKC", value).casefold()
    return " ".join(re.sub(r"[^\w+#.]+", " ", folded).split())


__all__ = ["assess_role_impacts", "build_trend_signals"]
