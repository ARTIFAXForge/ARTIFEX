from datetime import datetime
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, StringConstraints, field_validator

from artifex.api.schemas.data_source import ApiMeta
from artifex.models.enums import JobField, JobLevel, ReviewStatus, SkillCategory


NonEmptyString = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1)]


class JobSummary(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    job_id: str
    job_name: str
    normalized_name: str
    field: JobField
    level: JobLevel
    status: ReviewStatus
    confidence: float = Field(ge=0, le=1)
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
    weight: float = Field(ge=0, le=1)
    confidence: float = Field(ge=0, le=1)
    evidence_ids: list[str]


class JobDetail(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    job_id: str
    job_name: str
    normalized_name: str
    field: JobField
    level: JobLevel
    status: ReviewStatus
    version: int = Field(ge=1)
    definition: str
    confidence: float = Field(ge=0, le=1)
    review_status: ReviewStatus
    change_reason: str | None = None
    core_responsibilities: list[str] = []
    application_scenarios: list[str] = []
    required_skills: list[JobSkill] = []
    preferred_skills: list[JobSkill] = []
    created_at: datetime
    updated_at: datetime


class JobDetailResponse(BaseModel):
    success: Literal[True]
    data: JobDetail
    error: None
    meta: ApiMeta


class JobSkillInput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    skill_id: NonEmptyString
    weight: float = Field(ge=0, le=1)
    confidence: float = Field(ge=0, le=1)
    evidence_ids: list[NonEmptyString] = []

    @field_validator("evidence_ids")
    @classmethod
    def _validate_evidence_ids(cls, v: list[str]) -> list[str]:
        seen: set[str] = set()
        result: list[str] = []
        for eid in v:
            if eid not in seen:
                seen.add(eid)
                result.append(eid)
        return result


class CreateJobRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    job_name: NonEmptyString
    field: JobField
    level: JobLevel | None = None
    definition: NonEmptyString
    required_skills: list[JobSkillInput] = []
    preferred_skills: list[JobSkillInput] = []
    core_responsibilities: list[NonEmptyString] = []
    application_scenarios: list[NonEmptyString] = []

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
    status: ReviewStatus
    version: int = Field(ge=1)
    change_log_id: str


class JobMutationResponse(BaseModel):
    success: Literal[True]
    data: JobMutationResult
    error: None
    meta: ApiMeta


class UpdateJobRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    definition: NonEmptyString | None = None
    change_reason: NonEmptyString
    required_skills: list[JobSkillInput] | None = None
    preferred_skills: list[JobSkillInput] | None = None
    core_responsibilities: list[NonEmptyString] | None = None
    application_scenarios: list[NonEmptyString] | None = None

    @field_validator("required_skills", "preferred_skills")
    @classmethod
    def _validate_unique_skills(
        cls, v: list[JobSkillInput] | None
    ) -> list[JobSkillInput] | None:
        if v is None:
            return None
        seen: set[str] = set()
        for s in v:
            if s.skill_id in seen:
                raise ValueError(f"重复的 skill_id: {s.skill_id}")
            seen.add(s.skill_id)
        return v

    @field_validator("core_responsibilities", "application_scenarios")
    @classmethod
    def _dedupe_str_list(
        cls, v: list[str] | None
    ) -> list[str] | None:
        if v is None:
            return None
        seen: set[str] = set()
        result: list[str] = []
        for item in v:
            if item not in seen:
                seen.add(item)
                result.append(item)
        return result


class PublishJobRequest(BaseModel):
    version: int = Field(ge=1)
    reviewer: Annotated[
        str,
        StringConstraints(strip_whitespace=True, min_length=1, max_length=200),
    ]
    review_note: NonEmptyString | None = None


class PublishedJob(BaseModel):
    job_id: str
    status: Literal[ReviewStatus.PUBLISHED]
    published_version: int = Field(ge=1)


class PublishJobResponse(BaseModel):
    success: Literal[True]
    data: PublishedJob
    error: None
    meta: ApiMeta


class SkillSummary(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    skill_id: str
    skill_name: str
    normalized_name: str
    category: SkillCategory
    status: ReviewStatus


class SkillDetail(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    skill_id: str
    skill_name: str
    normalized_name: str
    category: SkillCategory
    description: str | None = None
    aliases: list[str] = []
    status: ReviewStatus
    merged_into_skill_id: str | None = None


class CreateSkillRequest(BaseModel):
    skill_name: Annotated[
        str, StringConstraints(strip_whitespace=True, min_length=1, max_length=200)
    ]
    category: SkillCategory
    description: NonEmptyString | None = None
    aliases: list[str] = []


class SkillPage(BaseModel):
    items: list[SkillSummary]
    page: int = Field(ge=1)
    page_size: int = Field(ge=1, le=100)
    total: int = Field(ge=0)
    has_next: bool


class SkillListResponse(BaseModel):
    success: Literal[True]
    data: SkillPage
    error: None
    meta: ApiMeta


__all__ = [
    "CreateJobRequest",
    "CreateSkillRequest",
    "JobDetail",
    "JobDetailResponse",
    "JobListResponse",
    "JobMutationResponse",
    "JobMutationResult",
    "JobPage",
    "JobSkill",
    "JobSkillInput",
    "JobSummary",
    "PublishJobRequest",
    "PublishJobResponse",
    "PublishedJob",
    "SkillDetail",
    "SkillListResponse",
    "SkillPage",
    "SkillSummary",
    "UpdateJobRequest",
]
