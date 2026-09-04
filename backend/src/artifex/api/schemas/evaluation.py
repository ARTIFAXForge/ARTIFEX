from __future__ import annotations

from datetime import datetime
from typing import Annotated, Any, Literal

from pydantic import BaseModel, ConfigDict, Field, StringConstraints, model_validator

from artifex.api.schemas.common import NonEmptyString, StrictRequestModel
from artifex.api.schemas.data_source import ApiMeta
from artifex.evaluation.input_limits import (
    MAX_EVALUATION_ACCEPTANCE_CONCURRENCY,
    MAX_EVALUATION_CASES,
    MAX_EVALUATION_METRIC_NAME_CHARS,
    MAX_EVALUATION_THRESHOLDS,
    validate_evaluation_case_json,
)
from artifex.models.evaluation import (
    EvaluationAcceptancePhase,
    EvaluationAcceptanceRunStatus,
    EvaluationDatasetStatus,
    EvaluationType,
)
from artifex.models.import_task import TaskStatus


class _StrictResponseModel(BaseModel):
    model_config = ConfigDict(from_attributes=True, extra="forbid")


class EvaluationCaseInput(StrictRequestModel):
    case_id: NonEmptyString = Field(max_length=100)
    input_summary: NonEmptyString = Field(max_length=1000)
    expected: dict[str, Any]
    actual: dict[str, Any]
    metadata: dict[str, Any] = Field(default_factory=dict)

    @model_validator(mode="after")
    def validate_json_workload(self) -> "EvaluationCaseInput":
        validate_evaluation_case_json(
            expected=self.expected,
            actual=self.actual,
            metadata=self.metadata,
        )
        return self


class CreateEvaluationDatasetRequest(StrictRequestModel):
    dataset_name: NonEmptyString = Field(max_length=300)
    evaluation_type: EvaluationType
    dataset_version: NonEmptyString = Field(max_length=100)
    prediction_model_version: NonEmptyString = Field(max_length=200)
    description: str | None = Field(default=None, max_length=2000)
    cases: list[EvaluationCaseInput] = Field(
        min_length=1,
        max_length=MAX_EVALUATION_CASES,
    )


class EvaluationDataset(_StrictResponseModel):
    dataset_id: str
    dataset_name: str
    evaluation_type: EvaluationType
    dataset_version: str
    prediction_model_version: str
    description: str | None
    sample_count: int = Field(ge=1)
    status: EvaluationDatasetStatus
    content_sha256: str = Field(min_length=64, max_length=64)
    created_at: datetime


class EvaluationDatasetPage(_StrictResponseModel):
    items: list[EvaluationDataset]
    page: int = Field(ge=1)
    page_size: int = Field(ge=1, le=100)
    total: int = Field(ge=0)
    has_next: bool


class EvaluationDatasetResponse(BaseModel):
    success: Literal[True]
    data: EvaluationDataset
    error: None
    meta: ApiMeta


class EvaluationDatasetListResponse(BaseModel):
    success: Literal[True]
    data: EvaluationDatasetPage
    error: None
    meta: ApiMeta


class CreateEvaluationRunRequest(StrictRequestModel):
    dataset_id: NonEmptyString = Field(max_length=64)
    evaluation_type: EvaluationType
    model_version: NonEmptyString = Field(max_length=200)
    thresholds: dict[
        Annotated[
            str,
            StringConstraints(
                strip_whitespace=True,
                min_length=1,
                max_length=MAX_EVALUATION_METRIC_NAME_CHARS,
            ),
        ],
        Annotated[float, Field(ge=0, le=1)],
    ] = Field(
        default_factory=dict,
        max_length=MAX_EVALUATION_THRESHOLDS,
    )
    notes: str | None = Field(default=None, max_length=2000)


class EvaluationRun(_StrictResponseModel):
    run_id: str
    evaluation_type: EvaluationType
    dataset_id: str
    model_version: str
    status: TaskStatus
    metrics: dict[str, float]
    thresholds: dict[str, float]
    primary_metric: str
    metric_policy_version: str
    sample_count: int = Field(ge=0)
    passed: bool | None
    error_message: str | None
    failed_cases_url: str
    started_at: datetime | None
    finished_at: datetime | None
    created_at: datetime


class EvaluationRunResponse(BaseModel):
    success: Literal[True]
    data: EvaluationRun
    error: None
    meta: ApiMeta


class EvaluationFailure(_StrictResponseModel):
    failure_id: str
    run_id: str
    case_id: str
    input_summary: str
    expected: dict[str, Any]
    actual: dict[str, Any]
    error_type: str
    note: str | None
    created_at: datetime


class EvaluationFailurePage(_StrictResponseModel):
    items: list[EvaluationFailure]
    page: int = Field(ge=1)
    page_size: int = Field(ge=1, le=100)
    total: int = Field(ge=0)
    has_next: bool


class EvaluationFailureListResponse(BaseModel):
    success: Literal[True]
    data: EvaluationFailurePage
    error: None
    meta: ApiMeta


# ---------------------------------------------------------------------------
# 真实验收管线（XH-202621）：评测页三个按钮背后的运行契约。
# 与上面「对已登记数据集重算分」的旧契约并存；旧路由保持不动。
# ---------------------------------------------------------------------------


class EvaluationAcceptanceModelOption(_StrictResponseModel):
    id: str
    label: str


