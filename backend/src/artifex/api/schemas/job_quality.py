from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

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
    "JobQualityReasonEvidence",
    "JobQualityReasonFinding",
    "JobQualityReasonSubscore",
    "JobQualityReasonDimensionSummary",
    "JobQualityReasonDimensionDetail",
    "JobQualityReasons",
    "JobQualityReasonsResponse",
]
