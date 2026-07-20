from datetime import datetime
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, StringConstraints

from artifex.api.schemas.data_source import ApiMeta
from artifex.models.enums import JobField, JobLevel, ReviewStatus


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
    core_responsibilities: list[str] | None = None
    application_scenarios: list[str] | None = None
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
    skill_id: str
    weight: float = Field(ge=0, le=1)
    confidence: float = Field(ge=0, le=1)
    evidence_ids: list[str]


class CreateJobRequest(BaseModel):
    job_name: NonEmptyString
    field: JobField
    level: JobLevel | None = None
    definition: NonEmptyString
    required_skills: list[JobSkillInput] = []
    preferred_skills: list[JobSkillInput] = []
    core_responsibilities: list[str] = []
    application_scenarios: list[str] = []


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
    definition: NonEmptyString | None = None
    change_reason: NonEmptyString
    required_skills: list[JobSkillInput] | None = None
    preferred_skills: list[JobSkillInput] | None = None
    core_responsibilities: list[str] | None = None
    application_scenarios: list[str] | None = None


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


__all__ = [
    "CreateJobRequest",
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
    "UpdateJobRequest",
]
