from __future__ import annotations

from datetime import datetime
from typing import Annotated, Any, Literal

from pydantic import BaseModel, ConfigDict, Field

from artifex.api.schemas.common import NonEmptyString, StrictRequestModel
from artifex.api.schemas.data_source import ApiMeta
from artifex.models.evaluation import (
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


class CreateEvaluationDatasetRequest(StrictRequestModel):
    dataset_name: NonEmptyString = Field(max_length=300)
    evaluation_type: EvaluationType
    dataset_version: NonEmptyString = Field(max_length=100)
    prediction_model_version: NonEmptyString = Field(max_length=200)
    description: str | None = Field(default=None, max_length=2000)
    cases: list[EvaluationCaseInput] = Field(min_length=1, max_length=5000)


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
    dataset_id: NonEmptyString
    evaluation_type: EvaluationType
    model_version: NonEmptyString = Field(max_length=200)
    thresholds: dict[str, Annotated[float, Field(ge=0, le=1)]] = Field(
        default_factory=dict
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


__all__ = [
    "CreateEvaluationDatasetRequest",
    "CreateEvaluationRunRequest",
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
