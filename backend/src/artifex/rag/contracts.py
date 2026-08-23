"""Stable contracts shared by WebSearch and Dynamic Knowledge.

These are intentionally transport- and persistence-neutral.  Search results
are never knowledge: they must pass through fetched evidence and validation.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import UTC, datetime
from enum import StrEnum
from typing import Any


def utc_now() -> datetime:
    return datetime.now(UTC)


class SourceType(StrEnum):
    OFFICIAL = "official"
    STANDARD = "standard"
    ACADEMIC = "academic"
    COMPANY = "company"
    RECRUITMENT = "recruitment"
    MEDIA = "media"
    COMMUNITY = "community"
    UNKNOWN = "unknown"


class EntityType(StrEnum):
    OCCUPATION = "OCCUPATION"
    SKILL = "SKILL"
    CAPABILITY = "CAPABILITY"
    TECHNOLOGY = "TECHNOLOGY"
    ORGANIZATION = "ORGANIZATION"
    SOURCE = "SOURCE"


class RelationType(StrEnum):
    REQUIRES = "REQUIRES"
    PREFERS = "PREFERS"
    MENTIONS = "MENTIONS"
    RELATED_TO = "RELATED_TO"
    USES = "USES"
    ENABLES = "ENABLES"
    SUPPORTED_BY = "SUPPORTED_BY"
    OBSERVED_IN = "OBSERVED_IN"
    EMERGING_FROM = "EMERGING_FROM"
    ADDED_SKILL = "ADDED_SKILL"
    REMOVED_SKILL = "REMOVED_SKILL"
    MODIFIED_SKILL = "MODIFIED_SKILL"


class KnowledgeStatus(StrEnum):
    DISCOVERED = "DISCOVERED"
    FETCHED = "FETCHED"
    EXTRACTED = "EXTRACTED"
    VALIDATING = "VALIDATING"
    VALIDATED = "VALIDATED"
    ACCEPTED = "ACCEPTED"
    REVIEW_REQUIRED = "REVIEW_REQUIRED"
    REJECTED = "REJECTED"


class ChangeType(StrEnum):
    NEW = "NEW"
    ADDED = "ADDED"
    REMOVED = "REMOVED"
    MODIFIED = "MODIFIED"
    FIRST_SEEN = "FIRST_SEEN"
    STABLE = "STABLE"
    DECLINING = "DECLINING"
    EMERGING = "EMERGING"
    REMOVAL_REQUIRES_LONGER_OBSERVATION = "REMOVAL_REQUIRES_LONGER_OBSERVATION"


@dataclass(frozen=True, slots=True)
class SearchRequest:
    query: str
    max_results: int = 10
    language: str | None = None
    time_range: str | None = None
    allowed_domains: tuple[str, ...] = ()
    blocked_domains: tuple[str, ...] = ()
    search_type: str = "web"
    metadata: dict[str, Any] = field(default_factory=dict)


@dataclass(frozen=True, slots=True)
class SearchHit:
    id: str
    query: str
    title: str
    url: str
    canonical_url: str
    snippet: str = ""
    published_at: datetime | None = None
    provider: str = "unknown"
    rank: int = 0
    provider_score: float | None = None
    metadata: dict[str, Any] = field(default_factory=dict)


@dataclass(frozen=True, slots=True)
class SearchResponse:
    query: str
    provider: str
    results: tuple[SearchHit, ...]
    request_id: str
    latency_ms: float
    metadata: dict[str, Any] = field(default_factory=dict)


@dataclass(frozen=True, slots=True)
class FetchedDocument:
    document_id: str
    url: str
    canonical_url: str
    title: str
    raw_content: str
    clean_content: str
    published_at: datetime | None
    retrieved_at: datetime
    content_type: str
    language: str | None
    http_status: int | None
    content_hash: str
    metadata: dict[str, Any] = field(default_factory=dict)


@dataclass(frozen=True, slots=True)
class EvidenceSpan:
    evidence_id: str
    document_id: str
    source_url: str
    text: str
    start_offset: int
    end_offset: int
    section: str | None
    published_at: datetime | None
    retrieved_at: datetime
    source_type: SourceType
    trust_score: float
    content_hash: str
    metadata: dict[str, Any] = field(default_factory=dict)


@dataclass(frozen=True, slots=True)
class ClaimCandidate:
    claim_id: str
    subject: str
    predicate: str
    object: str
    evidence_ids: tuple[str, ...]
    extraction_confidence: float
    status: KnowledgeStatus = KnowledgeStatus.EXTRACTED
    metadata: dict[str, Any] = field(default_factory=dict)


@dataclass(frozen=True, slots=True)
class KnowledgeCandidate:
    candidate_id: str
    subject: str
    predicate: str
    object: str
    evidence_ids: tuple[str, ...]
    status: KnowledgeStatus = KnowledgeStatus.EXTRACTED
    first_seen_at: datetime = field(default_factory=utc_now)
    last_seen_at: datetime = field(default_factory=utc_now)
    observation_window: str = "30d"
    evidence_count: int = 0
    evidence_count_window: int = 0
    previous_evidence_count_window: int = 0
    frequency_change: float = 0.0
    trend_score: float = 0.0
    trend_components: dict[str, float] = field(default_factory=dict)
    source_score: float = 0.0
    independence_score: float = 0.0
    evidence_quality_score: float = 0.0
    extraction_score: float = 0.0
    consistency_score: float = 0.0
    recency_score: float = 0.0
    final_confidence: float = 0.0
    change_type: ChangeType = ChangeType.NEW
    metadata: dict[str, Any] = field(default_factory=dict)


@dataclass(frozen=True, slots=True)
class KnowledgeVersion:
    version_id: str
    key: str
    candidate: KnowledgeCandidate
    created_at: datetime = field(default_factory=utc_now)
    valid_from: datetime = field(default_factory=utc_now)
    valid_to: datetime | None = None


@dataclass(frozen=True, slots=True)
class GraphProjection:
    entity_id: str
    entity_type: EntityType
    name: str
    description: str | None
    relation_id: str | None
    source_entity_id: str | None
    target_entity_id: str | None
    relation_type: RelationType | None
    evidence_ids: tuple[str, ...]
    confidence: float
    valid_from: datetime
    valid_to: datetime | None
    metadata: dict[str, Any] = field(default_factory=dict)


@dataclass(slots=True)
class SearchMetrics:
    task_id: str
    query_count: int = 0
    provider: str | None = None
    provider_calls: int = 0
    cache_hits: int = 0
    raw_search_hits: int = 0
    deduplicated_hits: int = 0
    fetch_success: int = 0
    fetch_failed: int = 0
    exact_duplicates: int = 0
    near_duplicates: int = 0
    independent_source_clusters: int = 0
    evidence_count: int = 0
    candidate_count: int = 0
    validated_count: int = 0
    accepted_count: int = 0
    review_required_count: int = 0
    rejected_count: int = 0
    rerank_accepted: int = 0
    fetch_selected: int = 0
    document_gate_accepted: int = 0
    document_gate_rejected: int = 0
    latency: float = 0.0
    errors: list[str] = field(default_factory=list)


__all__ = [name for name in globals() if not name.startswith("_")]
