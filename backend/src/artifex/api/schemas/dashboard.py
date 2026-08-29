"""Pydantic response models for the read-only Dashboard API."""

from __future__ import annotations

from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from artifex.api.schemas.data_source import ApiMeta
from artifex.dashboard.schema import (
    DashboardAttentionKind,
    DashboardAttentionResourceType,
    DashboardTimeBucket,
    DashboardMetricStatus,
    DashboardValidationStatus,
    JobQualityDimensionKey,
    PostingTimeBasis,
    QualityFindingSeverity,
    RoleGrowthTrend,
)
from artifex.models.evaluation import EvaluationType
from artifex.models.source_discovery import CrawlRunType


class _StrictDashboardModel(BaseModel):
    model_config = ConfigDict(extra="forbid")


class DashboardRateMetric(_StrictDashboardModel):
    value: float | None = Field(ge=0, le=1)
    numerator: int = Field(ge=0)
    denominator: int = Field(ge=0)


class CrawlRunStatusCounts(_StrictDashboardModel):
    pending: int = Field(ge=0)
    running: int = Field(ge=0)
    succeeded: int = Field(ge=0)
    failed: int = Field(ge=0)
    cancelled: int = Field(ge=0)


class CandidateStatusCounts(_StrictDashboardModel):
    discovered: int = Field(ge=0)
    pending_review: int = Field(ge=0)
    approved: int = Field(ge=0)
    queued: int = Field(ge=0)
    fetching: int = Field(ge=0)
    ingested: int = Field(ge=0)
    known: int = Field(ge=0)
    dismissed: int = Field(ge=0)
    retryable_failed: int = Field(ge=0)
    permanent_failed: int = Field(ge=0)


class DashboardDynamicsScope(_StrictDashboardModel):
    model_config = ConfigDict(extra="forbid", populate_by_name=True)

    from_: datetime = Field(alias="from", serialization_alias="from")
    to: datetime
    bucket: DashboardTimeBucket
    timezone: str = Field(min_length=1, max_length=100)
    source_id: str | None
    include_maintenance: bool
    included_run_types: list[CrawlRunType] = Field(
        min_length=1,
        max_length=6,
        json_schema_extra={"uniqueItems": True},
    )


class DashboardSourceSnapshot(_StrictDashboardModel):
    registered_count: int = Field(ge=0)
    crawl_enabled_count: int = Field(ge=0)
    collection_ready_count: int = Field(ge=0)
    collection_ready_definition_version: str = Field(min_length=1)
    latest_discovery_at: datetime | None


class DashboardRunMetrics(_StrictDashboardModel):
    total: int = Field(ge=0)
    by_status: CrawlRunStatusCounts
    pages_fetched: int = Field(ge=0)
    items_discovered: int = Field(ge=0)
    known_items: int = Field(ge=0)
    new_candidates: int = Field(ge=0)
    new_jobs_created: int = Field(ge=0)
    failed_items: int = Field(ge=0)
    success_rate: DashboardRateMetric


class DashboardRecordMetrics(_StrictDashboardModel):
    first_discovered_count: int = Field(ge=0)
    linked_job_count: int = Field(ge=0)
    status_counts: CandidateStatusCounts
    link_rate: DashboardRateMetric


class DashboardBacklogSnapshot(_StrictDashboardModel):
    total: int = Field(ge=0)
    status_counts: CandidateStatusCounts


class DashboardDynamicsBucketItem(_StrictDashboardModel):
    start: datetime
    end: datetime
    complete: bool
    run_count: int = Field(ge=0)
    succeeded: int = Field(ge=0)
    failed: int = Field(ge=0)
    items_discovered: int = Field(ge=0)
    new_candidates: int = Field(ge=0)
    new_jobs_created: int = Field(ge=0)
    failed_items: int = Field(ge=0)
    first_discovered_count: int = Field(ge=0)


class DashboardDynamicsData(_StrictDashboardModel):
    as_of: datetime
    scope: DashboardDynamicsScope
    source_snapshot: DashboardSourceSnapshot
    runs: DashboardRunMetrics
    records: DashboardRecordMetrics
    backlog: DashboardBacklogSnapshot
    buckets: list[DashboardDynamicsBucketItem] = Field(max_length=366)


