"""API contracts for deterministic role-capability evolution."""

from __future__ import annotations

from datetime import date, datetime
from typing import Any, Literal

from pydantic import AliasChoices, BaseModel, Field, model_validator

from artifex.api.schemas.common import StrictRequestModel
from artifex.api.schemas.data_source import ApiMeta
from artifex.models.enums import ReviewStatus
from artifex.models.import_task import TaskStatus


class TimeWindow(BaseModel):
    start: date
    end: date

    @model_validator(mode="after")
    def _ordered(self) -> TimeWindow:
        if self.end < self.start:
            raise ValueError("时间窗口 end 不得早于 start")
        return self


class AnalyzeEvolutionRequest(StrictRequestModel):
    baseline_window: TimeWindow
    current_window: TimeWindow
    source_ids: list[str]
    min_confidence: float = Field(default=0.75, ge=0, le=1)

    @model_validator(mode="after")
    def _non_overlapping(self) -> AnalyzeEvolutionRequest:
        if self.baseline_window.end >= self.current_window.start:
            raise ValueError("基准窗口必须早于且不得重叠当前窗口")
        return self


class ApproveEvolutionRequest(StrictRequestModel):
    reviewer: str = Field(min_length=1, max_length=200)
    approved_candidate_ids: list[str] = Field(
        validation_alias=AliasChoices(
            "approved_candidate_ids", "approved_change_ids"
        )
    )
    rejected_candidate_ids: list[str] = Field(
        validation_alias=AliasChoices(
            "rejected_candidate_ids", "rejected_change_ids"
        )
    )
    review_note: str | None = None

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
    trend_state: Literal["emerging", "stable", "declining"]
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
    trend_state: Literal["emerging", "stable", "declining"]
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
    "EvolutionData",
    "EvolutionEventData",
    "EvolutionResponse",
    "TaskAcceptedData",
    "TaskAcceptedResponse",
    "TimeWindow",
]
