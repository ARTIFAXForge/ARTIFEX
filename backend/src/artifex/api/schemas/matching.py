from datetime import datetime
from typing import Annotated, Literal

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    StringConstraints,
    model_validator,
)

from artifex.api.schemas.common import StrictRequestModel
from artifex.api.schemas.data_source import ApiMeta
from artifex.matching.evidence_engine import EvidenceMatchReport
from artifex.matching.limits import (
    MAX_CANDIDATE_EVIDENCE_CHARS,
    MAX_CANDIDATE_NAME_CHARS,
    MAX_CANDIDATE_PROFICIENCY_CHARS,
    MAX_CANDIDATE_SKILL_NAME_CHARS,
    MAX_CANDIDATE_YEARS_EXPERIENCE,
    MAX_MANUAL_CANDIDATE_SKILLS,
    MAX_MATCH_IDENTIFIER_CHARS,
    MAX_RESUME_IDENTIFIER_CHARS,
)
from artifex.models.matching import (
    CandidateSkillEvidenceSource,
    LearningPathScoreKind,
    LearningPathStepStatus,
    MatchLevel,
    MatchStatus,
    RecommendationPriority,
    SkillMatchType,
)
from artifex.models.matching_evidence import EligibilityVerdict, InterviewRecommendation
from artifex.recommendation.planning_engine import GrowthDimension, LearningPhaseType
from artifex.recommendation.limits import (
    MAX_LEARNING_PATH_WEEKLY_HOURS,
    MAX_LEARNING_PATH_WEEKS,
    MAX_PROGRESS_EVIDENCE_REFERENCE_CHARS,
    MAX_PROGRESS_EVIDENCE_REFERENCES,
    MAX_PROGRESS_NOTE_CHARS,
    MAX_RECOMMENDATION_ITEMS,
)


class _StrictResponseModel(BaseModel):
    model_config = ConfigDict(from_attributes=True, extra="forbid")


class MatchedSkill(_StrictResponseModel):
    skill_id: str
    skill_name: str
    candidate_evidence: str
    job_evidence_ids: list[str]
    score: float = Field(ge=0, le=1)
    match_type: SkillMatchType


class MissingSkill(_StrictResponseModel):
    skill_id: str
    skill_name: str
    importance: float = Field(ge=0, le=1)
    reason: str


class AdvantageSkill(_StrictResponseModel):
    skill_id: str
    skill_name: str
    reason: str


class DimensionScores(_StrictResponseModel):
    required_skills: float = Field(ge=0, le=1)
    preferred_skills: float = Field(ge=0, le=1)
    project_experience: float = Field(ge=0, le=1)
    domain_experience: float = Field(ge=0, le=1)


class MatchDetail(_StrictResponseModel):
    match_id: str
    target_job_id: str
    resume_id: str | None
    candidate_name: str | None
    overall_score: float = Field(ge=0, le=1)
    match_level: MatchLevel
    dimension_scores: DimensionScores
    matched_skills: list[MatchedSkill]
    missing_skills: list[MissingSkill]
    advantage_skills: list[AdvantageSkill]
    status: MatchStatus
    error_message: str | None
    created_at: datetime
    updated_at: datetime
    archived_at: datetime | None = None
    evidence_report: EvidenceMatchReport | None = None
    interview_recommendation: InterviewRecommendation | None = None
    eligibility_status: EligibilityVerdict | None = None


class MatchListItem(_StrictResponseModel):
    match_id: str
    target_job_id: str
    target_job_title: str | None
    resume_id: str | None
    candidate_name: str | None
    overall_score: float = Field(ge=0, le=1)
    match_level: MatchLevel
    status: MatchStatus
    created_at: datetime
    archived_at: datetime | None = None
    error_message: str | None = None
    interview_recommendation: InterviewRecommendation | None = None


class MatchListData(_StrictResponseModel):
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


MatchIdentifier = Annotated[
    str,
    StringConstraints(
        strip_whitespace=True,
        min_length=1,
        max_length=MAX_MATCH_IDENTIFIER_CHARS,
    ),
]
ResumeIdentifier = Annotated[
    str,
    StringConstraints(
        strip_whitespace=True,
        min_length=1,
        max_length=MAX_RESUME_IDENTIFIER_CHARS,
    ),
]
GrowthIdentifier = MatchIdentifier
CandidateName = Annotated[
    str,
    StringConstraints(
        strip_whitespace=True,
        min_length=1,
        max_length=MAX_CANDIDATE_NAME_CHARS,
    ),
]
CandidateSkillName = Annotated[
    str,
    StringConstraints(
        strip_whitespace=True,
        min_length=1,
        max_length=MAX_CANDIDATE_SKILL_NAME_CHARS,
    ),
]
CandidateProficiency = Annotated[
    str,
    StringConstraints(
        strip_whitespace=True,
        min_length=1,
        max_length=MAX_CANDIDATE_PROFICIENCY_CHARS,
    ),
]
CandidateEvidence = Annotated[
    str,
    StringConstraints(
        strip_whitespace=True,
        min_length=1,
        max_length=MAX_CANDIDATE_EVIDENCE_CHARS,
    ),
]


