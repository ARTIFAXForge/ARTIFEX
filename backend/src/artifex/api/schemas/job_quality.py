from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from artifex.models.data_source import SourceType

from artifex.api.schemas.data_source import ApiMeta


JobQualityDimensionKey = Literal[
    "data_record",
    "content_quality",
    "extraction_evidence",
    "temporal",
    "content_independence",
]
JobQualityFindingSeverity = Literal["info", "minor", "major", "critical"]
JobQualityFindingSource = Literal["rule", "llm", "status_classifier", "human"]
JobQualityScoreStatus = Literal["scored", "partial", "not_assessed", "expired"]
JobQualityContentRelationType = Literal[
    "UNIQUE_WITHIN_CORPUS",
    "EXACT_CONTENT_DUPLICATE",
    "SAME_POSTING_REPOST",
    "REVISION_OF",
    "TEMPLATE_SIMILAR_TO",
    "CONTENT_DERIVED_FROM_CANDIDATE",
    "UNRELATED",
    "INCONCLUSIVE",
]


class JobQualityReasonEvidence(BaseModel):
    model_config = ConfigDict(extra="forbid")

    text: str = Field(min_length=1)


class JobQualityReasonFinding(BaseModel):
    model_config = ConfigDict(extra="forbid")

    finding_id: str = Field(min_length=1)
    severity: JobQualityFindingSeverity
    detail: str = Field(min_length=1)
    remediation: str | None
    source: JobQualityFindingSource
    evidence_count: int = Field(ge=0)
    evidence_available: bool
    evidence: list[JobQualityReasonEvidence] = Field(default_factory=list)


class JobQualityReasonSubscore(BaseModel):
    model_config = ConfigDict(extra="forbid")

    key: str = Field(min_length=1)
    label: str = Field(min_length=1)
    score: float | None = Field(ge=0, le=100)
    weight: float = Field(ge=0, le=100)


class JobQualityContentRelationPosting(BaseModel):
    model_config = ConfigDict(extra="forbid")

    title: str = Field(min_length=1)
    company: str | None
    source_name: str = Field(min_length=1)
    source_type: SourceType
    source_url: str | None
    published_at: datetime | None
    collected_at: datetime


class JobQualityContentRelation(BaseModel):
    model_config = ConfigDict(extra="forbid")

    relation_type: JobQualityContentRelationType
    status: Literal["candidate", "auto_supported"]
    direction: Literal["current_is_source", "current_is_derived", "undirected"]
    explanation: str = Field(min_length=1)
    current: JobQualityContentRelationPosting
    counterpart: JobQualityContentRelationPosting
    exact_content_match: bool
    copied_span_ratio: float = Field(ge=0, le=1)
    ngram_jaccard: float = Field(ge=0, le=1)
    semantic_similarity: float | None = Field(ge=0, le=1)
    template_overlap_ratio: float = Field(ge=0, le=1)
    chronology_confidence: float = Field(ge=0, le=1)
    directional_derivation_risk_score: float | None = Field(ge=0, le=100)
    current_evidence: list[JobQualityReasonEvidence] = Field(default_factory=list)
    counterpart_evidence: list[JobQualityReasonEvidence] = Field(
        default_factory=list
    )


class JobQualityReasonDimensionSummary(BaseModel):
    model_config = ConfigDict(extra="forbid")

    key: JobQualityDimensionKey
    label: str = Field(min_length=1)
    score: float | None = Field(ge=0, le=100)
    weight: float = Field(ge=0, le=100)
    summary: str = Field(min_length=1)
    finding_count: int = Field(ge=0)
    highest_severity: JobQualityFindingSeverity | None


class JobQualityReasonDimensionDetail(BaseModel):
    model_config = ConfigDict(extra="forbid")

    key: JobQualityDimensionKey
    label: str = Field(min_length=1)
    score: float | None = Field(ge=0, le=100)
    weight: float = Field(ge=0, le=100)
    summary: str = Field(min_length=1)
    subscores: list[JobQualityReasonSubscore]
    findings: list[JobQualityReasonFinding]
    relations: list[JobQualityContentRelation] = Field(default_factory=list)
    relation_total: int = Field(ge=0)
    relation_has_more: bool
    offset: int = Field(ge=0)
    limit: int = Field(ge=1, le=20)
    has_more: bool


class JobQualityReasons(BaseModel):
    model_config = ConfigDict(extra="forbid")

    available: bool
    evaluation_id: str | None
    job_version_id: str
    rubric_version: Literal["jd_comprehensive_rubric_v3.0"] | None
    score_as_of: datetime | None
    score_status: JobQualityScoreStatus
    dimensions: list[JobQualityReasonDimensionSummary]
    selected_dimension: JobQualityDimensionKey | None
    detail: JobQualityReasonDimensionDetail | None


class JobQualityReasonsResponse(BaseModel):
    success: Literal[True]
    data: JobQualityReasons
    error: None
    meta: ApiMeta


__all__ = [
    "JobQualityDimensionKey",
    "JobQualityFindingSeverity",
    "JobQualityFindingSource",
    "JobQualityContentRelation",
    "JobQualityContentRelationPosting",
    "JobQualityContentRelationType",
    "JobQualityReasonEvidence",
    "JobQualityReasonFinding",
    "JobQualityReasonSubscore",
    "JobQualityReasonDimensionSummary",
    "JobQualityReasonDimensionDetail",
    "JobQualityReasons",
    "JobQualityReasonsResponse",
]
