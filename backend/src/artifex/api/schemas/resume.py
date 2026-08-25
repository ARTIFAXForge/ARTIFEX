from __future__ import annotations

from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, Field

from artifex.api.schemas.data_source import ApiMeta
from artifex.extraction.candidate_evidence import CandidateEvidenceProfile
from artifex.models.resume import (
    ResumeParseStatus,
    ResumeSkillResolutionMethod,
    ResumeSkillResolutionStatus,
)


class ResumeAccepted(BaseModel):
    resume_id: str
    file_name: str
    parse_status: Literal["pending"]


class ResumeParseAcceptedResponse(BaseModel):
    success: Literal[True]
    data: ResumeAccepted
    error: None
    meta: ApiMeta


class ResumeSummary(BaseModel):
    resume_id: str
    file_name: str
    parse_status: ResumeParseStatus
    created_at: datetime
    updated_at: datetime


class ResumePage(BaseModel):
    items: list[ResumeSummary]
    page: int = Field(ge=1)
    page_size: int = Field(ge=1, le=100)
    total: int = Field(ge=0)
    has_next: bool


class ResumeListResponse(BaseModel):
    success: Literal[True]
    data: ResumePage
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
    experience_months: int | None = Field(ge=0)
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
    evidence_profile: CandidateEvidenceProfile | None = None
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
    "ResumeListResponse",
    "ResumePage",
    "ResumeSummary",
    "ResumeDetail",
    "ResumeParseResponse",
    "ResumeFailure",
]