class DashboardDynamicsResponse(_StrictDashboardModel):
    success: Literal[True]
    data: DashboardDynamicsData
    error: None
    meta: ApiMeta


class DashboardQualityPopulation(_StrictDashboardModel):
    current_job_versions: int = Field(ge=0)
    missing_evaluation: int = Field(ge=0)
    scored: int = Field(ge=0)
    partial: int = Field(ge=0)
    not_assessed: int = Field(ge=0)
    expired: int = Field(ge=0)


class DashboardMeanMetric(_StrictDashboardModel):
    mean: float | None = Field(ge=0, le=100)
    sum: float = Field(ge=0)
    denominator: int = Field(ge=0)


class QualitySeverityCounts(_StrictDashboardModel):
    info: int = Field(ge=0)
    minor: int = Field(ge=0)
    major: int = Field(ge=0)
    critical: int = Field(ge=0)


class DashboardQualityDimension(_StrictDashboardModel):
    key: JobQualityDimensionKey
    mean: float | None = Field(ge=0, le=100)
    sum: float = Field(ge=0)
    denominator: int = Field(ge=0)
    population_denominator: int = Field(ge=0)
    finding_count: int = Field(ge=0)
    by_severity: QualitySeverityCounts


class DashboardQualitySummaryData(_StrictDashboardModel):
    as_of: datetime
    rubric_version: str = Field(min_length=1)
    score_policy_version: str = Field(min_length=1)
    population_definition: Literal["current_published_panorama_job_versions"]
    population: DashboardQualityPopulation
    evaluation_coverage: DashboardRateMetric
    overall_score: DashboardMeanMetric
    dimensions: list[DashboardQualityDimension] = Field(
        min_length=5,
        max_length=5,
        json_schema_extra={"uniqueItems": True},
    )


class DashboardQualitySummaryResponse(_StrictDashboardModel):
    success: Literal[True]
    data: DashboardQualitySummaryData
    error: None
    meta: ApiMeta


class DashboardAttentionKindCounts(_StrictDashboardModel):
    source_health: int = Field(ge=0)
    discovery_run_failure: int = Field(ge=0)
    import_review: int = Field(ge=0)
    candidate_failure: int = Field(ge=0)
    extraction_failure: int = Field(ge=0)
    quality_evaluation: int = Field(ge=0)
    quality_finding: int = Field(ge=0)


class DashboardAttentionSummary(_StrictDashboardModel):
    total: int = Field(ge=0)
    by_kind: DashboardAttentionKindCounts
    by_severity: QualitySeverityCounts


class DashboardAttentionItem(_StrictDashboardModel):
    item_id: str = Field(min_length=1)
    kind: DashboardAttentionKind
    rule_code: str = Field(min_length=1, max_length=100)
    policy_version: str = Field(min_length=1, max_length=100)
    severity: QualityFindingSeverity
    resource_type: DashboardAttentionResourceType
    resource_id: str = Field(min_length=1)
    source_id: str | None
    run_id: str | None
    job_id: str | None
    evaluation_id: str | None
    dimension: str | None = Field(min_length=1, max_length=100)
    title: str = Field(min_length=1, max_length=200)
    summary: str = Field(min_length=1, max_length=1000)
    remediation: str | None = Field(max_length=1000)
    observed_at: datetime | None
    affected_count: int = Field(ge=1)


class DashboardAttentionPage(_StrictDashboardModel):
    as_of: datetime
    summary: DashboardAttentionSummary
    items: list[DashboardAttentionItem]
    page: int = Field(ge=1)
    page_size: int = Field(ge=1, le=100)
    total: int = Field(ge=0)
    has_next: bool


class DashboardAttentionItemListResponse(_StrictDashboardModel):
    success: Literal[True]
    data: DashboardAttentionPage
    error: None
    meta: ApiMeta


