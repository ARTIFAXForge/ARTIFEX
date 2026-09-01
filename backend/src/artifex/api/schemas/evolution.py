"""API contracts for deterministic role-capability evolution."""

from __future__ import annotations

from datetime import date, datetime
from typing import Annotated, Any, Literal

from pydantic import (
    AliasChoices,
    BaseModel,
    Field,
    StringConstraints,
    model_validator,
)

from artifex.api.schemas.common import StrictRequestModel
from artifex.api.schemas.data_source import ApiMeta
from artifex.models.enums import RequirementType, ReviewStatus, SkillCategory
from artifex.models.import_task import TaskStatus


SourceId = Annotated[
    str,
    StringConstraints(strip_whitespace=True, min_length=1, max_length=200),
]
EvolutionCandidateId = Annotated[
    str,
    StringConstraints(strip_whitespace=True, min_length=1, max_length=64),
]
ReviewerName = Annotated[
    str,
    StringConstraints(strip_whitespace=True, min_length=1, max_length=200),
]
ReviewNote = Annotated[
    str,
    StringConstraints(strip_whitespace=True, min_length=1, max_length=10_000),
]
MAX_EVOLUTION_WINDOW_DAYS = 366
MAX_EVOLUTION_SPAN_DAYS = 1096


class TimeWindow(BaseModel):
    start: date
    end: date

    @model_validator(mode="after")
    def _ordered(self) -> TimeWindow:
        if self.end < self.start:
            raise ValueError("时间窗口 end 不得早于 start")
        if (self.end - self.start).days + 1 > MAX_EVOLUTION_WINDOW_DAYS:
            raise ValueError(
                f"单个时间窗口不得超过 {MAX_EVOLUTION_WINDOW_DAYS} 天"
            )
        return self


class AnalyzeEvolutionRequest(StrictRequestModel):
    baseline_window: TimeWindow
    current_window: TimeWindow
    source_ids: list[SourceId] = Field(max_length=100)
    min_confidence: float = Field(default=0.75, ge=0, le=1)

    @model_validator(mode="after")
    def _non_overlapping(self) -> AnalyzeEvolutionRequest:
        if self.baseline_window.end >= self.current_window.start:
            raise ValueError("基准窗口必须早于且不得重叠当前窗口")
        if (
            self.current_window.end - self.baseline_window.start
        ).days + 1 > MAX_EVOLUTION_SPAN_DAYS:
            raise ValueError(
                f"基准开始到当前结束不得超过 {MAX_EVOLUTION_SPAN_DAYS} 天"
            )
        if len(set(self.source_ids)) != len(self.source_ids):
            raise ValueError("source_ids 不得重复")
        return self


class OptimizeJobRequest(StrictRequestModel):
    """Request automatic, evidence-backed optimization without user inputs."""


class JobOptimizationSkillData(BaseModel):
    skill_id: str
    name: str
    category: SkillCategory
    requirement_type: RequirementType
    weight: float = Field(ge=0, le=1)
    confidence: float = Field(ge=0, le=1)
    action: Literal["retain", "add"]
    reason: str
    ecosystem_evidence_ids: list[str] = Field(
        default_factory=list,
        exclude_if=lambda value: not value,
    )
    ecosystem_skill_candidate_ids: list[str] = Field(
        default_factory=list,
        exclude_if=lambda value: not value,
    )


class JobOptimizationRemovalData(BaseModel):
    skill_id: str
    name: str
    reason: str


class JobOptimizationData(BaseModel):
    job_id: str
    job_name: str
    changed: bool
    status: Literal["published", "unchanged"]
    previous_job_version_id: str
    previous_version: int = Field(ge=1)
    job_version_id: str
    version: int = Field(ge=1)
    extraction_revision_id: str | None
    extraction_revision_no: int | None
    direction: str
    definition: str
    responsibilities: list[str]
    application_scenarios: list[str]
    skills: list[JobOptimizationSkillData]
    removed_skills: list[JobOptimizationRemovalData]
    change_summary: str
    model_name: str
    prompt_version: str
    llm_requests: int = Field(ge=1)
    input_tokens: int = Field(ge=0)
    output_tokens: int = Field(ge=0)
    latency_ms: float = Field(ge=0)
    human_review_required: Literal[False] = False


