from datetime import datetime
from typing import Annotated, Any, Literal

from pydantic import BaseModel, ConfigDict, Field, StringConstraints

from artifex.api.schemas.common import StrictRequestModel
from artifex.api.schemas.data_source import ApiMeta
from artifex.models.source_discovery import (
    CandidateStatus,
    CrawlRunStatus,
    CrawlRunType,
    CrawlTriggerType,
)


class StartDiscoveryRunRequest(StrictRequestModel):
    run_type: Literal[
        CrawlRunType.INCREMENTAL,
        CrawlRunType.EXTENDED,
        CrawlRunType.FULL,
    ] = CrawlRunType.INCREMENTAL
    endpoint_ids: list[
        Annotated[
            str,
            StringConstraints(strip_whitespace=True, min_length=1, max_length=200),
        ]
    ] | None = Field(default=None, min_length=1, max_length=50)
    reason: Annotated[
        str | None,
        StringConstraints(strip_whitespace=True, min_length=1, max_length=500),
    ] = None


class ResolveLocatorRequest(StrictRequestModel):
    allow_browser: bool = True
    repair: bool = True


class CrawlRunAccepted(BaseModel):
    run_id: str
    status: CrawlRunStatus


class CrawlRunRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    run_id: str
    source_id: str
    endpoint_id: str | None
    profile_id: str | None
    run_type: CrawlRunType
    trigger_type: CrawlTriggerType
    status: CrawlRunStatus
    reason: str | None
    pages_fetched: int = Field(ge=0)
    items_discovered: int = Field(ge=0)
    known_items: int = Field(ge=0)
    new_candidates: int = Field(ge=0)
    new_jobs_created: int = Field(ge=0)
    locator_updates: int = Field(ge=0)
    failed_items: int = Field(ge=0)
    error_summary: str | None
    stats: dict[str, Any]
    candidate_status_counts: dict[str, int]
    candidate_processing_complete: bool
    started_at: datetime | None
    finished_at: datetime | None
    created_at: datetime
    updated_at: datetime


class DiscoveryRecordRead(BaseModel):
    model_config = ConfigDict(from_attributes=True, extra="forbid")

    candidate_id: str
    source_id: str = Field(min_length=1)
    discovery_run_id: str = Field(min_length=1)
    import_task_id: str | None
    job_id: str | None
    job_number: str | None
    job_title: str
    source_name: str
    location: str | None
    source_url: str | None
    status: CandidateStatus
    date_posted: datetime | None
    first_discovered_at: datetime
    updated_at: datetime
    error_message: str | None


class DiscoveryRecordPage(BaseModel):
    model_config = ConfigDict(extra="forbid")

    items: list[DiscoveryRecordRead]
    page: int = Field(ge=1)
    page_size: int = Field(ge=1, le=100)
    total: int = Field(ge=0)
    has_next: bool


class JobLocatorRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    locator_id: str
    locator_type: str
    locator: dict[str, Any]
    priority: int = Field(ge=0)
    health_score: float = Field(ge=0, le=1)
    status: str
    profile_id: str | None
    last_success_at: datetime | None
    last_failure_at: datetime | None
    consecutive_failures: int = Field(ge=0)


class JobLocatorList(BaseModel):
    binding_id: str
    items: list[JobLocatorRead]


class ResolvedJobLocatorRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    binding_id: str
    resolved: bool
    locator_id: str | None
    locator_type: str | None
    url: str | None
    external_job_id: str | None
    confidence: float | None = Field(default=None, ge=0, le=1)
    resolution_path: list[str]
    reason: str | None
    retryable: bool
    source_status: str | None
    repair_run_id: str | None


class CrawlRunAcceptedResponse(BaseModel):
    success: Literal[True]
    data: CrawlRunAccepted
    error: None
    meta: ApiMeta


class CrawlRunResponse(BaseModel):
    success: Literal[True]
    data: CrawlRunRead
    error: None
    meta: ApiMeta


class DiscoveredJobPreviewRead(BaseModel):
    title: str
    location: str | None


class DiscoveryRunRecordRead(BaseModel):
    """不暴露任何内部标识的单次岗位发现业务记录。"""

    model_config = ConfigDict(from_attributes=True)

    source_name: str
    run_type: Literal[
        CrawlRunType.INCREMENTAL,
        CrawlRunType.EXTENDED,
        CrawlRunType.FULL,
    ]
    trigger_type: CrawlTriggerType
    status: CrawlRunStatus
    reason: str | None
    pages_fetched: int = Field(ge=0)
    items_discovered: int = Field(ge=0)
    known_items: int = Field(ge=0)
    new_jobs: int = Field(ge=0)
    imported_jobs: int = Field(ge=0)
    locator_updates: int = Field(ge=0)
    failed_items: int = Field(ge=0)
    error_summary: str | None
    duration_ms: int | None = Field(default=None, ge=0)
    input_tokens: int = Field(ge=0)
    output_tokens: int = Field(ge=0)
    total_tokens: int = Field(ge=0)
    token_usage_available: bool
    new_job_previews: list[DiscoveredJobPreviewRead]
    started_at: datetime | None
    finished_at: datetime | None
    created_at: datetime
    updated_at: datetime


class DiscoveryRunRecordPage(BaseModel):
    items: list[DiscoveryRunRecordRead]
    page: int = Field(ge=1)
    page_size: int = Field(ge=1, le=100)
    total: int = Field(ge=0)
    has_next: bool
class DiscoveryRecordListResponse(BaseModel):
    success: Literal[True]
    data: DiscoveryRecordPage
    error: None
    meta: ApiMeta


class DiscoveryRunRecordListResponse(BaseModel):
    success: Literal[True]
    data: DiscoveryRunRecordPage
    error: None
    meta: ApiMeta


class JobLocatorListResponse(BaseModel):
    success: Literal[True]
    data: JobLocatorList
    error: None
    meta: ApiMeta


class ResolveLocatorResponse(BaseModel):
    success: Literal[True]
    data: ResolvedJobLocatorRead
    error: None
    meta: ApiMeta


__all__ = [
    "CrawlRunAccepted",
    "CrawlRunAcceptedResponse",
    "CrawlRunRead",
    "CrawlRunResponse",
    "DiscoveredJobPreviewRead",
    "DiscoveryRecordListResponse",
    "DiscoveryRecordPage",
    "DiscoveryRecordRead",
    "DiscoveryRunRecordListResponse",
    "DiscoveryRunRecordPage",
    "DiscoveryRunRecordRead",
    "JobLocatorList",
    "JobLocatorListResponse",
    "JobLocatorRead",
    "ResolveLocatorRequest",
    "ResolveLocatorResponse",
    "ResolvedJobLocatorRead",
    "StartDiscoveryRunRequest",
]
