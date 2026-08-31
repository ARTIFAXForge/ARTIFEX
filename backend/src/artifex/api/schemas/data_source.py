from datetime import datetime
from typing import Annotated, Any, Literal

from pydantic import (
    AnyHttpUrl,
    BaseModel,
    ConfigDict,
    Field,
    StringConstraints,
    model_validator,
)

from artifex.api.schemas.common import NonEmptyString, StrictRequestModel
from artifex.ingestion.import_limits import (
    MAX_IMPORT_EXTERNAL_ID_CHARS,
    MAX_IMPORT_ITEMS,
    MAX_IMPORT_SOURCE_ID_CHARS,
    MAX_RAW_JOB_DESCRIPTION_CHARS,
)
from artifex.models.data_source import DataSourceStatus, SourceType, TrustLevel
from artifex.models.import_task import (
    ImportItemStatus,
    ImportReviewStatus,
    ImportTaskOrigin,
    TaskStatus,
)
from artifex.models.source_discovery import EndpointType, FetchMode


Hostname = Annotated[
    str,
    StringConstraints(
        strip_whitespace=True,
        to_lower=True,
        min_length=1,
        max_length=253,
        pattern=r"^[A-Za-z0-9.-]+$",
    ),
]


class CreateDataSourceEndpointRequest(StrictRequestModel):
    name: Annotated[
        str,
        StringConstraints(strip_whitespace=True, min_length=1, max_length=200),
    ]
    url: AnyHttpUrl
    endpoint_type: EndpointType = EndpointType.AUTO
    fetch_mode: FetchMode = FetchMode.AUTO
    scope: dict[str, Any] = Field(default_factory=dict)
    priority: int = Field(default=100, ge=0, le=10_000)
    enabled: bool = True


class UpdateDataSourceEndpointRequest(StrictRequestModel):
    endpoint_id: NonEmptyString | None = None
    name: Annotated[
        str,
        StringConstraints(strip_whitespace=True, min_length=1, max_length=200),
    ]
    url: AnyHttpUrl
    endpoint_type: EndpointType
    fetch_mode: FetchMode
    scope: dict[str, Any]
    priority: int = Field(ge=0, le=10_000)
    enabled: bool


class CreateDataSourceRequest(StrictRequestModel):
    name: Annotated[
        str, StringConstraints(strip_whitespace=True, min_length=1, max_length=200)
    ]
    source_type: SourceType
    base_url: AnyHttpUrl | None = None
    license: Annotated[
        str | None,
        StringConstraints(strip_whitespace=True, min_length=1, max_length=100),
    ] = None
    trust_level: TrustLevel
    description: NonEmptyString | None = None
    allowed_domains: list[Hostname] = Field(default_factory=list, max_length=100)
    crawl_enabled: bool = False
    crawl_interval_seconds: int = Field(default=3600, ge=300, le=604_800)
    endpoints: list[CreateDataSourceEndpointRequest] = Field(
        default_factory=list,
        max_length=50,
    )


class UpdateDataSourceRequest(StrictRequestModel):
    name: Annotated[
        str, StringConstraints(strip_whitespace=True, min_length=1, max_length=200)
    ]
    source_type: SourceType
    base_url: AnyHttpUrl | None
    license: Annotated[
        str | None,
        StringConstraints(strip_whitespace=True, min_length=1, max_length=100),
    ]
    trust_level: TrustLevel
    description: NonEmptyString | None
    allowed_domains: list[Hostname] = Field(max_length=100)
    crawl_enabled: bool
    crawl_interval_seconds: int = Field(ge=300, le=604_800)
    endpoints: list[UpdateDataSourceEndpointRequest] = Field(max_length=50)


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


class DataSourceNotFoundApiError(ApiError):
    code: Literal["DATA_SOURCE_NOT_FOUND"]


class DataSourceNotFoundErrorResponse(ErrorResponse):
    error: DataSourceNotFoundApiError


class QueryValidationApiError(ApiError):
    code: Literal["VALIDATION_ERROR"]


class QueryValidationErrorResponse(ErrorResponse):
    error: QueryValidationApiError