class JobOptimizationResponse(BaseModel):
    success: Literal[True]
    data: JobOptimizationData
    error: None
    meta: ApiMeta


class ApproveEvolutionRequest(StrictRequestModel):
    reviewer: ReviewerName
    approved_candidate_ids: list[EvolutionCandidateId] = Field(
        validation_alias=AliasChoices("approved_candidate_ids", "approved_change_ids"),
        max_length=1_000,
    )
    rejected_candidate_ids: list[EvolutionCandidateId] = Field(
        validation_alias=AliasChoices("rejected_candidate_ids", "rejected_change_ids"),
        max_length=1_000,
    )
    review_note: ReviewNote | None = None

    @model_validator(mode="after")
    def _disjoint(self) -> ApproveEvolutionRequest:
        approved = set(self.approved_candidate_ids)
        rejected = set(self.rejected_candidate_ids)
        if len(approved) != len(self.approved_candidate_ids):
            raise ValueError("approved_candidate_ids 不得重复")
        if len(rejected) != len(self.rejected_candidate_ids):
            raise ValueError("rejected_candidate_ids 不得重复")
        if approved & rejected:
            raise ValueError("同一 candidate 不得同时通过和拒绝")
        return self


class CapabilityCandidate(BaseModel):
    candidate_id: str
    item_type: Literal["skill", "derived_capability"]
    item_id: str
    name: str
    requirement_level: Literal["core", "common", "optional", "excluded"]
    trend_state: Literal[
        "emerging", "rising", "established", "stable", "declining", "obsolete"
    ]
    scope: Literal[
        "exact_role",
        "child_specialization",
        "context_only",
        "parent_generalized",
    ]
    confidence: float = Field(ge=0, le=1)
    publishable: bool
    decision: Literal["pending", "approved", "rejected"]
    details: dict[str, Any]


class EvolutionEventData(BaseModel):
    event_type: str
    item_type: str
    item_id: str
    name: str
    before_requirement_level: str
    after_requirement_level: str
    before_trend_state: str
    after_trend_state: str
    scope: str
    confidence: float = Field(ge=0, le=1)
    reason_codes: list[str]


class EvolutionData(BaseModel):
    evolution_id: str | None = None
    job_id: str
    job_name: str
    baseline_window: TimeWindow | None = None
    current_window: TimeWindow | None = None
    analysis_version: str | None = None
    profile_hash: str | None = None
    ready: bool = False
    diagnostics: dict[str, Any] = Field(default_factory=dict)
    events: list[EvolutionEventData] = Field(default_factory=list)
    candidates: list[CapabilityCandidate] = Field(default_factory=list)
    applied_profile_version_id: str | None = None
    status: str = ReviewStatus.DRAFT.value


class EvolutionResponse(BaseModel):
    success: Literal[True]
    data: EvolutionData
    error: None
    meta: ApiMeta


class TaskAcceptedData(BaseModel):
    task_id: str
    status: TaskStatus


class TaskAcceptedResponse(BaseModel):
    success: Literal[True]
    data: TaskAcceptedData
    error: None
    meta: ApiMeta


class ExtractionCohortData(BaseModel):
    model_name: str
    prompt_version: str
    schema_version: str
    normalizer_version: str | None