class DashboardEvaluationMetric(_StrictDashboardModel):
    evaluation_type: EvaluationType
    status: DashboardMetricStatus
    primary_metric: str = Field(min_length=1)
    value: float | None = Field(ge=0, le=1)
    numerator: int = Field(ge=0)
    denominator: int = Field(ge=0)
    metrics: dict[str, float]
    thresholds: dict[str, float]
    sample_count: int = Field(ge=0)
    dataset_id: str | None
    run_id: str | None
    model_version: str | None
    metric_policy_version: str | None
    evaluated_at: datetime | None


class DashboardEvaluationSummaryData(_StrictDashboardModel):
    as_of: datetime
    items: list[DashboardEvaluationMetric] = Field(min_length=3, max_length=3)


class DashboardEvaluationSummaryResponse(_StrictDashboardModel):
    success: Literal[True]
    data: DashboardEvaluationSummaryData
    error: None
    meta: ApiMeta


class DashboardTimeWindow(_StrictDashboardModel):
    model_config = ConfigDict(extra="forbid", populate_by_name=True)

    from_: datetime = Field(alias="from", serialization_alias="from")
    to: datetime


class DashboardRoleGrowthItem(_StrictDashboardModel):
    job_id: str = Field(min_length=1)
    job_name: str = Field(min_length=1)
    field: str
    level: str
    baseline_count: int = Field(ge=0)
    current_count: int = Field(ge=0)
    baseline_share: float = Field(ge=0, le=1)
    current_share: float = Field(ge=0, le=1)
    delta_pp: float
    growth_rate: float | None
    trend: RoleGrowthTrend
    change_p_value: float | None = Field(ge=0, le=1)
    change_significant: bool
    support_source_count: int = Field(ge=0)
    support_company_count: int = Field(ge=0)


class DashboardRoleGrowthData(_StrictDashboardModel):
    as_of: datetime
    baseline_window: DashboardTimeWindow
    current_window: DashboardTimeWindow
    baseline_total: int = Field(ge=0)
    current_total: int = Field(ge=0)
    minimum_window_sample: int = Field(ge=1)
    items: list[DashboardRoleGrowthItem]
    page: int = Field(ge=1)
    page_size: int = Field(ge=1, le=100)
    total: int = Field(ge=0)
    has_next: bool


class DashboardRoleGrowthResponse(_StrictDashboardModel):
    success: Literal[True]
    data: DashboardRoleGrowthData
    error: None
    meta: ApiMeta


class DashboardSourceCoverage(_StrictDashboardModel):
    """单个来源在窗口内的帖数与 published_at 覆盖率。

    覆盖率不是装饰：只要它低于 1，按发布时间画出来的时间轴就漏掉了对应比例的
    帖子，而漏掉的部分未必是随机的。没有这个数字，时间轴的可信度无法他证。
    """

    source_id: str = Field(min_length=1)
    source_name: str = Field(min_length=1)
    baseline_total: int = Field(ge=0)
    current_total: int = Field(ge=0)
    published_at_coverage: DashboardRateMetric


class DashboardRoleGrowthSourceCell(_StrictDashboardModel):
    """一个 (来源, 岗位) 单元格。份额分母是该来源自己的帖数。"""

    source_id: str = Field(min_length=1)
    job_id: str = Field(min_length=1)
    job_name: str = Field(min_length=1)
    field: str
    level: str
    baseline_count: int = Field(ge=0)
    current_count: int = Field(ge=0)
    baseline_share: float = Field(ge=0, le=1)
    current_share: float = Field(ge=0, le=1)
    delta_pp: float
    growth_rate: float | None
    trend: RoleGrowthTrend
    change_p_value: float | None = Field(ge=0, le=1)
    change_significant: bool


class DashboardRoleGrowthBySourceData(_StrictDashboardModel):
    as_of: datetime
    baseline_window: DashboardTimeWindow
    current_window: DashboardTimeWindow
    #: `per_source_posting`。和 /dashboard/role-growth 的跨来源 canonical 去重
    #: 是两个口径，两边的数字不能相加，也不能互相校验。
    dedupe_basis: str = Field(min_length=1)
    minimum_window_sample: int = Field(ge=1)
    job_limit: int = Field(ge=1, le=50)
    total_jobs: int = Field(ge=0)
    truncated: bool
    sources: list[DashboardSourceCoverage]
    cells: list[DashboardRoleGrowthSourceCell]