class CandidateSkillInput(StrictRequestModel):
    skill_id: MatchIdentifier | None = None
    skill_name: CandidateSkillName | None = None
    proficiency_level: CandidateProficiency | None = None
    years_experience: float | None = Field(
        default=None,
        ge=0,
        le=MAX_CANDIDATE_YEARS_EXPERIENCE,
    )
    source: CandidateSkillEvidenceSource | None = None
    evidence: CandidateEvidence | None = None

    @model_validator(mode="after")
    def require_skill_identity(self) -> "CandidateSkillInput":
        if self.skill_id is None and self.skill_name is None:
            raise ValueError("候选技能必须提供 skill_id 或 skill_name")
        return self


class MatchOptions(StrictRequestModel):
    include_recommendations: Literal[False] = False
    include_learning_path: Literal[False] = False


class CreateMatchRequest(StrictRequestModel):
    target_job_id: MatchIdentifier
    resume_id: ResumeIdentifier | None = None
    candidate_name: CandidateName | None = None
    candidate_skills: list[CandidateSkillInput] = Field(
        default_factory=list,
        max_length=MAX_MANUAL_CANDIDATE_SKILLS,
    )
    options: MatchOptions | None = None

    @model_validator(mode="after")
    def require_exactly_one_candidate_source(self) -> "CreateMatchRequest":
        has_resume = self.resume_id is not None
        has_manual_skills = bool(self.candidate_skills)
        if has_resume == has_manual_skills:
            raise ValueError("resume_id 与 candidate_skills 必须且只能提供一个")
        return self


class RecommendationItem(_StrictResponseModel):
    item_id: str
    skill_id: str | None
    title: str
    priority: RecommendationPriority
    reason: str
    evidence_ids: list[str]
    suggested_actions: list[str]
    dimension: GrowthDimension = GrowthDimension.TECHNICAL_FOUNDATION
    current_state: str = ""
    target_state: str = ""
    success_criteria: list[str] = Field(default_factory=list)
    estimated_hours: int | None = Field(default=None, ge=1, le=240)
    related_requirement_ids: list[str] = Field(default_factory=list)


class Recommendation(_StrictResponseModel):
    recommendation_id: str
    match_id: str
    target_job_id: str
    overall_score: float = Field(ge=0, le=1)
    summary: str
    items: list[RecommendationItem]
    created_at: datetime
    target_job_title: str | None = None
    positioning_summary: str = ""
    strengths: list[str] = Field(default_factory=list)
    risk_flags: list[str] = Field(default_factory=list)
    interview_focus: list[str] = Field(default_factory=list)
    generator: Literal["structured_llm", "evidence_fallback"] = "evidence_fallback"
    model_name: str | None = None
    generation_warning: str | None = None


class RecommendationResponse(BaseModel):
    success: Literal[True]
    data: Recommendation
    error: None
    meta: ApiMeta


class LearningResource(_StrictResponseModel):
    title: str
    url: str | None = None
    type: str | None = None


class LearningPathStep(_StrictResponseModel):
    order: int = Field(ge=1)
    title: str
    target_skills: list[str]
    estimated_weeks: int = Field(ge=1)
    weekly_hours: int = Field(ge=1, le=60)
    deliverable: str
    resources: list[str]
    phase_type: LearningPhaseType = LearningPhaseType.PRACTICE
    objective: str = ""
    learning_tasks: list[str] = Field(default_factory=list)
    practice_tasks: list[str] = Field(default_factory=list)
    checkpoints: list[str] = Field(default_factory=list)
    evidence_to_collect: list[str] = Field(default_factory=list)
    related_requirement_ids: list[str] = Field(default_factory=list)
    start_week: int = Field(default=1, ge=1)
    end_week: int = Field(default=1, ge=1)


class LearningPath(_StrictResponseModel):
    learning_path_id: str
    match_id: str
    target_job_id: str
    requested_time_budget_weeks: int | None
    weekly_hours: int = Field(ge=1, le=60)
    total_weeks: int = Field(ge=1)
    total_hours: int = Field(ge=0)
    expected_duration: str
    steps: list[LearningPathStep]
    created_at: datetime
    target_job_title: str | None = None
    summary: str = ""
    starting_point: str = ""
    target_outcome: str = ""
    strengths_to_leverage: list[str] = Field(default_factory=list)
    risk_flags: list[str] = Field(default_factory=list)
    generator: Literal["structured_llm", "evidence_fallback"] = "evidence_fallback"
    model_name: str | None = None
    generation_warning: str | None = None