class CapabilityWebRetrievalData(BaseModel):
    retrieval_id: str
    target_window: Literal["baseline", "current"]
    observed_window: Literal["baseline", "current"] | None
    origin: Literal["websearch", "corpus_replay"]
    query: str
    provider: str
    search_rank: int
    result_title: str
    result_snippet: str
    result_source: str
    requested_url: str
    final_url: str | None
    source_domain: str
    status: str
    http_status_code: int | None
    content_type: str | None
    content_digest: str | None
    content_bytes: int | None
    observed_title: str | None
    observed_company: str | None
    observed_location: str | None
    observed_published_at: datetime | None
    source_id: str | None
    import_task_id: str | None
    import_retry_count: int
    import_attempts: list[dict[str, Any]]
    next_import_retry_at: datetime | None
    raw_posting_id: str | None
    extraction_id: str | None
    matched_job_id: str | None
    job_version_id: str | None
    fetch_mode: str | None
    crawl4ai_used: bool
    duplicate_content: bool
    role_match_confidence: float | None
    extraction_cohort: ExtractionCohortData | None
    decision_reason_codes: list[str]
    error_code: str | None
    error_message: str | None
    searched_at: datetime
    fetched_at: datetime | None


class CapabilitySupplementData(BaseModel):
    supplement_run_id: str
    source_evolution_id: str
    result_evolution_id: str | None
    job_id: str
    job_name: str
    role_field: str
    role_level: str
    baseline_window: TimeWindow
    current_window: TimeWindow
    min_confidence: float
    target_cohort: ExtractionCohortData
    status: str
    trigger_reason_codes: list[str]
    trigger_diagnostics: dict[str, Any]
    search_log: list[dict[str, Any]]
    result_ready: bool
    error_code: str | None
    error_message: str | None
    attempt_count: int
    failure_count: int
    started_at: datetime | None
    finished_at: datetime | None
    created_at: datetime
    updated_at: datetime
    retrievals: list[CapabilityWebRetrievalData]


class CapabilitySupplementResponse(BaseModel):
    success: Literal[True]
    data: CapabilitySupplementData
    error: None
    meta: ApiMeta


class ApproveEvolutionData(BaseModel):
    evolution_id: str
    status: str
    profile_version_id: str | None
    profile_version: int | None
    profile_hash: str | None


class ApproveEvolutionResponse(BaseModel):
    success: Literal[True]
    data: ApproveEvolutionData
    error: None
    meta: ApiMeta


class CapabilityProfileItem(BaseModel):
    item_type: Literal["skill", "derived_capability"]
    item_id: str
    name: str
    requirement_level: Literal["core", "common", "optional"]
    trend_state: Literal[
        "emerging", "rising", "established", "stable", "declining", "obsolete"
    ]
    scope: Literal["exact_role", "parent_generalized"]
    confidence: float = Field(ge=0, le=1)
    details: dict[str, Any]


class CapabilityProfileData(BaseModel):
    job_id: str
    profile_version_id: str | None = None
    version: int | None = None
    profile_hash: str | None = None
    algorithm_version: str | None = None
    source_evolution_id: str | None = None
    previous_profile_version_id: str | None = None
    published_by: str | None = None
    publish_note: str | None = None
    published_at: datetime | None = None
    items: list[CapabilityProfileItem] = Field(default_factory=list)


class CapabilityProfileResponse(BaseModel):
    success: Literal[True]
    data: CapabilityProfileData
    error: None
    meta: ApiMeta


__all__ = [
    "AnalyzeEvolutionRequest",
    "ApproveEvolutionData",
    "ApproveEvolutionRequest",
    "ApproveEvolutionResponse",
    "CapabilityCandidate",
    "CapabilityProfileData",
    "CapabilityProfileItem",
    "CapabilityProfileResponse",
    "CapabilitySupplementData",
    "CapabilitySupplementResponse",
    "CapabilityWebRetrievalData",
    "EvolutionData",
    "EvolutionEventData",
    "EvolutionResponse",
    "ExtractionCohortData",
    "JobOptimizationData",
    "JobOptimizationRemovalData",
    "JobOptimizationResponse",
    "JobOptimizationSkillData",
    "OptimizeJobRequest",
    "TaskAcceptedData",
    "TaskAcceptedResponse",
    "TimeWindow",
]
