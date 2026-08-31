"""API contracts for auditable global ecosystem trend snapshots."""

from __future__ import annotations

from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, Field

from artifex.api.schemas.data_source import ApiMeta


class EcosystemJobEvidenceExcerpt(BaseModel):
    evidence_id: str
    source_type: str
    source_role: str
    title: str
    raw_text: str
    url: str
    published_at: datetime | None


class EcosystemJobRelevanceData(BaseModel):
    role_family: str
    capability_id: str
    capability_name: str
    role_relation: Literal[
        "DIRECT", "ADJACENT", "INFRASTRUCTURE", "TOOL", "DOMAIN_DEPENDENCY"
    ]
    usage_scenario: str
    responsibility: str
    relevance_score: float = Field(ge=0, le=1)
    matched_skills: list[str]
    matched_responsibilities: list[str]
    matched_scenarios: list[str]
    matches_definition: bool
    evidence: list[EcosystemJobEvidenceExcerpt]


class EcosystemJobMatchData(BaseModel):
    status: Literal["matched", "no_relevant_topics", "unsupported_role"]
    role_family: str | None
    matched_topic_count: int = Field(ge=0)


class EcosystemTrendScoreBreakdownData(BaseModel):
    volume_score: float = Field(ge=0, le=1)
    velocity_score: float = Field(ge=0, le=1)
    acceleration_score: float = Field(ge=0, le=1)
    source_diversity_score: float = Field(ge=0, le=1)
    engagement_score: float = Field(ge=0, le=1)
    novelty_score: float = Field(ge=0, le=1)
    persistence_score: float = Field(ge=0, le=1)
    source_quality_score: float = Field(ge=0, le=1)
    total_score: float = Field(ge=0, le=1)


class EcosystemEvidenceEntityData(BaseModel):
    name: str
    entity_type: str
    confidence: float = Field(ge=0, le=1)


class EcosystemEvidenceSemanticData(BaseModel):
    evidence_id: str
    entities: list[EcosystemEvidenceEntityData]
    concepts: list[str]
    ecosystems: list[str]
    categories: list[str]
    use_cases: list[str]
    embedding_model: str
    resolution_state: Literal["existing_topic", "ambiguous", "novel_candidate", "noise"]
    novelty_hint: float = Field(ge=0, le=1)
    quality_score: float = Field(ge=0, le=1)
    source_quality_score: float = Field(ge=0, le=1)
    matched_topic_ids: list[str]
    strong_singleton: bool
    reason_codes: list[str]


class EcosystemTopicData(BaseModel):
    topic_id: str
    topic_name: str
    capability_id: str
    capability_name: str
    lifecycle_state: Literal[
        "discovered",
        "emerging",
        "rising",
        "established",
        "stable",
        "declining",
        "dormant",
        "obsolete",
    ]
    weekly_score: float = Field(ge=0, le=1)
    monthly_score: float = Field(ge=0, le=1)
    quarterly_score: float = Field(ge=0, le=1)
    momentum: float = Field(ge=-1, le=1)
    confidence: float = Field(ge=0, le=1)
    independent_event_count: int = Field(ge=0)
    source_count: int = Field(ge=0)
    source_role_count: int = Field(ge=0)
    practice_source_count: int = Field(ge=0)
    entity_count: int = Field(ge=0)
    evidence_ids: list[str]
    event_ids: list[str]
    source_types: list[str]
    source_roles: list[str]
    entities: list[str]
    first_seen_at: datetime
    last_seen_at: datetime
    reason_codes: list[str]
    robust_cross_source: bool
    canonical_name: str = ""
    description: str = ""
    topic_type: str = "technology"
    parent_topic_id: str | None = None
    aliases: list[str] = Field(default_factory=list)
    ecosystems: list[str] = Field(default_factory=list)
    categories: list[str] = Field(default_factory=list)
    concepts: list[str] = Field(default_factory=list)
    use_cases: list[str] = Field(default_factory=list)
    discovery_method: str = "seed"
    created_by: str = "seed"
    score_breakdown: EcosystemTrendScoreBreakdownData | None = None
    job_relevance: EcosystemJobRelevanceData | None = None


class EcosystemTrendLatestData(BaseModel):
    scan_run_id: str
    status: Literal["succeeded", "partial"]
    previous_scan_run_id: str | None
    taxonomy_version: str
    source_policy_version: str
    requested_sources: list[str]
    source_results: list[dict[str, Any]]
    evidence_count: int = Field(ge=0)
    matched_evidence_count: int = Field(ge=0)
    novel_evidence_count: int = Field(default=0, ge=0)
    ambiguous_evidence_count: int = Field(default=0, ge=0)
    noise_evidence_count: int = Field(default=0, ge=0)
    discovered_topic_count: int = Field(default=0, ge=0)
    topic_count: int = Field(ge=0)
    fetch_request_count: int = Field(ge=0)
    web_request_count: int = Field(ge=0)
    cache_hit_count: int = Field(ge=0)
    llm_request_count: int = Field(ge=0)
    llm_tokens: int = Field(ge=0)
    topic_modeling_error: str | None = None
    duration_ms: int = Field(ge=0)
    stage_timings_ms: dict[str, int]
    started_at: datetime
    finished_at: datetime
    topics: list[EcosystemTopicData]
    job_match: EcosystemJobMatchData | None = None


class EcosystemTrendEvidenceData(BaseModel):
    evidence_id: str
    source_type: str
    source_role: str
    source_item_id: str
    url: str
    canonical_url: str
    title: str
    raw_text: str
    published_at: datetime | None
    collected_at: datetime
    time_window: str
    rank: int | None
    metrics: dict[str, int | float | str | bool | None]
    canonical_entity: str | None
    entity_type: str | None
    tags: list[str]
    language: str | None
    source_weight: float = Field(gt=0, le=1)
    content_digest: str
    semantic_analysis: EcosystemEvidenceSemanticData | None = None


class EcosystemTrendLatestResponse(BaseModel):
    success: Literal[True]
    data: EcosystemTrendLatestData
    error: None
    meta: ApiMeta


class EcosystemTrendEvidenceResponse(BaseModel):
    success: Literal[True]
    data: EcosystemTrendEvidenceData
    error: None
    meta: ApiMeta


__all__ = [
    "EcosystemEvidenceEntityData",
    "EcosystemEvidenceSemanticData",
    "EcosystemJobEvidenceExcerpt",
    "EcosystemJobMatchData",
    "EcosystemJobRelevanceData",
    "EcosystemTopicData",
    "EcosystemTrendEvidenceData",
    "EcosystemTrendEvidenceResponse",
    "EcosystemTrendLatestData",
    "EcosystemTrendLatestResponse",
    "EcosystemTrendScoreBreakdownData",
]
