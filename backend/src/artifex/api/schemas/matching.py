from typing import Annotated, Any, Literal

from pydantic import BaseModel, ConfigDict, Field, StringConstraints

from artifex.api.schemas.data_source import ApiMeta


NonEmptyString = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1)]


class CandidateSkillInput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    skill_name: NonEmptyString
    skill_id: str | None = None
    level: str | None = None
    evidence_text: str | None = None


class MatchOptionsInput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    include_recommendations: bool = True
    include_learning_path: bool = True


class CreateMatchRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    target_job_id: NonEmptyString
    resume_id: str | None = None
    candidate_skills: list[CandidateSkillInput] = Field(default_factory=list)
    options: MatchOptionsInput = Field(default_factory=MatchOptionsInput)


class MatchedSkillData(BaseModel):
    skill_id: str
    skill_name: str
    candidate_evidence: str | None = None
    score: float = Field(ge=0, le=1)
    job_evidence_ids: list[str] = Field(default_factory=list)


class MissingSkillData(BaseModel):
    skill_id: str
    skill_name: str
    importance: float = Field(ge=0, le=1)
    reason: str


class AdvantageSkillData(BaseModel):
    skill_id: str
    skill_name: str
    reason: str


class MatchResultData(BaseModel):
    match_id: str
    target_job_id: str
    resume_id: str | None = None
    overall_score: float = Field(ge=0, le=1)
    dimension_scores: dict[str, float]
    matched_skills: list[MatchedSkillData] = Field(default_factory=list)
    missing_skills: list[MissingSkillData] = Field(default_factory=list)
    advantage_skills: list[AdvantageSkillData] = Field(default_factory=list)
    status: str


class MatchResponse(BaseModel):
    success: Literal[True]
    data: MatchResultData
    error: None
    meta: ApiMeta


class RecommendationItemData(BaseModel):
    item_id: str
    skill_id: str | None = None
    title: str
    priority: Literal["high", "medium", "low"]
    reason: str
    evidence_ids: list[str] = Field(default_factory=list)
    suggested_actions: list[str] = Field(default_factory=list)


class RecommendationData(BaseModel):
    recommendation_id: str
    items: list[RecommendationItemData] = Field(default_factory=list)


class RecommendationResponse(BaseModel):
    success: Literal[True]
    data: RecommendationData
    error: None
    meta: ApiMeta


class CreateRecommendationRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    match_id: NonEmptyString
    target_job_id: NonEmptyString
    max_items: int = Field(default=5, ge=1, le=20)


class LearningPathStepResource(BaseModel):
    model_config = ConfigDict(extra="allow")

    type: str | None = None
    name: str | None = None
    url: str | None = None


class LearningPathStepData(BaseModel):
    order: int = Field(ge=1)
    title: str
    target_skills: list[str] = Field(default_factory=list)
    estimated_weeks: int = Field(ge=1)
    deliverable: str
    resources: list[LearningPathStepResource] = Field(default_factory=list)


class LearningPathData(BaseModel):
    learning_path_id: str
    steps: list[LearningPathStepData] = Field(default_factory=list)
    generated_from: dict[str, Any] = Field(default_factory=dict)
    time_budget_weeks: int | None = None
    weekly_hours: int | None = None
    total_estimated_weeks: int | None = None


class LearningPathResponse(BaseModel):
    success: Literal[True]
    data: LearningPathData
    error: None
    meta: ApiMeta


class CreateLearningPathRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    match_id: NonEmptyString
    target_job_id: NonEmptyString
    time_budget_weeks: int | None = Field(default=None, ge=1, le=52)
    weekly_hours: int | None = Field(default=None, ge=1, le=80)


__all__ = [
    "AdvantageSkillData",
    "CandidateSkillInput",
    "CreateLearningPathRequest",
    "CreateMatchRequest",
    "CreateRecommendationRequest",
    "LearningPathData",
    "LearningPathResponse",
    "LearningPathStepData",
    "LearningPathStepResource",
    "MatchedSkillData",
    "MatchOptionsInput",
    "MatchResponse",
    "MatchResultData",
    "MissingSkillData",
    "RecommendationData",
    "RecommendationItemData",
    "RecommendationResponse",
]