class LearningPathResponse(BaseModel):
    success: Literal[True]
    data: LearningPath
    error: None
    meta: ApiMeta


class CreateRecommendationRequest(StrictRequestModel):
    match_id: MatchIdentifier
    target_job_id: GrowthIdentifier | None = None
    max_items: int = Field(default=5, ge=1, le=MAX_RECOMMENDATION_ITEMS)


class CreateLearningPathRequest(StrictRequestModel):
    match_id: MatchIdentifier
    target_job_id: GrowthIdentifier | None = None
    time_budget_weeks: int | None = Field(
        default=None,
        ge=1,
        le=MAX_LEARNING_PATH_WEEKS,
    )
    weekly_hours: int | None = Field(
        default=None,
        ge=1,
        le=MAX_LEARNING_PATH_WEEKLY_HOURS,
    )


EvidenceReference = Annotated[
    str,
    StringConstraints(
        strip_whitespace=True,
        min_length=1,
        max_length=MAX_PROGRESS_EVIDENCE_REFERENCE_CHARS,
    ),
]


class CreateLearningPathProgressEventRequest(StrictRequestModel):
    step_order: int = Field(ge=1)
    status: LearningPathStepStatus
    evidence_refs: list[EvidenceReference] = Field(
        default_factory=list,
        max_length=MAX_PROGRESS_EVIDENCE_REFERENCES,
        json_schema_extra={"uniqueItems": True},
    )
    note: str | None = Field(default=None, max_length=MAX_PROGRESS_NOTE_CHARS)
    assessment_match_id: MatchIdentifier | None = None
    observed_at: datetime


class LearningPathProgressEvent(_StrictResponseModel):
    event_id: str
    learning_path_id: str
    step_order: int = Field(ge=1)
    status: LearningPathStepStatus
    evidence_refs: list[EvidenceReference] = Field(
        json_schema_extra={"uniqueItems": True},
    )
    note: str | None
    assessment_match_id: str | None
    assessment_score: float | None = Field(ge=0, le=1)
    score_kind: LearningPathScoreKind | None
    observed_at: datetime
    created_at: datetime


class LearningPathStepProgress(_StrictResponseModel):
    step_order: int = Field(ge=1)
    status: LearningPathStepStatus
    latest_event_id: str | None
    observed_at: datetime | None
    evidence_refs: list[EvidenceReference] = Field(
        json_schema_extra={"uniqueItems": True},
    )


class LearningPathScoreObservation(_StrictResponseModel):
    match_id: str
    score: float = Field(ge=0, le=1)
    score_kind: LearningPathScoreKind
    observed_at: datetime


class LearningPathProgress(_StrictResponseModel):
    learning_path_id: str
    baseline_match_id: str
    baseline_score: float = Field(ge=0, le=1)
    completion_rate: float = Field(ge=0, le=1)
    completed_steps: int = Field(ge=0)
    total_steps: int = Field(ge=0)
    steps: list[LearningPathStepProgress]
    score_timeline: list[LearningPathScoreObservation]
    simulated_score: float | None = Field(ge=0, le=1)
    simulated_score_status: Literal["unavailable", "available"]
    updated_at: datetime | None


class LearningPathProgressEventResponse(BaseModel):
    success: Literal[True]
    data: LearningPathProgressEvent
    error: None
    meta: ApiMeta


class LearningPathProgressResponse(BaseModel):
    success: Literal[True]
    data: LearningPathProgress
    error: None
    meta: ApiMeta


__all__ = [
    "AdvantageSkill",
    "CandidateSkillInput",
    "CreateMatchRequest",
    "CreateLearningPathRequest",
    "CreateLearningPathProgressEventRequest",
    "CreateRecommendationRequest",
    "DimensionScores",
    "GrowthIdentifier",
    "LearningPath",
    "LearningPathProgress",
    "LearningPathProgressEvent",
    "LearningPathProgressEventResponse",
    "LearningPathProgressResponse",
    "LearningPathScoreObservation",
    "LearningPathResponse",
    "LearningPathStep",
    "LearningPathStepProgress",
    "LearningResource",
    "MatchedSkill",
    "MatchDetail",
    "MatchListData",
    "MatchListItem",
    "MatchListResponse",
    "MatchIdentifier",
    "MatchOptions",
    "MatchResponse",
    "MissingSkill",
    "Recommendation",
    "RecommendationItem",
    "RecommendationResponse",
    "ResumeIdentifier",
]