class DataSourceEndpoint(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    endpoint_id: str
    name: str
    url: str
    endpoint_type: EndpointType
    fetch_mode: FetchMode
    scope_json: dict[str, Any]
    priority: int = Field(ge=0)
    enabled: bool
    endpoint_status: str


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
    allowed_domains: list[str] = Field(default_factory=list)
    crawl_enabled: bool = False
    crawl_interval_seconds: int = 3600
    active_profile_id: str | None = None
    health_score: float = Field(default=1.0, ge=0, le=1)
    consecutive_failures: int = Field(default=0, ge=0)
    last_probe_at: datetime | None = None
    last_discovery_at: datetime | None = None
    last_success_at: datetime | None = None
    next_discovery_at: datetime | None = None
    archived_at: datetime | None = None
    endpoints: list[DataSourceEndpoint] = Field(default_factory=list)
    probe_run_id: str | None = None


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


class DataSourceLifecycleResult(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    source_id: str
    status: DataSourceStatus
    affected_job_count: int = Field(ge=0)
    shared_job_count: int = Field(ge=0)


class DataSourceLifecycleResponse(BaseModel):
    success: Literal[True]
    data: DataSourceLifecycleResult
    error: None
    meta: ApiMeta


# Backwards-compatible name for internal callers.
DataSourceRead = DataSource


class RawJobPostingInput(StrictRequestModel):
    """One JD source record; external_id is source identity, not job_number."""

    external_id: Annotated[
        str,
        StringConstraints(
            strip_whitespace=True,
            min_length=1,
            max_length=MAX_IMPORT_EXTERNAL_ID_CHARS,
        ),
    ]
    raw_jd: Annotated[
        str,
        StringConstraints(
            strip_whitespace=True,
            min_length=1,
            max_length=MAX_RAW_JOB_DESCRIPTION_CHARS,
        ),
    ]
    company: Annotated[
        str | None,
        StringConstraints(strip_whitespace=True, min_length=1, max_length=300),
    ] = None
    url: AnyHttpUrl | None = None
    published_at: datetime | None = None

    @model_validator(mode="after")
    def reject_url_credentials(self) -> "RawJobPostingInput":
        if self.url is not None and (
            self.url.username is not None or self.url.password is not None
        ):
            raise ValueError("JD source URL cannot contain credentials")
        return self


class ImportJobPostingsRequest(StrictRequestModel):
    source_id: Annotated[
        str,
        StringConstraints(
            strip_whitespace=True,
            min_length=1,
            max_length=MAX_IMPORT_SOURCE_ID_CHARS,
        ),
    ]
    items: list[RawJobPostingInput] = Field(
        min_length=1,
        max_length=MAX_IMPORT_ITEMS,
    )


class CancelImportTasksRequest(StrictRequestModel):
    task_ids: list[
        Annotated[
            str,
            StringConstraints(
                strip_whitespace=True,
                min_length=1,
                max_length=200,
            ),
        ]
    ] = Field(min_length=1, max_length=100)

    @model_validator(mode="after")
    def reject_duplicate_task_ids(self) -> "CancelImportTasksRequest":
        if len(set(self.task_ids)) != len(self.task_ids):
            raise ValueError("task_ids 不能重复")
        return self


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
    origin: ImportTaskOrigin
    review_status: ImportReviewStatus
    discovery_run_id: str | None = None
    discovery_run_count: int = Field(ge=0)
    reviewed_by_actor_id: str | None = None
    reviewed_at: datetime | None = None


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
    pending_count: int = Field(ge=0)
    rejected_count: int = Field(ge=0)
    processed_count: int = Field(ge=0)
    failed_count: int = Field(ge=0)
    message: str | None = None
    created_at: datetime
    updated_at: datetime
    origin: ImportTaskOrigin
    review_status: ImportReviewStatus
    discovery_run_id: str | None = None
    discovery_run_count: int = Field(ge=0)
    reviewed_by_actor_id: str | None = None
    reviewed_at: datetime | None = None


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


class ImportTaskClearResult(BaseModel):
    deleted_count: int = Field(ge=0)
    deleted_at: datetime


class ImportTaskClearResponse(BaseModel):
    success: Literal[True]
    data: ImportTaskClearResult
    error: None
    meta: ApiMeta


class ImportTaskCancelResult(BaseModel):
    task_id: str
    status: Literal["cancelled"]


class ImportTaskCancelResponse(BaseModel):
    success: Literal[True]
    data: ImportTaskCancelResult
    error: None
    meta: ApiMeta


class ImportTaskBatchCancelResult(BaseModel):
    requested_count: int = Field(ge=1)
    cancelled_count: int = Field(ge=0)
    skipped_count: int = Field(ge=0)
    cancelled_task_ids: list[str]
    skipped_task_ids: list[str]


class ImportTaskBatchCancelResponse(BaseModel):
    success: Literal[True]
    data: ImportTaskBatchCancelResult
    error: None
    meta: ApiMeta


class ImportTaskItemQualityScores(BaseModel):
    model_config = ConfigDict(extra="forbid")

    snapshot_evaluation_id: str
    rubric_version: Literal["jd_comprehensive_rubric_v3.0"]
    schema_version: Literal["2.0.0"]
    score_scope: Literal["as_of_comprehensive"]
    score_status: Literal["scored", "partial", "not_assessed", "expired"]
    data_record_score: float | None = Field(ge=0, le=100)
    content_quality_score: float | None = Field(ge=0, le=100)
    extraction_evidence_score: float | None = Field(
        ge=0,
        le=100,
    )
    temporal_score: float | None = Field(ge=0, le=100)
    content_independence_score: float | None = Field(
        ge=0,
        le=100,
    )
    jd_snapshot_quality_score: float | None = Field(
        ge=0,
        le=100,
    )
    jd_overall_score: float | None = Field(ge=0, le=100)
    score_as_of: datetime
    valid_until: datetime | None
    status_observation_id: str | None
    observed_status: Literal["active", "inactive", "closed", "unknown"]
    status_observed_at: datetime | None
    status_confidence: float | None = Field(ge=0, le=1)
    market_freshness_score: float | None = Field(ge=0, le=100)
    temporal_basis: Literal[
        "observed_status",
        "stale_observed_status",
        "published_at_estimate",
        "collected_at_proxy",
        "not_assessed",
    ]
    current_active_count_eligible: bool
    missing_dimensions: list[
        Literal[
            "data_record",
            "content_quality",
            "extraction_evidence",
            "temporal",
            "content_independence",
        ]
    ]
    corpus_scope: str | None
    corpus_snapshot_id: str | None
    corpus_record_count: int = Field(ge=0)
    candidate_recall_mode: Literal[
        "lexical_only",
        "lexical_and_embedding",
    ]
    embedding_model: str | None
    embedding_dimension: int | None = Field(ge=1)
    score_policy_version: str
    temporal_policy_version: str
    provenance_detector_version: str
    projection_version: str
    embedding_model_version: str | None


class ImportTaskItemDetail(BaseModel):
    item_id: int = Field(ge=1)
    raw_posting_id: str | None
    candidate_id: str | None
    external_id: str
    title: str | None
    location: str | None
    source_url: str | None
    published_at: datetime | None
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


class ReviewDiscoveryImportTaskRequest(StrictRequestModel):
    decision: Literal["approve", "reject"]
    selection_mode: Literal["selected", "all"] = "selected"
    selected_item_ids: list[Annotated[int, Field(ge=1)]] = Field(
        default_factory=list,
    )

    @model_validator(mode="after")
    def validate_selection(self) -> "ReviewDiscoveryImportTaskRequest":
        if len(set(self.selected_item_ids)) != len(self.selected_item_ids):
            raise ValueError("selected_item_ids 不能重复")
        if (
            self.decision == "approve"
            and self.selection_mode == "selected"
            and not self.selected_item_ids
        ):
            raise ValueError("确认导入时至少选择一个岗位")
        if self.selection_mode == "all" and self.selected_item_ids:
            raise ValueError("全部导入时不能同时提交 selected_item_ids")
        if self.decision == "reject" and (
            self.selection_mode != "selected" or self.selected_item_ids
        ):
            raise ValueError("全部不导入时不能同时选择岗位或全部导入")
        return self


class ImportTaskReviewResult(BaseModel):
    task_id: str
    import_task_id: str | None
    status: TaskStatus
    review_status: ImportReviewStatus
    selected_count: int = Field(ge=0)
    rejected_count: int = Field(ge=0)
    pending_count: int = Field(ge=0)
    reviewed_at: datetime
    reviewed_by_actor_id: str


class ImportTaskReviewResponse(BaseModel):
    success: Literal[True]
    data: ImportTaskReviewResult
    error: None
    meta: ApiMeta
