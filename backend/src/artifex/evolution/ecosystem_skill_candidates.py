"""Build formal-skill candidates from verified ecosystem topic signals.

This module is deliberately independent from Jobs and database sessions.  It
defines the promotion gate once, so a candidate can be persisted by a scan and
the exact same immutable DTO can later be consumed by directed Job generation.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from hashlib import sha256
from typing import Callable, Iterable

from artifex.evolution.ecosystem_schema import TrendTopicSignal
from artifex.evolution.ecosystem_topics import TOPIC_DEFINITIONS, TopicDefinition
from artifex.models.enums import SkillCategory
from artifex.ontology import normalize_ontology_name


# 每个候选最多保留的证据 / 主题 id 数；截断前按验证信号优先排序，见 _evidence_priority。
_MAX_CANDIDATE_EVIDENCE = 16
_MAX_CANDIDATE_TOPICS = 4
_NON_CAPABILITY_TOPIC_TYPES = frozenset(
    {
        "entity",
        "framework",
        "library",
        "model",
        "package",
        "project",
        "repository",
    }
)
_CATEGORY_ALIASES: tuple[tuple[SkillCategory, tuple[str, ...]], ...] = (
    (
        SkillCategory.CYBERSECURITY_PRIVACY,
        ("security", "cyber", "privacy", "安全", "隐私"),
    ),
    (
        SkillCategory.INFRASTRUCTURE_NETWORK,
        ("cloud", "infrastructure", "network", "platform", "云", "基础设施"),
    ),
    (
        SkillCategory.DATA_AI,
        ("ai", "machine learning", "data", "model", "人工智能", "数据", "模型"),
    ),
    (
        SkillCategory.HARDWARE_AUTOMATION,
        ("hardware", "embedded", "robot", "芯片", "嵌入式", "硬件"),
    ),
    (
        SkillCategory.DESIGN_CREATIVE,
        ("frontend", "design", "creative", "前端", "设计"),
    ),
    (
        SkillCategory.SOFTWARE_DEVELOPMENT,
        (
            "developer",
            "development",
            "programming",
            "software",
            "systems",
            "rust",
            "javascript",
            "typescript",
            "开发",
            "编程",
            "软件",
        ),
    ),
)


@dataclass(frozen=True, slots=True)
class EcosystemSkillCandidateRecord:
    """A bounded candidate that can be bound to a workspace Skill later."""

    candidate_id: str
    capability_id: str
    normalized_name: str
    name: str
    category: str
    description: str
    lifecycle_state: str
    status: str
    confidence: float
    independent_event_count: int
    source_count: int
    source_role_count: int
    entity_count: int
    practice_source_count: int
    evidence_ids: tuple[str, ...]
    topic_ids: tuple[str, ...]
    aliases: tuple[str, ...]
    verification_reasons: tuple[str, ...]
    first_seen_at: datetime
    last_seen_at: datetime

    @property
    def ecosystem_evidence_ids(self) -> tuple[str, ...]:
        """Alias used by the generation and extraction contracts."""

        return self.evidence_ids


def build_ecosystem_skill_candidates(
    signals: Iterable[TrendTopicSignal],
    *,
    definitions: Iterable[TopicDefinition] = TOPIC_DEFINITIONS,
) -> tuple[EcosystemSkillCandidateRecord, ...]:
    """Promote topic signals to observed/verified skill candidates.

    A candidate is *verified* only when the signal has independent events,
    multiple source roles and entities, at least one practice source, a mature
    lifecycle, and sufficient confidence.  Product-only topic identities stay
    observed until a durable capability or role relation exists.
    """

    definitions_by_id = {item.topic_id: item for item in definitions}
    grouped: dict[str, list[tuple[TrendTopicSignal, TopicDefinition | None]]] = {}
    for signal in signals:
        name = _candidate_name(signal)
        normalized_name = normalize_ontology_name(name)
        if not normalized_name or not signal.evidence_ids:
            continue
        definition = definitions_by_id.get(signal.topic_id)
        if definition is None and signal.parent_topic_id is not None:
            definition = definitions_by_id.get(signal.parent_topic_id)
        capability_id = signal.capability_id.strip() or f"cap_{normalized_name}"
        # ``capability_id`` is the durable identity.  Dynamic child topics can
        # change their display name while inheriting the parent capability;
        # splitting those observations would violate the database's one-row
        # per capability invariant and make promotion non-idempotent.
        group_key = capability_id
        grouped.setdefault(group_key, []).append((signal, definition))

    records: list[EcosystemSkillCandidateRecord] = []
    for values in grouped.values():
        signals_for_candidate = tuple(
            sorted(
                values,
                key=lambda item: (
                    -int(_is_verified_signal(*item)),
                    -item[0].confidence,
                    -len(item[0].evidence_ids),
                    item[0].topic_id,
                ),
            )
        )
        primary, primary_definition = signals_for_candidate[0]
        name = _candidate_name(primary)
        normalized_name = normalize_ontology_name(name)
        capability_id = primary.capability_id.strip() or f"cap_{normalized_name}"
        # 证据与主题按「验证信号优先，再按置信度 / 新近度」排序后截断，而不是按
        # id 字典序截断：否则一个 verified 候选可能一条支撑其验证的证据都留不下。
        evidence_ids = _bounded_priority_ids(
            signals_for_candidate,
            ids=lambda signal: signal.evidence_ids,
            limit=_MAX_CANDIDATE_EVIDENCE,
        )
        topic_ids = _bounded_priority_ids(
            signals_for_candidate,
            ids=lambda signal: (signal.topic_id,),
            limit=_MAX_CANDIDATE_TOPICS,
        )
        aliases = tuple(
            dict.fromkeys(
                value.strip()
                for signal, _ in signals_for_candidate
                for value in (
                    signal.topic_name,
                    signal.canonical_name,
                    signal.capability_name,
                    *signal.aliases,
                    *signal.concepts,
                    *signal.use_cases,
                )
                if value and value.strip()
            )
        )[:20]
        verified = any(
            _is_verified_signal(signal, definition)
            for signal, definition in signals_for_candidate
        )
        reasons = (
            (
                "ecosystem_evidence",
                "independent_cross_source",
                "practice_source",
                "mature_lifecycle",
                "confidence_threshold",
            )
            if verified
            else ("ecosystem_observation_pending_verification",)
        )
        category = _skill_category(primary, primary_definition)
        records.append(
            EcosystemSkillCandidateRecord(
                candidate_id=_candidate_id(capability_id),
                capability_id=capability_id,
                normalized_name=normalized_name,
                name=name,
                category=category,
                description=(
                    primary.description.strip() or f"由生态证据支持的 {name} 工程能力"
                )[:1600],
                lifecycle_state=primary.lifecycle_state,
                status="verified" if verified else "observed",
                confidence=max(
                    signal.confidence for signal, _ in signals_for_candidate
                ),
                independent_event_count=max(
                    signal.independent_event_count
                    for signal, _ in signals_for_candidate
                ),
                source_count=max(
                    signal.source_count for signal, _ in signals_for_candidate
                ),
                source_role_count=max(
                    signal.source_role_count for signal, _ in signals_for_candidate
                ),
                entity_count=max(
                    signal.entity_count for signal, _ in signals_for_candidate
                ),
                practice_source_count=max(
                    signal.practice_source_count for signal, _ in signals_for_candidate
                ),
                evidence_ids=evidence_ids,
                topic_ids=topic_ids,
                aliases=aliases,
                verification_reasons=reasons,
                first_seen_at=min(
                    signal.first_seen_at for signal, _ in signals_for_candidate
                ),
                last_seen_at=max(
                    signal.last_seen_at for signal, _ in signals_for_candidate
                ),
            )
        )
    return tuple(sorted(records, key=lambda item: item.candidate_id))


def _candidate_name(signal: TrendTopicSignal) -> str:
    return (
        signal.capability_name.strip()
        or signal.topic_name.strip()
        or signal.canonical_name.strip()
    )


def _evidence_priority(
    item: tuple[TrendTopicSignal, TopicDefinition | None],
) -> tuple[int, float, float, str]:
    """证据保留优先级：能让候选通过验证的信号最先，其次置信度高、最近出现的信号。"""

    signal, definition = item
    return (
        -int(_is_verified_signal(signal, definition)),
        -signal.confidence,
        -signal.last_seen_at.timestamp(),
        signal.topic_id,
    )


def _bounded_priority_ids(
    signals: Iterable[tuple[TrendTopicSignal, TopicDefinition | None]],
    *,
    ids: Callable[[TrendTopicSignal], Iterable[str]],
    limit: int,
) -> tuple[str, ...]:
    """按 :func:`_evidence_priority` 逐信号收集去重后的 id，再截断到 ``limit``。"""

    ordered = dict.fromkeys(
        value
        for signal, _ in sorted(signals, key=_evidence_priority)
        for value in ids(signal)
    )
    return tuple(ordered)[:limit]


def _is_verified_signal(
    signal: TrendTopicSignal,
    definition: TopicDefinition | None,
) -> bool:
    if not signal.evidence_ids or signal.confidence < 0.65:
        return False
    if signal.topic_type.casefold() in _NON_CAPABILITY_TOPIC_TYPES:
        return False
    if signal.lifecycle_state not in {"rising", "established", "stable"}:
        return False
    if (
        signal.independent_event_count < 2
        or signal.source_count < 2
        or signal.source_role_count < 2
        or signal.entity_count < 2
        or signal.practice_source_count < 1
    ):
        return False
    if definition is not None:
        if definition.impacts and not any(
            impact.relation != "TOOL" and impact.relation != "IRRELEVANT"
            for impact in definition.impacts
        ):
            return False
        if not definition.impacts and definition.created_by == "seed":
            return False
    return True


def _skill_category(
    signal: TrendTopicSignal,
    definition: TopicDefinition | None,
) -> str:
    value = " ".join(
        (
            signal.topic_name,
            signal.capability_name,
            signal.description,
            *signal.categories,
            *signal.ecosystems,
            *(definition.categories if definition is not None else ()),
        )
    ).casefold()
    for category, aliases in _CATEGORY_ALIASES:
        if any(alias.casefold() in value for alias in aliases):
            return category.value
    return SkillCategory.DOMAIN_KNOWLEDGE.value


def _candidate_id(capability_id: str) -> str:
    digest = sha256(capability_id.encode()).hexdigest()[:32]
    return f"ecand_{digest}"


__all__ = [
    "EcosystemSkillCandidateRecord",
    "build_ecosystem_skill_candidates",
]
