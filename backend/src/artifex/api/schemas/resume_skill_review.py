from datetime import datetime
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, StringConstraints, field_validator

from artifex.api.schemas.data_source import ApiMeta
from artifex.models.enums import SkillCategory
from artifex.models.resume import ResumeSkillReviewStatus


NonEmptyString = Annotated[
    str,
    StringConstraints(strip_whitespace=True, min_length=1),
]
SkillName = Annotated[
    str,
    StringConstraints(strip_whitespace=True, min_length=1, max_length=200),
]
ActorId = Annotated[
    str,
    StringConstraints(strip_whitespace=True, min_length=1, max_length=200),
]


class ResumeSkillCandidateEvidence(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    resume_id: str
    parse_run_id: str
    skill_name: str
    confidence: float = Field(ge=0, le=1)
    evidence_text: str


class ResumeSkillReviewCandidate(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    candidate_id: str
    proposed_name: str
    normalized_name: str
    proposed_category: SkillCategory | None
    confidence: float = Field(ge=0, le=1)
    status: ResumeSkillReviewStatus
    occurrence_count: int = Field(ge=0)
    evidence_examples: list[ResumeSkillCandidateEvidence]
    approved_resume_skill_id: str | None
    reviewed_by: str | None
    review_note: str | None
    reviewed_at: datetime | None
    created_at: datetime
    updated_at: datetime


class ResumeSkillReviewCandidatePage(BaseModel):
    items: list[ResumeSkillReviewCandidate]
    page: int = Field(ge=1)
    page_size: int = Field(ge=1, le=100)
    total: int = Field(ge=0)
    has_next: bool


class ApproveResumeSkillCandidateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    canonical_name: SkillName
    category: SkillCategory
    aliases: list[SkillName] = Field(default_factory=list)
    description: NonEmptyString | None = None
    actor_id: ActorId
    note: NonEmptyString | None = None

    @field_validator("aliases")
    @classmethod
    def unique_aliases(cls, values: list[str]) -> list[str]:
        normalized = [value.casefold() for value in values]
        if len(normalized) != len(set(normalized)):
            raise ValueError("aliases 不能重复")
        return values


class RejectResumeSkillCandidateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    actor_id: ActorId
    note: NonEmptyString


class ResumeSkillCandidateListResponse(BaseModel):
    success: Literal[True]
    data: ResumeSkillReviewCandidatePage
    error: None
    meta: ApiMeta


class ResumeSkillCandidateResponse(BaseModel):
    success: Literal[True]
    data: ResumeSkillReviewCandidate
    error: None
    meta: ApiMeta


__all__ = [
    "ApproveResumeSkillCandidateRequest",
    "RejectResumeSkillCandidateRequest",
    "ResumeSkillCandidateListResponse",
    "ResumeSkillCandidateResponse",
    "ResumeSkillReviewCandidate",
    "ResumeSkillReviewCandidatePage",
]
