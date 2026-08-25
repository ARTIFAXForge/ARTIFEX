"""Stable contracts for developer-ecosystem trend evidence.

The ecosystem scanner is global: it collects a bounded public evidence pool
once, clusters it into durable capability topics, and only then retrieves
candidate roles.  Nothing in this module depends on a Job or a database
session, which keeps source collection reusable across every role.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from datetime import UTC, datetime
from hashlib import sha256
import json
from typing import Any, Literal
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit


EcosystemSourceType = Literal[
    "github",
    "gitee",
    "juejin",
    "csdn",
    "cnblogs",
    "v2ex",
    "homebrew",
    "huggingface",
    "hackernews",
    "stackoverflow",
    "devto",
    "reddit",
    "producthunt",
    "gitlab",
    "lobsters",
    "npm",
    "pypi",
    "crates",
]
EcosystemSourceRole = Literal[
    "project_discovery",
    "regional_discovery",
    "ai_ecosystem",
    "early_discussion",
    "usage_confirmation",
    "practitioner_adoption",
    "community_discussion",
    "product_launch",
    "package_adoption",
]
TrendWindow = Literal["daily", "weekly", "monthly", "quarterly", "snapshot"]
TrendLifecycleState = Literal[
    "discovered",
    "emerging",
    "rising",
    "established",
    "stable",
    "declining",
    "dormant",
    "obsolete",
]
EvidenceResolutionState = Literal[
    "existing_topic",
    "ambiguous",
    "novel_candidate",
    "noise",
]
TopicDiscoveryMethod = Literal[
    "seed",
    "semantic_match",
    "novelty_cluster",
    "strong_singleton",
    "llm_induction",
]
RoleRelation = Literal[
    "DIRECT",
    "ADJACENT",
    "INFRASTRUCTURE",
    "TOOL",
    "DOMAIN_DEPENDENCY",
    "IRRELEVANT",
]
CapabilityChangeType = Literal[
    "ADD",
    "UPGRADE",
    "DOWNGRADE",
    "REPLACE",
    "REMOVE",
    "MERGE",
    "SPLIT",
]


_TRACKING_QUERY_PREFIXES = ("utm_",)
_TRACKING_QUERY_KEYS = frozenset(
    {
        "ref",
        "ref_src",
        "source",
        "campaign",
        "fbclid",
        "gclid",
    }
)


@dataclass(frozen=True, slots=True)
class EcosystemEvidence:
    """One source-observable item before topic clustering.

    ``raw_text`` deliberately retains the bounded original title/description
    or discussion excerpt.  Search snippets can be stored, but are never
    treated as page contents or production-adoption proof.
    """

    source_type: EcosystemSourceType
    source_role: EcosystemSourceRole
    source_item_id: str
    url: str
    title: str
    raw_text: str
    published_at: datetime | None
    collected_at: datetime
    time_window: TrendWindow
    rank: int | None
    metrics: dict[str, int | float | str | bool | None] = field(default_factory=dict)
    canonical_entity: str | None = None
    entity_type: str | None = None
    tags: tuple[str, ...] = ()
    language: str | None = None
    source_weight: float = 1.0

    def __post_init__(self) -> None:
        if not self.source_item_id.strip():
            raise ValueError("source_item_id must not be blank")
        if not self.title.strip() or not self.raw_text.strip():
            raise ValueError("ecosystem evidence title/raw_text must not be blank")
        if self.rank is not None and self.rank < 1:
            raise ValueError("ecosystem evidence rank must be positive")
        if not 0 < self.source_weight <= 1:
            raise ValueError("ecosystem evidence source_weight must be within (0, 1]")
        if self.collected_at.tzinfo is None:
            raise ValueError("ecosystem evidence collected_at must be timezone-aware")
        if self.published_at is not None and self.published_at.tzinfo is None:
            raise ValueError("ecosystem evidence published_at must be timezone-aware")

    @property
    def canonical_url(self) -> str:
        return canonicalize_evidence_url(self.url)

    @property
    def content_digest(self) -> str:
        payload = {
            "canonical_url": self.canonical_url,
            "canonical_entity": self.canonical_entity,
            "title": " ".join(self.title.split()),
            "raw_text": " ".join(self.raw_text.split()),
            "metrics": self.metrics,
        }
        return _digest(payload)

    @property
    def evidence_id(self) -> str:
        digest = _digest(
            {
                "source_type": self.source_type,
                "source_item_id": self.source_item_id,
                "content_digest": self.content_digest,
            }
        )
        return f"eco_ev_{digest[:24]}"

    @property
    def observed_at(self) -> datetime:
        return self.published_at or self.collected_at

    def to_dict(self) -> dict[str, Any]:
        return {
            "evidence_id": self.evidence_id,
            "source_type": self.source_type,
            "source_role": self.source_role,
            "source_item_id": self.source_item_id,
            "url": self.url,
            "canonical_url": self.canonical_url,
            "title": self.title,
            "raw_text": self.raw_text,
            "published_at": (
                self.published_at.astimezone(UTC).isoformat()
                if self.published_at is not None
                else None
            ),
            "collected_at": self.collected_at.astimezone(UTC).isoformat(),
            "time_window": self.time_window,
            "rank": self.rank,
            "metrics": dict(self.metrics),
            "canonical_entity": self.canonical_entity,
            "entity_type": self.entity_type,
            "tags": list(self.tags),
            "language": self.language,
            "source_weight": self.source_weight,
            "content_digest": self.content_digest,
        }


@dataclass(frozen=True, slots=True)
class EcosystemEvent:
    """A deduplicated real-world event, potentially mentioned by many sources."""

    event_id: str
    topic_id: str
    canonical_entity: str
    evidence_ids: tuple[str, ...]
    source_types: tuple[EcosystemSourceType, ...]
    source_roles: tuple[EcosystemSourceRole, ...]
    observed_at: datetime
    strength: float

    def to_dict(self) -> dict[str, Any]:
        value = asdict(self)
        value["observed_at"] = self.observed_at.astimezone(UTC).isoformat()
        value["strength"] = round(self.strength, 6)
        value["evidence_ids"] = list(self.evidence_ids)
        value["source_types"] = list(self.source_types)
        value["source_roles"] = list(self.source_roles)
        return value


@dataclass(frozen=True, slots=True)
class EvidenceEntity:
    """An entity grounded in source metadata or the evidence text."""

    name: str
    entity_type: str
    confidence: float

    def to_dict(self) -> dict[str, Any]:
        return {
            "name": self.name,
            "entity_type": self.entity_type,
            "confidence": round(self.confidence, 6),
        }


@dataclass(frozen=True, slots=True)
class EvidenceSemanticAnalysis:
    """A complete, auditable understanding record for one raw evidence item."""

    evidence_id: str
    entities: tuple[EvidenceEntity, ...]
    concepts: tuple[str, ...]
    ecosystems: tuple[str, ...]
    categories: tuple[str, ...]
    use_cases: tuple[str, ...]
    embedding: tuple[float, ...]
    embedding_model: str
    resolution_state: EvidenceResolutionState
    novelty_hint: float
    quality_score: float
    source_quality_score: float
    matched_topic_ids: tuple[str, ...] = ()
    strong_singleton: bool = False
    reason_codes: tuple[str, ...] = ()

    def to_dict(self) -> dict[str, Any]:
        return {
            "evidence_id": self.evidence_id,
            "entities": [item.to_dict() for item in self.entities],
            "concepts": list(self.concepts),
            "ecosystems": list(self.ecosystems),
            "categories": list(self.categories),
            "use_cases": list(self.use_cases),
            "embedding": [round(value, 8) for value in self.embedding],
            "embedding_model": self.embedding_model,
            "resolution_state": self.resolution_state,
            "novelty_hint": round(self.novelty_hint, 6),
            "quality_score": round(self.quality_score, 6),
            "source_quality_score": round(self.source_quality_score, 6),
            "matched_topic_ids": list(self.matched_topic_ids),
            "strong_singleton": self.strong_singleton,
            "reason_codes": list(self.reason_codes),
        }


@dataclass(frozen=True, slots=True)
class NoveltyCandidate:
    """An unmatched evidence record retained until discovery resolves it."""

    candidate_id: str
    evidence_id: str
    cluster_id: str | None
    status: Literal["pending", "promoted", "noise", "ambiguous"]
    proposed_topic_id: str | None
    confidence: float
    discovery_method: TopicDiscoveryMethod | None
    reason_codes: tuple[str, ...] = ()

    def to_dict(self) -> dict[str, Any]:
        return {
            "candidate_id": self.candidate_id,
            "evidence_id": self.evidence_id,
            "cluster_id": self.cluster_id,
            "status": self.status,
            "proposed_topic_id": self.proposed_topic_id,
            "confidence": round(self.confidence, 6),
            "discovery_method": self.discovery_method,
            "reason_codes": list(self.reason_codes),
        }


@dataclass(frozen=True, slots=True)
class TrendScoreBreakdown:
    """Interpretable time-series features; raw volume cannot win alone."""

    volume_score: float = 0.0
    velocity_score: float = 0.0
    acceleration_score: float = 0.0
    source_diversity_score: float = 0.0
    engagement_score: float = 0.0
    novelty_score: float = 0.0
    persistence_score: float = 0.0
    source_quality_score: float = 0.0
    total_score: float = 0.0

    def to_dict(self) -> dict[str, float]:
        return {key: round(float(value), 6) for key, value in asdict(self).items()}


@dataclass(frozen=True, slots=True)
class TrendTopicSignal:
    """Versionable topic snapshot consumed by role retrieval and evaluation."""

    topic_id: str
    topic_name: str
    capability_id: str
    capability_name: str
    lifecycle_state: TrendLifecycleState
    weekly_score: float
    monthly_score: float
    quarterly_score: float
    momentum: float
    confidence: float
    independent_event_count: int
    source_count: int
    source_role_count: int
    practice_source_count: int
    entity_count: int
    evidence_ids: tuple[str, ...]
    event_ids: tuple[str, ...]
    source_types: tuple[EcosystemSourceType, ...]
    source_roles: tuple[EcosystemSourceRole, ...]
    entities: tuple[str, ...]
    first_seen_at: datetime
    last_seen_at: datetime
    reason_codes: tuple[str, ...] = ()
    canonical_name: str = ""
    description: str = ""
    topic_type: str = "technology"
    parent_topic_id: str | None = None
    aliases: tuple[str, ...] = ()
    ecosystems: tuple[str, ...] = ()
    categories: tuple[str, ...] = ()
    concepts: tuple[str, ...] = ()
    use_cases: tuple[str, ...] = ()
    discovery_method: TopicDiscoveryMethod = "seed"
    created_by: str = "seed"
    score_breakdown: TrendScoreBreakdown = field(default_factory=TrendScoreBreakdown)

    @property
    def robust_cross_source(self) -> bool:
        return (
            self.independent_event_count >= 2
            and self.source_role_count >= 2
            and self.entity_count >= 2
        )

    def to_dict(self) -> dict[str, Any]:
        value = asdict(self)
        for key in (
            "weekly_score",
            "monthly_score",
            "quarterly_score",
            "momentum",
            "confidence",
        ):
            value[key] = round(float(value[key]), 6)
        value["first_seen_at"] = self.first_seen_at.astimezone(UTC).isoformat()
        value["last_seen_at"] = self.last_seen_at.astimezone(UTC).isoformat()
        for key in (
            "evidence_ids",
            "event_ids",
            "source_types",
            "source_roles",
            "entities",
            "reason_codes",
            "aliases",
            "ecosystems",
            "categories",
            "concepts",
            "use_cases",
        ):
            value[key] = list(value[key])
        value["canonical_name"] = self.canonical_name or self.topic_name
        value["score_breakdown"] = self.score_breakdown.to_dict()
        value["robust_cross_source"] = self.robust_cross_source
        return value


@dataclass(frozen=True, slots=True)
class RoleCapabilityImpact:
    """Evidence-bounded conversion from one topic to one role capability."""

    topic_id: str
    capability_id: str
    capability_name: str
    relation: RoleRelation
    usage_scenario: str
    responsibility: str
    relevance_score: float
    lifecycle_state: TrendLifecycleState
    change_type: CapabilityChangeType
    confidence: float
    publishable: bool
    ecosystem_evidence_ids: tuple[str, ...]
    ecosystem_source_types: tuple[EcosystemSourceType, ...]
    jd_confirmation_score: float
    jd_company_count: int
    jd_source_count: int
    jd_posting_count: int
    jd_prevalence: float
    jd_evidence_ids: tuple[str, ...] = ()
    jd_source_posting_ids: tuple[str, ...] = ()
    related_capability_ids: tuple[str, ...] = ()
    reason_codes: tuple[str, ...] = ()

    def to_dict(self) -> dict[str, Any]:
        value = asdict(self)
        for key in (
            "relevance_score",
            "confidence",
            "jd_confirmation_score",
            "jd_prevalence",
        ):
            value[key] = round(float(value[key]), 6)
        for key in (
            "ecosystem_evidence_ids",
            "ecosystem_source_types",
            "jd_evidence_ids",
            "jd_source_posting_ids",
            "related_capability_ids",
            "reason_codes",
        ):
            value[key] = list(value[key])
        return value


@dataclass(frozen=True, slots=True)
class SourceCollectionResult:
    source_type: EcosystemSourceType
    status: Literal["succeeded", "degraded", "failed", "skipped"]
    evidence: tuple[EcosystemEvidence, ...] = ()
    request_count: int = 0
    cache_hit_count: int = 0
    duration_ms: float = 0.0
    notice: str | None = None

    def to_dict(self) -> dict[str, Any]:
        return {
            "source_type": self.source_type,
            "status": self.status,
            "evidence_count": len(self.evidence),
            "request_count": self.request_count,
            "cache_hit_count": self.cache_hit_count,
            "duration_ms": round(self.duration_ms, 3),
            "notice": self.notice,
        }


def canonicalize_evidence_url(value: str) -> str:
    parsed = urlsplit(value.strip())
    if parsed.scheme not in {"http", "https"} or not parsed.hostname:
        raise ValueError("ecosystem evidence URL must be absolute HTTP(S)")
    query = urlencode(
        sorted(
            (key, item)
            for key, item in parse_qsl(parsed.query, keep_blank_values=True)
            if key.lower() not in _TRACKING_QUERY_KEYS
            and not key.lower().startswith(_TRACKING_QUERY_PREFIXES)
        ),
        doseq=True,
    )
    path = parsed.path.rstrip("/") or "/"
    return urlunsplit(
        (
            parsed.scheme.lower(),
            parsed.hostname.lower()
            + (f":{parsed.port}" if parsed.port not in {None, 80, 443} else ""),
            path,
            query,
            "",
        )
    )


def _digest(value: object) -> str:
    encoded = json.dumps(
        value,
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
        default=str,
    ).encode("utf-8")
    return sha256(encoded).hexdigest()


__all__ = [
    "CapabilityChangeType",
    "EvidenceEntity",
    "EvidenceResolutionState",
    "EvidenceSemanticAnalysis",
    "EcosystemEvent",
    "EcosystemEvidence",
    "EcosystemSourceRole",
    "EcosystemSourceType",
    "NoveltyCandidate",
    "RoleCapabilityImpact",
    "RoleRelation",
    "SourceCollectionResult",
    "TopicDiscoveryMethod",
    "TrendLifecycleState",
    "TrendScoreBreakdown",
    "TrendTopicSignal",
    "TrendWindow",
    "canonicalize_evidence_url",
]