class DashboardRoleGrowthBySourceResponse(_StrictDashboardModel):
    success: Literal[True]
    data: DashboardRoleGrowthBySourceData
    error: None
    meta: ApiMeta


class DashboardPostingTrendScope(_StrictDashboardModel):
    model_config = ConfigDict(extra="forbid", populate_by_name=True)

    from_: datetime = Field(alias="from", serialization_alias="from")
    to: datetime
    bucket: DashboardTimeBucket
    timezone: str = Field(min_length=1)
    field: str | None
    level: str | None
    #: `published` = 站点发布时间（只统计给了发布时间的帖子）；
    #: `collected` = 我们的采集时间。两条轴不可混用。
    time_basis: PostingTimeBasis
    dedupe_basis: str = Field(min_length=1)


class DashboardPostingTrendSource(_StrictDashboardModel):
    source_id: str = Field(min_length=1)
    source_name: str = Field(min_length=1)
    total: int = Field(ge=0)


class DashboardPostingTrendBucket(_StrictDashboardModel):
    start: datetime
    end: datetime
    complete: bool
    total: int = Field(ge=0)
    by_source: dict[str, int]


class DashboardPostingTrendData(_StrictDashboardModel):
    as_of: datetime
    scope: DashboardPostingTrendScope
    sources: list[DashboardPostingTrendSource]
    buckets: list[DashboardPostingTrendBucket]
    published_at_coverage: DashboardRateMetric
    published_at_coverage_by_source: list[DashboardSourceCoverage]


class DashboardPostingTrendResponse(_StrictDashboardModel):
    success: Literal[True]
    data: DashboardPostingTrendData
    error: None
    meta: ApiMeta


class DashboardValidationMetric(_StrictDashboardModel):
    status: DashboardValidationStatus
    value: float | None = Field(ge=0, le=1)
    numerator: int = Field(ge=0)
    denominator: int = Field(ge=0)
    definition_version: str = Field(min_length=1)
    source_run_id: str | None


class DashboardCleaningValidationData(_StrictDashboardModel):
    as_of: datetime
    window: DashboardTimeWindow
    source_id: str | None
    raw_record_count: int = Field(ge=0)
    cleaning_coverage: DashboardValidationMetric
    duplicate_record_rate: DashboardValidationMetric
    duplicate_segment_rate: DashboardValidationMetric
    schema_evidence_valid_rate: DashboardValidationMetric
    cross_source_coverage: DashboardValidationMetric
    cross_source_field_agreement: DashboardValidationMetric
    repeat_extraction_consistency: DashboardValidationMetric


class DashboardCleaningValidationResponse(_StrictDashboardModel):
    success: Literal[True]
    data: DashboardCleaningValidationData
    error: None
    meta: ApiMeta


__all__ = [
    "CandidateStatusCounts",
    "DashboardAttentionItem",
    "DashboardAttentionKindCounts",
    "DashboardAttentionItemListResponse",
    "DashboardAttentionPage",
    "DashboardAttentionSummary",
    "DashboardCleaningValidationData",
    "DashboardCleaningValidationResponse",
    "CrawlRunStatusCounts",
    "DashboardBacklogSnapshot",
    "DashboardDynamicsBucketItem",
    "DashboardDynamicsData",
    "DashboardDynamicsResponse",
    "DashboardDynamicsScope",
    "DashboardEvaluationMetric",
    "DashboardEvaluationSummaryData",
    "DashboardEvaluationSummaryResponse",
    "DashboardMeanMetric",
    "DashboardQualityDimension",
    "DashboardQualityPopulation",
    "DashboardQualitySummaryData",
    "DashboardQualitySummaryResponse",
    "DashboardRateMetric",
    "DashboardRecordMetrics",
    "DashboardRoleGrowthData",
    "DashboardRoleGrowthItem",
    "DashboardRoleGrowthResponse",
    "DashboardRunMetrics",
    "QualitySeverityCounts",
    "DashboardSourceSnapshot",
    "DashboardTimeWindow",
    "DashboardValidationMetric",
]
