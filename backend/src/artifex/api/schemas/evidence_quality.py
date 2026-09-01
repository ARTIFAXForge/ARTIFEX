from __future__ import annotations

from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from artifex.api.schemas.data_source import ApiMeta, ImportTaskItemQualityScores


class EvidenceQualitySummary(BaseModel):
    model_config = ConfigDict(extra="forbid")

    headline: str
    source_statement: str
    grounding_statement: str


class EvidenceQualityScope(BaseModel):
    model_config = ConfigDict(extra="forbid")

    normalized_name: str
    field: str
    level: str
    peer_job_count: int = Field(ge=0)
    document_count: int = Field(ge=0)
    evaluated_document_count: int = Field(ge=0)
    source_count: int = Field(ge=0)
    evaluated_source_count: int = Field(ge=0)
    independent_source_count: int = Field(ge=0)


class EvidenceCrossSourceDimension(BaseModel):
    target_skill_count: int = Field(ge=0)
    corroborated_skill_count: int = Field(ge=0)
    single_source_skill_count: int = Field(ge=0)
    unsupported_skill_count: int = Field(ge=0)
    requirement_conflict_count: int = Field(ge=0)
    trusted_independent_source_count: int = Field(ge=0)
    low_trust_only: bool
    missing_is_negative_evidence: Literal[False]


class EvidenceNoiseDimension(BaseModel):
    segment_count: int = Field(ge=0)
    removed_duplicate_count: int = Field(ge=0)
    warning_count: int = Field(ge=0)
    penalized_warning_count: int = Field(ge=0)
    noisy_document_count: int = Field(ge=0)
    missing_result_document_count: int = Field(ge=0)
    warning_counts: dict[str, int]
    score: float | None = Field(default=None, ge=0, le=1)


class EvidenceFreshnessDimension(BaseModel):
    fresh_document_count: int = Field(ge=0)
    aging_document_count: int = Field(ge=0)
    stale_document_count: int = Field(ge=0)
    future_document_count: int = Field(ge=0)
    unknown_document_count: int = Field(ge=0)
    latest_published_at: datetime | None
    basis: Literal["published_at_only"]


class EvidenceDuplicationDimension(BaseModel):
    exact_duplicate_document_count: int = Field(ge=0)
    near_duplicate_document_count: int = Field(ge=0)
    same_origin_document_count: int = Field(ge=0)
    collapsed_document_count: int = Field(ge=0)
    statement: str


class EvidenceGroundingDimension(BaseModel):
    assessment: Literal["complete", "partial", "missing", "not_available"]
    total_claim_count: int = Field(ge=0)
    complete_claim_count: int = Field(ge=0)
    partial_claim_count: int = Field(ge=0)
    missing_claim_count: int = Field(ge=0)
    citation_coverage: float | None = Field(default=None, ge=0, le=1)
    semantic_verification: Literal["not_assessed"]
    statement: str


class EvidenceQualityDimensions(BaseModel):
    cross_source: EvidenceCrossSourceDimension
    noise: EvidenceNoiseDimension
    freshness: EvidenceFreshnessDimension
    duplication: EvidenceDuplicationDimension
    grounding: EvidenceGroundingDimension


class EvidenceClaimSupport(BaseModel):
    model_config = ConfigDict(extra="forbid")

    claim_id: str
    claim_type: Literal[
        "title", "field", "level", "definition", "responsibility", "skill", "scenario"
    ]
    text: str
    requirement_type: Literal["required", "preferred"] | None
    citation_status: Literal["complete", "partial", "missing"]
    referenced_segment_ids: list[str]
    valid_segment_ids: list[str]
    referenced_evidence_count: int = Field(ge=0)
    valid_evidence_count: int = Field(ge=0)
    independent_support_count: int = Field(ge=0)
    required_support_count: int = Field(ge=0)
    preferred_support_count: int = Field(ge=0)
    supporting_source_groups: list[str]
    required_source_groups: list[str]
    preferred_source_groups: list[str]
    requirement_conflict: bool


class EvidenceQualityExcerpt(BaseModel):
    model_config = ConfigDict(extra="forbid")

    evidence_id: str
    segment_id: str
    raw_posting_id: str
    text_span: str
    source_text: str | None = None
    source_id: str | None = None
    source_name: str | None = None
    source_type: str | None = None


class EvidenceQualitySource(BaseModel):
    model_config = ConfigDict(extra="forbid")

    job_id: str
    job_version_id: str
    raw_posting_id: str
    source_id: str
    source_name: str
    source_type: str
    trust_level: Literal["low", "medium", "high"]
    source_base_url: str | None
    external_id: str
    company: str | None
    source_url: str | None
    published_at: datetime | None
    collected_at: datetime
    content_hash: str | None
    freshness: Literal["fresh", "aging", "stale", "future", "unknown"]
    dedup_status: str | None
    independent_source_group: str
    duplicate_classification: Literal[
        "unique", "same_origin", "exact_duplicate", "near_duplicate"
    ]


class EvidenceQualityFinding(BaseModel):
    model_config = ConfigDict(extra="forbid")

    code: str
    severity: Literal["info", "warning", "critical"]
    title: str
    detail: str
    claim_ids: list[str]
    raw_posting_ids: list[str]


class EvidenceQualityPolicy(BaseModel):
    model_config = ConfigDict(extra="forbid")

    policy_version: str
    near_duplicate_threshold: float = Field(ge=0, le=1)
    shingle_size: int = Field(ge=0)
    max_documents: int = Field(ge=0)
    max_comparison_characters: int = Field(ge=0)
    comparison_text_truncated_document_count: int = Field(ge=0)
    comparison_truncated: bool
    freshness_fresh_days: int = Field(ge=0)
    freshness_stale_days: int = Field(ge=0)
    reliable_min_independent_sources: int = Field(ge=0)
    reliable_trust_levels: list[Literal["low", "medium", "high"]]
    non_penalized_cleaning_warnings: list[str]
    score_interpretation: str
    noise_interpretation: str
    trust_level_interpretation: str
    missing_cleaning_result_interpretation: str
    duplication_interpretation: str
    threshold_interpretation: str


class EvidenceQualityJobContext(BaseModel):
    model_config = ConfigDict(extra="forbid")

    field: str
    field_name: str | None
    level: str
    status: str
    published_at: datetime | None
    updated_at: datetime | None


class EvidenceQualityReport(BaseModel):
    model_config = ConfigDict(extra="forbid")

    report_mode: Literal["server_audit"] = "server_audit"
    jd_quality: ImportTaskItemQualityScores | None
    job_context: EvidenceQualityJobContext
    job_id: str
    job_version_id: str
    job_name: str
    generated_at: datetime
    status: Literal["reliable", "review_required", "insufficient_evidence"]
    overall_score: float | None = Field(default=None, ge=0, le=1)
    summary: EvidenceQualitySummary
    scope: EvidenceQualityScope
    dimensions: EvidenceQualityDimensions
    claim_support: list[EvidenceClaimSupport]
    evidence_excerpts: list[EvidenceQualityExcerpt]
    sources: list[EvidenceQualitySource]
    findings: list[EvidenceQualityFinding]
    policy: EvidenceQualityPolicy


class EvidenceQualityResponse(BaseModel):
    success: Literal[True]
    data: EvidenceQualityReport
    error: None
    meta: ApiMeta


__all__ = ["EvidenceQualityReport", "EvidenceQualityResponse"]
