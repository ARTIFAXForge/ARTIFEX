from datetime import datetime
from typing import Annotated, Any, Literal

from pydantic import AnyHttpUrl, BaseModel, ConfigDict, Field, StringConstraints

from artifex.api.schemas.common import NonEmptyString, StrictRequestModel
from artifex.models.data_source import DataSourceStatus, SourceType, TrustLevel
from artifex.models.import_task import ImportItemStatus, TaskStatus


class CreateDataSourceRequest(StrictRequestModel):
    name: Annotated[
        str, StringConstraints(strip_whitespace=True, min_length=1, max_length=200)
    ]
    source_type: SourceType
    base_url: AnyHttpUrl | None = None
    license: Annotated[
        str | None, StringConstraints(strip_whitespace=True, min_length=1, max_length=100)
    ] = None
    trust_level: TrustLevel
    description: NonEmptyString | None = None


class ApiMeta(BaseModel):
    request_id: str
    timestamp: datetime


class ApiError(BaseModel):
    code: str
    message: str
    details: list[dict[str, Any]] | None = None


class ErrorResponse(BaseModel):
    success: Literal[False]
    data: None
    error: ApiError
    meta: ApiMeta


class DataSource(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    source_id: str
    name: str
    source_type: SourceType
    base_url: str | None = None
    license: str | None = None
    trust_level: TrustLevel
    description: str | None = None
    status: DataSourceStatus


class DataSourcePage(BaseModel):
    items: list[DataSource]
    page: int = Field(ge=1)
    page_size: int = Field(ge=1)
    total: int = Field(ge=0)
    has_next: bool


class DataSourceResponse(BaseModel):
    success: Literal[True]
    data: DataSource
    error: None
    meta: ApiMeta


class DataSourceListResponse(BaseModel):
    success: Literal[True]
    data: DataSourcePage
    error: None
    meta: ApiMeta


# Backwards-compatible name for internal callers.
DataSourceRead = DataSource


class RawJobPostingInput(StrictRequestModel):
    """One JD source record; external_id is source identity, not job_number."""

    external_id: Annotated[
        str, StringConstraints(strip_whitespace=True, min_length=1)
    ]
    raw_jd: NonEmptyString
    url: AnyHttpUrl | None = None
    published_at: datetime | None = None


class ImportJobPostingsRequest(StrictRequestModel):
    source_id: NonEmptyString
    items: list[RawJobPostingInput] = Field(min_length=1)


class ImportTaskAccepted(BaseModel):
    task_id: str
    status: TaskStatus
    accepted_count: int = Field(ge=0)
    rejected_count: int = Field(ge=0)


class ImportTaskAcceptedResponse(BaseModel):
    success: Literal[True]
    data: ImportTaskAccepted
    error: None
    meta: ApiMeta


class Task(BaseModel):
    task_id: str
    task_type: Literal["import_job_postings"]
    status: TaskStatus
    progress: float = Field(ge=0, le=1)
    message: str | None = None
    result_id: str | None = None
    result: dict[str, Any] | None = None
    created_at: datetime
    updated_at: datetime


class TaskResponse(BaseModel):
    success: Literal[True]
    data: Task
    error: None
    meta: ApiMeta


class ImportTaskSummary(BaseModel):
    task_id: str
    source_id: str
    task_type: Literal["import_job_postings"]
    status: TaskStatus
    progress: float = Field(ge=0, le=1)
    accepted_count: int = Field(ge=0)
    rejected_count: int = Field(ge=0)
    processed_count: int = Field(ge=0)
    failed_count: int = Field(ge=0)
    message: str | None = None
    created_at: datetime
    updated_at: datetime


class ImportTaskPage(BaseModel):
    items: list[ImportTaskSummary]
    page: int = Field(ge=1)
    page_size: int = Field(ge=1)
    total: int = Field(ge=0)
    has_next: bool


class ImportTaskListResponse(BaseModel):
    success: Literal[True]
    data: ImportTaskPage
    error: None
    meta: ApiMeta


class ImportTaskItemQualityScores(BaseModel):
    evaluation_id: str
    rubric_version: str
    data_record_score: float = Field(ge=0, le=100)
    content_quality_score: float = Field(ge=0, le=100)
    extraction_evidence_score: float = Field(ge=0, le=100)
    jd_quality_score: float = Field(ge=0, le=100)


class ImportTaskItemDetail(BaseModel):
    item_id: int = Field(ge=1)
    raw_posting_id: str | None
    external_id: str
    title: str | None
    status: ImportItemStatus
    error_code: str | None
    error_message: str | None
    created_at: datetime
    updated_at: datetime
    quality_scores: ImportTaskItemQualityScores | None


class ImportTaskItemPage(BaseModel):
    items: list[ImportTaskItemDetail]
    page: int = Field(ge=1)
    page_size: int = Field(ge=1)
    total: int = Field(ge=0)
    has_next: bool


class ImportTaskItemListResponse(BaseModel):
    success: Literal[True]
    data: ImportTaskItemPage
    error: None
    meta: ApiMeta
