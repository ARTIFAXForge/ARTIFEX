from datetime import datetime
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, StringConstraints, field_validator

from artifex.api.schemas.common import NonEmptyString, StrictRequestModel
from artifex.api.schemas.data_source import ApiMeta, ImportTaskItemQualityScores
from artifex.api.schemas.extraction import ExtractionPayload
from artifex.api.schemas.field import FieldCode
from artifex.evaluation.generated_job_quality import GeneratedJobQualitySummary
from artifex.models.enums import JobLevel, ReviewStatus, SkillCategory


NoteString = Annotated[
    str,
    StringConstraints(strip_whitespace=True, min_length=1, max_length=2000),
]


class JobSummary(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    job_id: str
    job_number: str
    note: str | None
    job_name: str
    normalized_name: str
    field: FieldCode
    level: JobLevel
    status: ReviewStatus
    confidence: float = Field(ge=0, le=1)
    published_at: datetime | None = None
    updated_at: datetime | None = None


class JobPage(BaseModel):
    items: list[JobSummary]
    page: int = Field(ge=1)
    page_size: int = Field(ge=1, le=100)
    total: int = Field(ge=0)
    has_next: bool


class JobListResponse(BaseModel):
    success: Literal[True]
    data: JobPage
    error: None
    meta: ApiMeta


class JobSkill(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    skill_id: str
    skill_name: str
    category: SkillCategory
    category_name: str = Field(min_length=1)
    weight: float = Field(ge=0, le=1)
    confidence: float = Field(ge=0, le=1)
    evidence_ids: list[str]


class GeneratedJobQualityScores(GeneratedJobQualitySummary):
    """Quality of a generated occupation concept, not of a recruiting JD."""

    model_config = ConfigDict(from_attributes=True, extra="forbid")


class JobDetail(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    job_id: str
    job_number: str
    note: str | None
    job_version_id: str
    job_name: str
    normalized_name: str
    field: FieldCode
    field_name: str = Field(min_length=1)
    level: JobLevel
    status: ReviewStatus
    version: int = Field(ge=1)
    definition: str
    confidence: float = Field(ge=0, le=1)
    review_status: ReviewStatus
    change_reason: str | None
    core_responsibilities: list[str]
    application_scenarios: list[str]
    required_skills: list[JobSkill]
    preferred_skills: list[JobSkill]
    created_at: datetime
    updated_at: datetime
    published_at: datetime | None = None
    quality_scores: ImportTaskItemQualityScores | None
    generated_quality: GeneratedJobQualityScores | None


class JobDetailResponse(BaseModel):
    success: Literal[True]
    data: JobDetail
    error: None
    meta: ApiMeta


class JobSkillInput(StrictRequestModel):
    skill_id: NonEmptyString
    weight: float = Field(ge=0, le=1)
    confidence: float = Field(ge=0, le=1)
    evidence_ids: list[NonEmptyString] = Field(default_factory=list)
    evidence_texts: list[NonEmptyString] = Field(default_factory=list)

    @field_validator("evidence_ids")
    @classmethod
    def _validate_evidence_ids(cls, v: list[str]) -> list[str]:
        if len(v) != len(set(v)):
            raise ValueError("evidence_ids 不能包含重复值")
        return v


class CreateJobRequest(StrictRequestModel):
    job_name: NonEmptyString
    field: FieldCode
    level: JobLevel | None = None
    definition: NonEmptyString
    note: NoteString | None = None
    required_skills: list[JobSkillInput] = []
    preferred_skills: list[JobSkillInput] = []
    core_responsibilities: list[NonEmptyString] = []
    application_scenarios: list[NonEmptyString] = []
    extraction: ExtractionPayload | None = None

    @field_validator("required_skills", "preferred_skills")
    @classmethod
    def _validate_unique_skills(cls, v: list[JobSkillInput]) -> list[JobSkillInput]:
        seen: set[str] = set()
        for s in v:
            if s.skill_id in seen:
                raise ValueError(f"重复的 skill_id: {s.skill_id}")
            seen.add(s.skill_id)
        return v

    @field_validator("core_responsibilities", "application_scenarios")
    @classmethod
    def _dedupe_str_list(cls, v: list[str]) -> list[str]:
        seen: set[str] = set()
        result: list[str] = []
        for item in v:
            if item not in seen:
                seen.add(item)
                result.append(item)
        return result


class JobMutationResult(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    job_id: str
    job_number: str
    note: str | None
    status: ReviewStatus
    version: int = Field(ge=1)
    change_log_id: str


class JobMutationResponse(BaseModel):
    success: Literal[True]
    data: JobMutationResult
    error: None
    meta: ApiMeta


class UpdateJobRequest(StrictRequestModel):
    note: NoteString | None


class JobNoteMutationResult(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    job_id: str
    job_number: str
    note: str | None


class JobNoteMutationResponse(BaseModel):
    success: Literal[True]
    data: JobNoteMutationResult
    error: None
    meta: ApiMeta


__all__ = [
    "CreateJobRequest",
    "JobDetail",
    "JobDetailResponse",
    "JobListResponse",
    "JobMutationResponse",
    "JobMutationResult",
    "JobNoteMutationResponse",
    "JobNoteMutationResult",
    "JobPage",
    "JobSkill",
    "GeneratedJobQualityScores",
    "JobSkillInput",
    "JobSummary",
    "UpdateJobRequest",
]