class EvaluationAcceptancePhaseCapability(_StrictResponseModel):
    phase: EvaluationAcceptancePhase
    label: str
    description: str
    total_cases: int = Field(ge=0)
    metric_name: str
    threshold: float = Field(ge=0, le=1)
    profile_scenario: str
    default_model: str | None
    default_concurrency: int = Field(
        ge=1, le=MAX_EVALUATION_ACCEPTANCE_CONCURRENCY
    )
    available_models: list[EvaluationAcceptanceModelOption]
    active_run_id: str | None
    dataset_id: str | None = None
    dataset_version: str | None = None


class EvaluationAcceptanceCapabilities(_StrictResponseModel):
    dataset_available: bool
    dataset_id: str | None
    dataset_version: str | None
    data_nature: str | None
    policy_version: str
    sample_limits: list[int]
    max_concurrency: int = Field(
        ge=1, le=MAX_EVALUATION_ACCEPTANCE_CONCURRENCY
    )
    limitations: list[str]
    unavailable_reason: str | None
    phases: list[EvaluationAcceptancePhaseCapability]


class EvaluationAcceptanceCapabilitiesResponse(BaseModel):
    success: Literal[True]
    data: EvaluationAcceptanceCapabilities
    error: None
    meta: ApiMeta


class CreateEvaluationAcceptanceRunRequest(StrictRequestModel):
    phase: EvaluationAcceptancePhase
    sample_limit: int | None = Field(default=None, ge=1, le=10_000)
    model: NonEmptyString | None = Field(default=None, max_length=300)
    concurrency: int | None = Field(
        default=None,
        ge=1,
        le=MAX_EVALUATION_ACCEPTANCE_CONCURRENCY,
    )


class EvaluationAcceptancePhaseProgress(_StrictResponseModel):
    phase: EvaluationAcceptancePhase
    finished: int = Field(ge=0)
    total: int = Field(ge=0)
    succeeded: int = Field(ge=0)
    failed: int = Field(ge=0)


class EvaluationAcceptanceRun(_StrictResponseModel):
    run_id: str
    phase: EvaluationAcceptancePhase
    status: EvaluationAcceptanceRunStatus
    sample_limit: int | None
    concurrency: int = Field(ge=1, le=MAX_EVALUATION_ACCEPTANCE_CONCURRENCY)
    is_sampled: bool
    total_cases: int = Field(ge=0)
    completed_cases: int = Field(ge=0)
    failed_cases: int = Field(ge=0)
    progress: list[EvaluationAcceptancePhaseProgress]
    profile_scenario: str
    requested_model: str | None
    effective_model: str | None
    dataset_id: str
    dataset_version: str
    taxonomy_sha256: str
    primary_metric: str
    metric_policy_version: str
    metrics: dict[str, float]
    thresholds: dict[str, float]
    passed: bool | None
    error_message: str | None
    attempt_count: int = Field(ge=0)
    requested_by: str | None
    started_at: datetime | None
    finished_at: datetime | None
    created_at: datetime
    updated_at: datetime


class EvaluationAcceptanceFailureCase(_StrictResponseModel):
    case_id: str
    score: float | None
    components: dict[str, float]
    missing_prediction: bool
    error_type: str | None
    error: str | None


class EvaluationAcceptanceRunDetail(EvaluationAcceptanceRun):
    report: dict[str, Any] | None
    failures: list[EvaluationAcceptanceFailureCase]
    unmapped_diagnostics: list[dict[str, str]]
    prediction_sha256: dict[str, str]
    llm_profile: dict[str, Any]
    limitations: list[str]


class EvaluationAcceptanceRunPage(_StrictResponseModel):
    items: list[EvaluationAcceptanceRun]
    page: int = Field(ge=1)
    page_size: int = Field(ge=1, le=100)
    total: int = Field(ge=0)
    has_next: bool


class EvaluationAcceptanceRunResponse(BaseModel):
    success: Literal[True]
    data: EvaluationAcceptanceRun
    error: None
    meta: ApiMeta


class EvaluationAcceptanceRunDetailResponse(BaseModel):
    success: Literal[True]
    data: EvaluationAcceptanceRunDetail
    error: None
    meta: ApiMeta


class EvaluationAcceptanceRunListResponse(BaseModel):
    success: Literal[True]
    data: EvaluationAcceptanceRunPage
    error: None
    meta: ApiMeta


__all__ = [
    "CreateEvaluationAcceptanceRunRequest",
    "CreateEvaluationDatasetRequest",
    "CreateEvaluationRunRequest",
    "EvaluationAcceptanceCapabilities",
    "EvaluationAcceptanceCapabilitiesResponse",
    "EvaluationAcceptanceFailureCase",
    "EvaluationAcceptanceModelOption",
    "EvaluationAcceptancePhaseCapability",
    "EvaluationAcceptancePhaseProgress",
    "EvaluationAcceptanceRun",
    "EvaluationAcceptanceRunDetail",
    "EvaluationAcceptanceRunDetailResponse",
    "EvaluationAcceptanceRunListResponse",
    "EvaluationAcceptanceRunPage",
    "EvaluationAcceptanceRunResponse",
    "EvaluationCaseInput",
    "EvaluationDataset",
    "EvaluationDatasetListResponse",
    "EvaluationDatasetPage",
    "EvaluationDatasetResponse",
    "EvaluationFailure",
    "EvaluationFailureListResponse",
    "EvaluationFailurePage",
    "EvaluationRun",
    "EvaluationRunResponse",
]
