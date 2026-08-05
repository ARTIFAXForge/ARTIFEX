from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, Field

from artifex.api.schemas.data_source import ApiMeta
from artifex.models.resume import (
    ResumeParseStatus,
    ResumeSkillResolutionMethod,
    ResumeSkillResolutionStatus,
    ResumeSkillReviewMode,
)


class ResumeAccepted(BaseModel):
    resume_id: str
    file_name: str
    parse_status: Literal["pending"]
    skill_review_mode: ResumeSkillReviewMode


class ResumeParseAcceptedResponse(BaseModel):
    success: Literal[True]
    data: ResumeAccepted
    error: None
    meta: ApiMeta


class MappedJobSkill(BaseModel):
    skill_id: str
    mapping_type: Literal["exact", "equivalent", "narrower", "broader", "related"]
    confidence: float = Field(ge=0, le=1)


class CandidateResumeSkill(BaseModel):
    resume_skill_id: str | None
    skill_name: str
    category: str | None
    level: str | None
    experience_months: int | None = Field(default=None, ge=0)
    confidence: float = Field(ge=0, le=1)
    evidence_segment_ids: list[str]
    evidence_text: str
    resolution_status: ResumeSkillResolutionStatus
    resolution_method: ResumeSkillResolutionMethod | None
    mapped_job_skills: list[MappedJobSkill]


class CandidateProfile(BaseModel):
    schema_version: str
    education: list[dict[str, Any]]
    work_experience_years: float = Field(ge=0)
    work_experiences: list[dict[str, Any]]
    project_experiences: list[dict[str, Any]]
    skills: list[CandidateResumeSkill]
    overall_confidence: float = Field(ge=0, le=1)
    warnings: list[str]


class ResumeFailure(BaseModel):
    code: str
    message: str


class ResumeDetail(BaseModel):
    resume_id: str
    file_name: str
    parse_status: ResumeParseStatus
    skill_review_mode: ResumeSkillReviewMode
    candidate_profile: CandidateProfile | None
    warnings: list[str]
    failure: ResumeFailure | None


class ResumeParseResponse(BaseModel):
    success: Literal[True]
    data: ResumeDetail
    error: None
    meta: ApiMeta


__all__ = [
    "CandidateProfile",
    "CandidateResumeSkill",
    "MappedJobSkill",
    "ResumeAccepted",
    "ResumeParseAcceptedResponse",
    "ResumeDetail",
    "ResumeParseResponse",
    "ResumeFailure",
]
