from datetime import datetime
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, StringConstraints

from artifex.api.schemas.data_source import ApiMeta


NonEmptyString = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1)]


class MatchedSkill(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    skill_id: str
    skill_name: str
    candidate_evidence: str
    job_evidence_ids: list[str] = []
    score: float = Field(ge=0, le=1)
    match_type: str


class MissingSkill(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    skill_id: str
    skill_name: str
    importance: float = Field(ge=0, le=1)
    reason: str


class AdvantageSkill(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    skill_id: str
    skill_name: str
    reason: str


class DimensionScores(BaseModel):
    required_skills: float = Field(ge=0, le=1)
    preferred_skills: float = Field(ge=0, le=1)
    project_experience: float = Field(ge=0, le=1)
    domain_experience: float = Field(ge=0, le=1)


class MatchDetail(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    match_id: str
    target_job_id: str
    resume_id: str | None = None
    candidate_name: str | None = None
    overall_score: float = Field(ge=0, le=1)
    match_level: str
    dimension_scores: DimensionScores
    matched_skills: list[MatchedSkill] = []
    missing_skills: list[MissingSkill] = []
    advantage_skills: list[AdvantageSkill] = []
    status: str
    created_at: datetime
    updated_at: datetime


class MatchListItem(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    match_id: str
    target_job_id: str
    target_job_title: str | None = None
    resume_id: str | None = None
    candidate_name: str | None = None
    overall_score: float = Field(ge=0, le=1)
    match_level: str
    status: str
    created_at: datetime


class MatchListData(BaseModel):
    items: list[MatchListItem]
    page: int = Field(ge=1)
    page_size: int = Field(ge=1, le=100)
    total: int = Field(ge=0)
    has_next: bool


class MatchListResponse(BaseModel):
    success: Literal[True]
    data: MatchListData
    error: None
    meta: ApiMeta


class MatchResponse(BaseModel):
    success: Literal[True]
    data: MatchDetail
    error: None
    meta: ApiMeta


class CandidateSkillInput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    skill_id: NonEmptyString | None = None
    skill_name: str | None = None
    proficiency_level: str | None = None
    years_experience: float | None = None
    source: str | None = None
    evidence: str | None = None


class MatchOptions(BaseModel):
    model_config = ConfigDict(extra="forbid")

    include_recommendations: bool = False
    include_learning_path: bool = False


class CreateMatchRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    target_job_id: NonEmptyString
    resume_id: NonEmptyString | None = None
    candidate_name: str | None = None
    candidate_skills: list[CandidateSkillInput] = []
    options: MatchOptions | None = None


class RecommendationItem(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    item_id: str
    skill_id: str | None = None
    title: str
    priority: str
    reason: str
    evidence_ids: list[str] = []
    suggested_actions: list[str] = []


class Recommendation(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    recommendation_id: str
    match_id: str
    target_job_id: str
    overall_score: float = Field(ge=0, le=1)
    summary: str
    items: list[RecommendationItem] = []
    created_at: datetime


class RecommendationResponse(BaseModel):
    success: Literal[True]
    data: Recommendation
    error: None
    meta: ApiMeta


class LearningResource(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    title: str
    url: str | None = None
    type: str | None = None


class LearningPathStep(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    order: int = Field(ge=1)
    title: str
    target_skills: list[str] = []
    estimated_weeks: int = Field(ge=1)
    weekly_hours: int = Field(ge=1, le=60)
    deliverable: str
    resources: list[str] = []


class LearningPath(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    learning_path_id: str
    match_id: str
    target_job_id: str
    requested_time_budget_weeks: int | None
    weekly_hours: int = Field(ge=1, le=60)
    total_weeks: int = Field(ge=1)
    total_hours: int = Field(ge=0)
    expected_duration: str
    steps: list[LearningPathStep] = []
    created_at: datetime


class LearningPathResponse(BaseModel):
    success: Literal[True]
    data: LearningPath
    error: None
    meta: ApiMeta


class CreateRecommendationRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    match_id: NonEmptyString
    target_job_id: NonEmptyString | None = None
    max_items: int = Field(default=5, ge=1, le=20)


class CreateLearningPathRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    match_id: NonEmptyString
    target_job_id: NonEmptyString | None = None
    time_budget_weeks: int | None = Field(default=None, ge=1, le=52)
    weekly_hours: int | None = Field(default=None, ge=1, le=60)


__all__ = [
    "AdvantageSkill",
    "CandidateSkillInput",
    "CreateMatchRequest",
    "CreateLearningPathRequest",
    "CreateRecommendationRequest",
    "DimensionScores",
    "LearningPath",
    "LearningPathResponse",
    "LearningPathStep",
    "LearningResource",
    "MatchedSkill",
    "MatchDetail",
    "MatchListData",
    "MatchListItem",
    "MatchListResponse",
    "MatchOptions",
    "MatchResponse",
    "MissingSkill",
    "Recommendation",
    "RecommendationItem",
    "RecommendationResponse",
]
