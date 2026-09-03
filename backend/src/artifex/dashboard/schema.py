"""Dashboard domain rows, immutable views, and pure aggregation helpers.

The dashboard is deliberately a read model. PostgreSQL repositories return small,
explicit rows and the functions in this module apply the public metric semantics:
calendar buckets, zero filling, denominators, current quality population, and safe
attention messages. No worker error text is ever copied into an API view.
"""

from __future__ import annotations

from dataclasses import dataclass, replace
from datetime import UTC, datetime, timedelta
from enum import StrEnum
from hashlib import sha256
import math
from typing import Any
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from artifex.evaluation.job_comprehensive_quality import (
    StatusObservationInput,
    evaluate_temporal_quality,
    recompose_current_quality_metrics,
)
from artifex.models.source_discovery import (
    CandidateStatus,
    CrawlRunStatus,
    CrawlRunType,
)


DYNAMICS_DEFINITION_VERSION = "dashboard-dynamics-v1"
ATTENTION_POLICY_VERSION = "dashboard-attention-v1"
QUALITY_POPULATION_DEFINITION = "current_published_panorama_job_versions"
COMPREHENSIVE_SCORE_SCOPE = "as_of_comprehensive"
CURRENT_RUBRIC_VERSION = "jd_comprehensive_rubric_v3.0"
CURRENT_SCORE_POLICY_VERSION = "jd-overall-policy-v4"
ROLE_GROWTH_DEFINITION_VERSION = "deduplicated_posting_share_v1"
ROLE_GROWTH_MINIMUM_WINDOW_SAMPLE = 30
CLEANING_COVERAGE_DEFINITION_VERSION = "cleaning_coverage_v1"
DUPLICATE_RECORD_DEFINITION_VERSION = "duplicate_record_rate_v1"
DUPLICATE_SEGMENT_DEFINITION_VERSION = "duplicate_segment_rate_v1"
SCHEMA_EVIDENCE_DEFINITION_VERSION = "latest_extraction_schema_evidence_v1"
CROSS_SOURCE_COVERAGE_DEFINITION_VERSION = "cross_source_coverage_v1"
CROSS_SOURCE_AGREEMENT_DEFINITION_VERSION = "cross_source_field_agreement_v1"
REPEAT_EXTRACTION_DEFINITION_VERSION = "repeat_extraction_consistency_v1"


class DashboardValidationError(ValueError):
    """A cross-field dashboard query invariant is invalid."""


class DashboardSourceNotFoundError(LookupError):
    """A requested source does not exist in the current workspace."""


class DashboardTimeBucket(StrEnum):
    HOUR = "hour"
    DAY = "day"
    WEEK = "week"
    MONTH = "month"


class PostingTimeBasis(StrEnum):
    """招聘帖时间轴的两种口径。

    PUBLISHED 只统计站点自己给了发布时间的帖子，是唯一能诚实叫「市场发布节奏」
    的那条；COLLECTED 按我们抓到的时间统计，衡量的是自家调度。两者都直接过滤
    真实存在的列，因此都能走索引，也都不会被 COALESCE 掩盖成一条含义不清的合成轴。
    """

    PUBLISHED = "published"
    COLLECTED = "collected"


class QualityFindingSeverity(StrEnum):
    INFO = "info"
    MINOR = "minor"
    MAJOR = "major"
    CRITICAL = "critical"


class DashboardAttentionKind(StrEnum):
    SOURCE_HEALTH = "source_health"
    DISCOVERY_RUN_FAILURE = "discovery_run_failure"
    IMPORT_REVIEW = "import_review"
    CANDIDATE_FAILURE = "candidate_failure"
    EXTRACTION_FAILURE = "extraction_failure"
    QUALITY_EVALUATION = "quality_evaluation"
    QUALITY_FINDING = "quality_finding"


class DashboardAttentionResourceType(StrEnum):
    DATA_SOURCE = "data_source"
    DISCOVERY_RUN = "discovery_run"
    IMPORT_TASK = "import_task"
    JOB_CANDIDATE = "job_candidate"
    EXTRACTION_RUN = "extraction_run"
    JOB = "job"
    JOB_QUALITY_EVALUATION = "job_quality_evaluation"


class JobQualityDimensionKey(StrEnum):
    DATA_RECORD = "data_record"
    CONTENT_QUALITY = "content_quality"
    EXTRACTION_EVIDENCE = "extraction_evidence"
    TEMPORAL = "temporal"
    CONTENT_INDEPENDENCE = "content_independence"


class DashboardMetricStatus(StrEnum):
    CERTIFIED = "certified"
    BELOW_THRESHOLD = "below_threshold"
    UNAVAILABLE = "unavailable"


class DashboardValidationStatus(StrEnum):
    AVAILABLE = "available"
    UNAVAILABLE = "unavailable"


class RoleGrowthTrend(StrEnum):
    NEW = "new"
    GROWING = "growing"
    STABLE = "stable"
    DECLINING = "declining"


# Compatibility aliases for internal callers created while this read model was
# being assembled. Public API annotations use the canonical names above.
DynamicsBucket = DashboardTimeBucket
AttentionSeverity = QualityFindingSeverity
AttentionKind = DashboardAttentionKind
AttentionResourceType = DashboardAttentionResourceType


RUN_STATUSES = tuple(status.value for status in CrawlRunStatus)
CANDIDATE_STATUSES = tuple(status.value for status in CandidateStatus)
BASE_RUN_TYPES = (
    CrawlRunType.INCREMENTAL.value,
    CrawlRunType.EXTENDED.value,
    CrawlRunType.FULL.value,
    CrawlRunType.REPAIR.value,
)
MAINTENANCE_RUN_TYPES = (
    CrawlRunType.PROBE.value,
    CrawlRunType.REPROFILE.value,
)
BACKLOG_STATUSES = (
    CandidateStatus.DISCOVERED.value,
    CandidateStatus.PENDING_REVIEW.value,
    CandidateStatus.APPROVED.value,
    CandidateStatus.QUEUED.value,
    CandidateStatus.FETCHING.value,
    CandidateStatus.RETRYABLE_FAILED.value,
    CandidateStatus.PERMANENT_FAILED.value,
)
SEVERITIES = tuple(severity.value for severity in AttentionSeverity)
ATTENTION_KINDS = tuple(kind.value for kind in AttentionKind)
SEVERITY_RANK = {
    AttentionSeverity.INFO.value: 0,
    AttentionSeverity.MINOR.value: 1,
    AttentionSeverity.MAJOR.value: 2,
    AttentionSeverity.CRITICAL.value: 3,
}


@dataclass(frozen=True, slots=True)
class SourceSnapshotRow:
    registered_count: int
    crawl_enabled_count: int
    collection_ready_count: int
    latest_discovery_at: datetime | None


@dataclass(frozen=True, slots=True)
class RunAggregateRow:
    bucket_start: datetime
    status: str
    run_count: int
    pages_fetched: int
    items_discovered: int
    known_items: int
    new_candidates: int
    new_jobs_created: int
    failed_items: int


@dataclass(frozen=True, slots=True)
class RecordAggregateRow:
    bucket_start: datetime
    status: str
    record_count: int
    linked_job_count: int


@dataclass(frozen=True, slots=True)
class QualityPopulationRow:
    job_id: str
    job_version_id: str
    job_status: str
    field: str
    level: str
    evaluation_id: str | None
    rubric_version: str | None
    score_policy_version: str | None
    score_status: str | None
    score_as_of: datetime | None
    valid_until: datetime | None
    data_record_score: float | None
    content_quality_score: float | None
    extraction_evidence_score: float | None
    temporal_score: float | None
    content_independence_score: float | None
    jd_overall_score: float | None
    evaluation_result: dict[str, Any] | None
    evaluation_created_at: datetime | None
    temporal_context_available: bool = False
    published_at: datetime | None = None
    collected_at: datetime | None = None
    source_type: str | None = None
    status_observation_id: str | None = None
    observed_status: str | None = None
    status_observed_at: datetime | None = None
    status_confidence: float | None = None


@dataclass(frozen=True, slots=True)
class SourceAttentionRow:
    source_id: str
    status: str
    observed_at: datetime


@dataclass(frozen=True, slots=True)
class RunAttentionRow:
    run_id: str
    source_id: str
    status: str
    observed_at: datetime


@dataclass(frozen=True, slots=True)
class ImportAttentionRow:
    task_id: str
    source_id: str
    run_id: str | None
    review_status: str
    observed_at: datetime
    affected_count: int


@dataclass(frozen=True, slots=True)
class CandidateFailureAttentionRow:
    source_id: str
    run_id: str
    representative_candidate_id: str
    error_fingerprint: str
    observed_at: datetime
    affected_count: int


@dataclass(frozen=True, slots=True)
class ExtractionFailureAttentionRow:
    source_id: str
    error_fingerprint: str
    observed_at: datetime
    affected_count: int


@dataclass(frozen=True, slots=True)
class EvaluationSummaryRow:
    evaluation_type: str
    dataset_id: str
    run_id: str
    model_version: str
    metrics: dict[str, float]
    thresholds: dict[str, float]
    primary_metric: str
    metric_policy_version: str
    sample_count: int
    passed: bool
    finished_at: datetime


@dataclass(frozen=True, slots=True)
class RoleGrowthPopulationRow:
    job_id: str
    job_name: str
    field: str
    level: str
    baseline_count: int
    current_count: int
    support_source_count: int
    support_company_count: int


@dataclass(frozen=True, slots=True)
class RoleGrowthSourceTotalRow:
    source_id: str
    source_name: str
    baseline_total: int
    current_total: int
    published_at_numerator: int
    published_at_denominator: int


@dataclass(frozen=True, slots=True)
class RoleGrowthSourceCellRow:
    source_id: str
    job_id: str
    job_name: str
    field: str
    level: str
    baseline_count: int
    current_count: int


@dataclass(frozen=True, slots=True)
class PostingTrendRow:
    bucket_start: datetime
    source_id: str
    source_name: str
    posting_count: int


@dataclass(frozen=True, slots=True)
class PublishedAtCoverageRow:
    source_id: str
    source_name: str
    published_count: int
    posting_count: int


@dataclass(frozen=True, slots=True)
class CleaningAggregateRow:
    raw_record_count: int
    cleaned_record_count: int
    duplicate_record_count: int
    removed_duplicate_segment_count: int
    retained_segment_count: int
    extraction_attempt_count: int
    valid_extraction_count: int


@dataclass(frozen=True, slots=True)
class CrossSourceValidationRow:
    job_id: str
    source_count: int
    extracted_source_count: int
    distinct_field_count: int


@dataclass(frozen=True, slots=True)
class RatioView:
    value: float | None
    numerator: int
    denominator: int


@dataclass(frozen=True, slots=True)
class DynamicsScopeView:
    from_: datetime
    to: datetime
    bucket: str
    timezone: str
    source_id: str | None
    include_maintenance: bool
    included_run_types: tuple[str, ...]


@dataclass(frozen=True, slots=True)
class SourceSnapshotView:
    registered_count: int
    crawl_enabled_count: int
    collection_ready_count: int
    collection_ready_definition_version: str
    latest_discovery_at: datetime | None


@dataclass(frozen=True, slots=True)
class DynamicsRunsView:
    total: int
    by_status: dict[str, int]
    pages_fetched: int
    items_discovered: int
    known_items: int
    new_candidates: int
    new_jobs_created: int
    failed_items: int
    success_rate: RatioView


@dataclass(frozen=True, slots=True)
class DynamicsRecordsView:
    first_discovered_count: int
    linked_job_count: int
    status_counts: dict[str, int]
    link_rate: RatioView


@dataclass(frozen=True, slots=True)
class DynamicsBacklogView:
    total: int
    status_counts: dict[str, int]


@dataclass(frozen=True, slots=True)
class DynamicsBucketView:
    start: datetime
    end: datetime
    complete: bool
    run_count: int
    succeeded: int
    failed: int
    items_discovered: int
    new_candidates: int
    new_jobs_created: int
    failed_items: int
    first_discovered_count: int


@dataclass(frozen=True, slots=True)
class DynamicsView:
    as_of: datetime
    scope: DynamicsScopeView
    source_snapshot: SourceSnapshotView
    runs: DynamicsRunsView
    records: DynamicsRecordsView
    backlog: DynamicsBacklogView
    buckets: tuple[DynamicsBucketView, ...]


@dataclass(frozen=True, slots=True)
class QualityPopulationView:
    current_job_versions: int
    missing_evaluation: int
    scored: int
    partial: int
    not_assessed: int
    expired: int


@dataclass(frozen=True, slots=True)
class ScoreAggregateView:
    mean: float | None
    sum: float
    denominator: int


@dataclass(frozen=True, slots=True)
class QualityDimensionView:
    key: JobQualityDimensionKey
    mean: float | None
    sum: float
    denominator: int
    population_denominator: int
    finding_count: int
    by_severity: dict[str, int]


@dataclass(frozen=True, slots=True)
class QualitySummaryView:
    as_of: datetime
    rubric_version: str | None
    score_policy_version: str | None
    population_definition: str
    population: QualityPopulationView
    evaluation_coverage: RatioView
    overall_score: ScoreAggregateView
    dimensions: tuple[QualityDimensionView, ...]


@dataclass(frozen=True, slots=True)
class AttentionItemView:
    item_id: str
    kind: str
    rule_code: str
    policy_version: str
    severity: str
    resource_type: str
    resource_id: str
    source_id: str | None
    run_id: str | None
    job_id: str | None
    evaluation_id: str | None
    dimension: str | None
    title: str
    summary: str
    remediation: str | None
    observed_at: datetime | None
    affected_count: int


@dataclass(frozen=True, slots=True)
class AttentionSummaryView:
    total: int
    by_kind: dict[str, int]
    by_severity: dict[str, int]


@dataclass(frozen=True, slots=True)
class AttentionPageView:
    as_of: datetime
    summary: AttentionSummaryView
    items: tuple[AttentionItemView, ...]
    page: int
    page_size: int
    total: int
    has_next: bool


@dataclass(frozen=True, slots=True)
class EvaluationMetricView:
    evaluation_type: str
    status: str
    primary_metric: str
    value: float | None
    numerator: int
    denominator: int
    metrics: dict[str, float]
    thresholds: dict[str, float]
    sample_count: int
    dataset_id: str | None
    run_id: str | None
    model_version: str | None
    metric_policy_version: str | None
    evaluated_at: datetime | None


@dataclass(frozen=True, slots=True)
class EvaluationSummaryView:
    as_of: datetime
    items: tuple[EvaluationMetricView, ...]


@dataclass(frozen=True, slots=True)
class TimeWindowView:
    from_: datetime
    to: datetime


@dataclass(frozen=True, slots=True)
class RoleGrowthItemView:
    job_id: str
    job_name: str
    field: str
    level: str
    baseline_count: int
    current_count: int
    baseline_share: float
    current_share: float
    delta_pp: float
    growth_rate: float | None
    trend: str
    change_p_value: float | None
    change_significant: bool
    support_source_count: int
    support_company_count: int


@dataclass(frozen=True, slots=True)
class RoleGrowthView:
    as_of: datetime
    baseline_window: TimeWindowView
    current_window: TimeWindowView
    baseline_total: int
    current_total: int
    minimum_window_sample: int
    items: tuple[RoleGrowthItemView, ...]
    page: int
    page_size: int
    total: int
    has_next: bool


@dataclass(frozen=True, slots=True)
class RoleGrowthSourceTotalsView:
    source_id: str
    source_name: str
    baseline_total: int
    current_total: int
    published_at_coverage: RatioView


@dataclass(frozen=True, slots=True)
class RoleGrowthSourceCellView:
    source_id: str
    job_id: str
    job_name: str
    field: str
    level: str
    baseline_count: int
    current_count: int
    baseline_share: float
    current_share: float
    delta_pp: float
    growth_rate: float | None
    trend: str
    change_p_value: float | None
    change_significant: bool


@dataclass(frozen=True, slots=True)
class RoleGrowthBySourceView:
    as_of: datetime
    baseline_window: TimeWindowView
    current_window: TimeWindowView
    dedupe_basis: str
    minimum_window_sample: int
    job_limit: int
    total_jobs: int
    truncated: bool
    sources: tuple[RoleGrowthSourceTotalsView, ...]
    cells: tuple[RoleGrowthSourceCellView, ...]


@dataclass(frozen=True, slots=True)
class PostingTrendSourceView:
    source_id: str
    source_name: str
    total: int


@dataclass(frozen=True, slots=True)
class PostingTrendBucketView:
    start: datetime
    end: datetime
    complete: bool
    total: int
    by_source: dict[str, int]


@dataclass(frozen=True, slots=True)
class PostingTrendScopeView:
    from_: datetime
    to: datetime
    bucket: str
    timezone: str
    field: str | None
    level: str | None
    time_basis: str
    dedupe_basis: str


@dataclass(frozen=True, slots=True)
class PostingTrendView:
    as_of: datetime
    scope: PostingTrendScopeView
    sources: tuple[PostingTrendSourceView, ...]
    buckets: tuple[PostingTrendBucketView, ...]
    published_at_coverage: RatioView
    published_at_coverage_by_source: tuple[RoleGrowthSourceTotalsView, ...]


@dataclass(frozen=True, slots=True)
class ValidationMetricView:
    status: str
    value: float | None
    numerator: int
    denominator: int
    definition_version: str
    source_run_id: str | None


@dataclass(frozen=True, slots=True)
class CleaningValidationView:
    as_of: datetime
    window: TimeWindowView
    source_id: str | None
    raw_record_count: int
    cleaning_coverage: ValidationMetricView
    duplicate_record_rate: ValidationMetricView
    duplicate_segment_rate: ValidationMetricView
    schema_evidence_valid_rate: ValidationMetricView
    cross_source_coverage: ValidationMetricView
    cross_source_field_agreement: ValidationMetricView
    repeat_extraction_consistency: ValidationMetricView


@dataclass(frozen=True, slots=True)
class _CalendarBucket:
    key: datetime
    start: datetime
    end: datetime
    boundary_end: datetime


@dataclass(frozen=True, slots=True)
class PreparedDynamicsScope:
    view: DynamicsScopeView
    timezone_info: ZoneInfo
    buckets: tuple[_CalendarBucket, ...]


def prepare_dynamics_scope(
    *,
    from_: datetime,
    to: datetime,
    bucket: DynamicsBucket,
    timezone_name: str,
    source_id: str | None,
    include_maintenance: bool,
) -> PreparedDynamicsScope:
    """Validate and normalize a calendar-bucket query.

    Naive boundaries are interpreted in ``timezone_name``. Aware boundaries are
    converted to that zone before the half-open UTC persistence filter is built.
    """

    try:
        zone = ZoneInfo(timezone_name)
    except (ZoneInfoNotFoundError, ValueError) as error:
        raise DashboardValidationError("timezone 必须是有效的 IANA 时区") from error

    local_from = _as_local(from_, zone)
    local_to = _as_local(to, zone)
    from_utc = local_from.astimezone(UTC)
    to_utc = local_to.astimezone(UTC)
    if to_utc <= from_utc:
        raise DashboardValidationError("to 必须晚于 from")
    wall_clock_span = local_to.replace(tzinfo=None) - local_from.replace(tzinfo=None)
    if wall_clock_span > timedelta(days=366):
        raise DashboardValidationError("动态窗口不能超过 366 天")

    buckets = _calendar_buckets(
        local_from=local_from,
        local_to=local_to,
        bucket=bucket,
    )
    if len(buckets) > 366:
        raise DashboardValidationError("动态窗口不能超过 366 个桶")

    included = BASE_RUN_TYPES + (MAINTENANCE_RUN_TYPES if include_maintenance else ())
    return PreparedDynamicsScope(
        view=DynamicsScopeView(
            from_=from_utc,
            to=to_utc,
            bucket=bucket.value,
            timezone=timezone_name,
            source_id=source_id,
            include_maintenance=include_maintenance,
            included_run_types=included,
        ),
        timezone_info=zone,
        buckets=buckets,
    )


def build_dynamics_view(
    *,
    as_of: datetime,
    prepared: PreparedDynamicsScope,
    source_snapshot: SourceSnapshotRow,
    run_rows: list[RunAggregateRow],
    record_rows: list[RecordAggregateRow],
    backlog_status_counts: dict[str, int],
) -> DynamicsView:
    as_of = _aware_utc(as_of)
    bucket_values: dict[str, dict[str, int]] = {
        _bucket_key(item.key, prepared.timezone_info, prepared.view.bucket): {
            "run_count": 0,
            "succeeded": 0,
            "failed": 0,
            "items_discovered": 0,
            "new_candidates": 0,
            "new_jobs_created": 0,
            "failed_items": 0,
            "first_discovered_count": 0,
        }
        for item in prepared.buckets
    }
    run_status_counts = _zero_counts(RUN_STATUSES)
    record_status_counts = _zero_counts(CANDIDATE_STATUSES)
    run_totals = {
        "total": 0,
        "pages_fetched": 0,
        "items_discovered": 0,
        "known_items": 0,
        "new_candidates": 0,
        "new_jobs_created": 0,
        "failed_items": 0,
    }
    for row in run_rows:
        if row.status not in run_status_counts:
            continue
        run_status_counts[row.status] += row.run_count
        run_totals["total"] += row.run_count
        for name in (
            "pages_fetched",
            "items_discovered",
            "known_items",
            "new_candidates",
            "new_jobs_created",
            "failed_items",
        ):
            run_totals[name] += getattr(row, name)
        key = _bucket_key(
            row.bucket_start, prepared.timezone_info, prepared.view.bucket
        )
        values = bucket_values.get(key)
        if values is None:
            continue
        values["run_count"] += row.run_count
        if row.status == CrawlRunStatus.SUCCEEDED.value:
            values["succeeded"] += row.run_count
        elif row.status == CrawlRunStatus.FAILED.value:
            values["failed"] += row.run_count
        for name in (
            "items_discovered",
            "new_candidates",
            "new_jobs_created",
            "failed_items",
        ):
            values[name] += getattr(row, name)

    first_discovered = 0
    linked_jobs = 0
    for row in record_rows:
        if row.status not in record_status_counts:
            continue
        record_status_counts[row.status] += row.record_count
        first_discovered += row.record_count
        linked_jobs += row.linked_job_count
        key = _bucket_key(
            row.bucket_start, prepared.timezone_info, prepared.view.bucket
        )
        if key in bucket_values:
            bucket_values[key]["first_discovered_count"] += row.record_count

    success_denominator = (
        run_status_counts[CrawlRunStatus.SUCCEEDED.value]
        + run_status_counts[CrawlRunStatus.FAILED.value]
    )
    success_numerator = run_status_counts[CrawlRunStatus.SUCCEEDED.value]
    normalized_backlog = _zero_counts(CANDIDATE_STATUSES)
    for key, value in backlog_status_counts.items():
        if key in normalized_backlog:
            normalized_backlog[key] = value

    return DynamicsView(
        as_of=as_of,
        scope=prepared.view,
        source_snapshot=SourceSnapshotView(
            registered_count=source_snapshot.registered_count,
            crawl_enabled_count=source_snapshot.crawl_enabled_count,
            collection_ready_count=source_snapshot.collection_ready_count,
            collection_ready_definition_version=DYNAMICS_DEFINITION_VERSION,
            latest_discovery_at=source_snapshot.latest_discovery_at,
        ),
        runs=DynamicsRunsView(
            total=run_totals["total"],
            by_status=run_status_counts,
            pages_fetched=run_totals["pages_fetched"],
            items_discovered=run_totals["items_discovered"],
            known_items=run_totals["known_items"],
            new_candidates=run_totals["new_candidates"],
            new_jobs_created=run_totals["new_jobs_created"],
            failed_items=run_totals["failed_items"],
            success_rate=_ratio(success_numerator, success_denominator),
        ),
        records=DynamicsRecordsView(
            first_discovered_count=first_discovered,
            linked_job_count=linked_jobs,
            status_counts=record_status_counts,
            link_rate=_ratio(linked_jobs, first_discovered),
        ),
        backlog=DynamicsBacklogView(
            total=sum(normalized_backlog.values()),
            status_counts=normalized_backlog,
        ),
        buckets=tuple(
            DynamicsBucketView(
                start=item.start.astimezone(UTC),
                end=item.end.astimezone(UTC),
                complete=item.boundary_end.astimezone(UTC) <= as_of,
                **bucket_values[
                    _bucket_key(item.key, prepared.timezone_info, prepared.view.bucket)
                ],
            )
            for item in prepared.buckets
        ),
    )


QUALITY_DIMENSION_FIELDS = (
    ("data_record", "data_record_score", ("A1_", "A2_", "A3_", "A4_", "A5_")),
    (
        "content_quality",
        "content_quality_score",
        ("B1_", "B2_", "B3_", "B4_", "B5_", "B6_", "B7_"),
    ),
    (
        "extraction_evidence",
        "extraction_evidence_score",
        ("C1_", "C2_", "C3_", "C4_", "C5_", "C6_"),
    ),
    ("temporal", "temporal_score", ("D1_", "D2_")),
    ("content_independence", "content_independence_score", ("E_",)),
)


def _recompose_quality_row(
    row: QualityPopulationRow,
    *,
    as_of: datetime,
) -> QualityPopulationRow:
    if row.evaluation_id is None or not row.temporal_context_available:
        return row

    latest_observation = None
    if (
        row.status_observation_id is not None
        and row.observed_status is not None
        and row.status_observed_at is not None
    ):
        latest_observation = StatusObservationInput(
            observation_id=row.status_observation_id,
            observed_status=row.observed_status,
            observed_at=row.status_observed_at,
            confidence=row.status_confidence,
        )
    temporal = evaluate_temporal_quality(
        published_at=row.published_at,
        collected_at=row.collected_at,
        source_type=row.source_type,
        latest_observation=latest_observation,
        score_as_of=as_of,
    )
    metrics = recompose_current_quality_metrics(
        data_record_score=row.data_record_score,
        content_quality_score=row.content_quality_score,
        extraction_evidence_score=row.extraction_evidence_score,
        content_independence_score=row.content_independence_score,
        temporal=temporal,
        score_as_of=as_of,
        # 用行上持久化的策略版本，不是当前版本：老评测按 v2/v3 的必填维度打的分，
        # 拿 v4 重算会把它们判成 partial。行有 evaluation_id 就必然写过这个字段，
        # 兜底只是为了不在 None 上炸。
        score_policy_version=(
            row.score_policy_version or CURRENT_SCORE_POLICY_VERSION
        ),
    )
    findings = [
        finding
        for finding in _findings(row.evaluation_result)
        if not str(finding.get("dimension") or "").startswith(("D1_", "D2_"))
    ]
    findings.extend(
        {
            "dimension": finding.dimension,
            "severity": finding.severity,
        }
        for finding in temporal.findings
    )
    return replace(
        row,
        score_status=metrics.score_status,
        score_as_of=as_of,
        valid_until=metrics.valid_until,
        temporal_score=metrics.temporal_score,
        jd_overall_score=metrics.jd_overall_score,
        evaluation_result={"findings": findings},
    )


def effective_quality_status(row: QualityPopulationRow, as_of: datetime) -> str:
    if row.evaluation_id is None or row.score_status is None:
        return "missing_evaluation"
    if row.valid_until is not None and row.valid_until <= as_of:
        return "expired"
    if row.score_status in {"scored", "partial", "not_assessed", "expired"}:
        return row.score_status
    return "not_assessed"


def build_quality_summary(
    *,
    rows: list[QualityPopulationRow],
    as_of: datetime,
    requested_rubric_version: str | None,
) -> QualitySummaryView:
    as_of = _aware_utc(as_of)
    population_counts = {
        "missing_evaluation": 0,
        "scored": 0,
        "partial": 0,
        "not_assessed": 0,
        "expired": 0,
    }
    overall_values: list[float] = []
    dimension_values: dict[str, list[float]] = {
        key: [] for key, _, _ in QUALITY_DIMENSION_FIELDS
    }
    finding_counts: dict[str, dict[str, int]] = {
        key: _zero_counts(SEVERITIES) for key, _, _ in QUALITY_DIMENSION_FIELDS
    }

    current_rows = [_recompose_quality_row(row, as_of=as_of) for row in rows]
    for row in current_rows:
        status = effective_quality_status(row, as_of)
        population_counts[status] += 1
        eligible = status in {"scored", "partial"}
        if status == "scored" and row.jd_overall_score is not None:
            overall_values.append(float(row.jd_overall_score))
        if not eligible:
            continue
        findings = _findings(row.evaluation_result)
        for key, score_field, prefixes in QUALITY_DIMENSION_FIELDS:
            score = getattr(row, score_field)
            if score is not None:
                dimension_values[key].append(float(score))
            for finding in findings:
                dimension = str(finding.get("dimension") or "")
                severity = str(finding.get("severity") or "")
                if severity in SEVERITIES and dimension.startswith(prefixes):
                    finding_counts[key][severity] += 1

    rubric_versions = sorted(
        {
            row.rubric_version
            for row in current_rows
            if row.rubric_version is not None
        }
    )
    policy_versions = sorted(
        {
            row.score_policy_version
            for row in current_rows
            if row.score_policy_version is not None
        }
    )
    rubric = (
        requested_rubric_version
        or _single_or_mixed(rubric_versions)
        or CURRENT_RUBRIC_VERSION
    )
    current_count = len(current_rows)
    evaluated = current_count - population_counts["missing_evaluation"]

    dimensions = tuple(
        QualityDimensionView(
            key=JobQualityDimensionKey(key),
            mean=_mean(dimension_values[key]),
            sum=_sum(dimension_values[key]),
            denominator=len(dimension_values[key]),
            population_denominator=current_count,
            finding_count=sum(finding_counts[key].values()),
            by_severity=finding_counts[key],
        )
        for key, _, _ in QUALITY_DIMENSION_FIELDS
    )
    return QualitySummaryView(
        as_of=as_of,
        rubric_version=rubric,
        score_policy_version=(
            _single_or_mixed(policy_versions) or CURRENT_SCORE_POLICY_VERSION
        ),
        population_definition=QUALITY_POPULATION_DEFINITION,
        population=QualityPopulationView(
            current_job_versions=current_count,
            **population_counts,
        ),
        evaluation_coverage=_ratio(evaluated, current_count),
        overall_score=ScoreAggregateView(
            mean=_mean(overall_values),
            sum=_sum(overall_values),
            denominator=len(overall_values),
        ),
        dimensions=dimensions,
    )


def build_attention_page(
    *,
    as_of: datetime,
    source_rows: list[SourceAttentionRow],
    run_rows: list[RunAttentionRow],
    import_rows: list[ImportAttentionRow],
    candidate_rows: list[CandidateFailureAttentionRow],
    extraction_rows: list[ExtractionFailureAttentionRow],
    quality_rows: list[QualityPopulationRow],
    source_id: str | None,
    kind: AttentionKind | None,
    min_severity: AttentionSeverity,
    page: int,
    page_size: int,
) -> AttentionPageView:
    as_of = _aware_utc(as_of)
    items: list[AttentionItemView] = []
    for row in source_rows:
        severity_by_status = {
            "degraded": AttentionSeverity.MINOR.value,
            "authorization_required": AttentionSeverity.MAJOR.value,
            "unsupported": AttentionSeverity.MAJOR.value,
        }
        if row.status not in severity_by_status:
            continue
        severity = severity_by_status[row.status]
        rule_code = {
            "degraded": "DATA_SOURCE_DEGRADED",
            "authorization_required": "DATA_SOURCE_AUTHORIZATION_REQUIRED",
            "unsupported": "DATA_SOURCE_UNSUPPORTED",
        }[row.status]
        items.append(
            _attention_item(
                kind=AttentionKind.SOURCE_HEALTH,
                rule_code=rule_code,
                severity=severity,
                resource_type=AttentionResourceType.DATA_SOURCE,
                resource_id=row.source_id,
                source_id=row.source_id,
                observed_at=row.observed_at,
                title="数据源采集能力需要关注",
                summary="数据源当前状态不满足稳定采集条件。",
                remediation="检查数据源授权、适配能力与健康状态。",
            )
        )
    for row in run_rows:
        items.append(
            _attention_item(
                kind=AttentionKind.DISCOVERY_RUN_FAILURE,
                rule_code="LATEST_DISCOVERY_RUN_FAILED",
                severity=AttentionSeverity.MAJOR.value,
                resource_type=AttentionResourceType.DISCOVERY_RUN,
                resource_id=row.run_id,
                source_id=row.source_id,
                run_id=row.run_id,
                observed_at=row.observed_at,
                title="最新采集运行失败",
                summary="该数据源最近一次业务采集运行未成功。",
                remediation="查看采集运行详情并确认数据源配置后重试。",
            )
        )
    for row in import_rows:
        items.append(
            _attention_item(
                kind=AttentionKind.IMPORT_REVIEW,
                rule_code="DISCOVERY_IMPORT_REVIEW_PENDING",
                severity=AttentionSeverity.MINOR.value,
                resource_type=AttentionResourceType.IMPORT_TASK,
                resource_id=row.task_id,
                source_id=row.source_id,
                run_id=row.run_id,
                observed_at=row.observed_at,
                affected_count=max(1, row.affected_count),
                title="采集导入等待审核",
                summary="采集候选已形成导入批次，尚未完成审核。",
                remediation="进入导入审核页确认接受或拒绝的岗位。",
            )
        )
    for row in candidate_rows:
        items.append(
            _attention_item(
                kind=AttentionKind.CANDIDATE_FAILURE,
                rule_code="CANDIDATE_PERMANENTLY_FAILED",
                severity=AttentionSeverity.MAJOR.value,
                resource_type=AttentionResourceType.DISCOVERY_RUN,
                resource_id=row.run_id,
                source_id=row.source_id,
                run_id=row.run_id,
                observed_at=row.observed_at,
                affected_count=row.affected_count,
                identity_extra=row.error_fingerprint,
                title="候选岗位存在永久失败",
                summary="同一采集运行中有候选岗位已达到永久失败状态。",
                remediation="查看采集运行与候选记录，修复可重试的数据源配置。",
            )
        )
    for row in extraction_rows:
        items.append(
            _attention_item(
                kind=AttentionKind.EXTRACTION_FAILURE,
                rule_code="LATEST_EXTRACTION_FAILED",
                severity=AttentionSeverity.MAJOR.value,
                resource_type=AttentionResourceType.DATA_SOURCE,
                resource_id=row.source_id,
                source_id=row.source_id,
                observed_at=row.observed_at,
                affected_count=row.affected_count,
                identity_extra=row.error_fingerprint,
                title="数据源存在当前抽取失败",
                summary="该数据源有一组原始岗位的最近一次抽取运行未成功。",
                remediation="按数据源检查抽取运行的安全错误码与输入完整性后重试。",
            )
        )

    for row in quality_rows:
        status = effective_quality_status(row, as_of)
        if status in {"missing_evaluation", "partial", "not_assessed", "expired"}:
            rule_code, severity, title, summary = {
                "missing_evaluation": (
                    "QUALITY_EVALUATION_MISSING",
                    AttentionSeverity.MINOR.value,
                    "岗位缺少综合质量评估",
                    "当前已发布岗位版本尚无综合质量评估。",
                ),
                "partial": (
                    "QUALITY_EVALUATION_PARTIAL",
                    AttentionSeverity.MINOR.value,
                    "岗位质量评估不完整",
                    "当前综合质量评估缺少一个或多个动态维度。",
                ),
                "not_assessed": (
                    "QUALITY_EVALUATION_NOT_ASSESSED",
                    AttentionSeverity.MAJOR.value,
                    "岗位质量暂不可评估",
                    "当前综合质量评估缺少必要的静态维度。",
                ),
                "expired": (
                    "QUALITY_EVALUATION_EXPIRED",
                    AttentionSeverity.MAJOR.value,
                    "岗位质量评估已过期",
                    "当前综合质量评估已超过有效期。",
                ),
            }[status]
            items.append(
                _attention_item(
                    kind=AttentionKind.QUALITY_EVALUATION,
                    rule_code=rule_code,
                    severity=severity,
                    resource_type=AttentionResourceType.JOB,
                    resource_id=row.job_id,
                    source_id=source_id,
                    job_id=row.job_id,
                    evaluation_id=row.evaluation_id,
                    observed_at=row.score_as_of or row.evaluation_created_at,
                    title=title,
                    summary=summary,
                    remediation="刷新或补齐该岗位版本的综合质量评估。",
                )
            )

        if status not in {"scored", "partial"} or row.evaluation_id is None:
            continue
        for index, finding in enumerate(_findings(row.evaluation_result)):
            severity = str(finding.get("severity") or "")
            if severity not in {
                AttentionSeverity.MAJOR.value,
                AttentionSeverity.CRITICAL.value,
            }:
                continue
            dimension = str(finding.get("dimension") or "") or None
            machine_code = _safe_rule_code(finding.get("machine_reason_code"))
            items.append(
                _attention_item(
                    kind=AttentionKind.QUALITY_FINDING,
                    rule_code=machine_code,
                    severity=severity,
                    resource_type=AttentionResourceType.JOB_QUALITY_EVALUATION,
                    resource_id=row.evaluation_id,
                    source_id=source_id,
                    job_id=row.job_id,
                    evaluation_id=row.evaluation_id,
                    dimension=dimension,
                    observed_at=row.score_as_of or row.evaluation_created_at,
                    identity_extra=str(index),
                    title="岗位质量评估发现高优先级问题",
                    summary=f"质量评估在 {dimension or '未知维度'} 发现{severity}级问题。",
                    remediation="查看岗位质量原因页并按评估规则补齐可验证证据。",
                )
            )

    minimum_rank = SEVERITY_RANK[min_severity.value]
    filtered = [
        item
        for item in items
        if (kind is None or item.kind == kind.value)
        and SEVERITY_RANK[item.severity] >= minimum_rank
    ]
    filtered.sort(
        key=lambda item: (
            -SEVERITY_RANK[item.severity],
            -_timestamp(item.observed_at),
            item.item_id,
        )
    )
    by_kind = _zero_counts(ATTENTION_KINDS)
    by_severity = _zero_counts(SEVERITIES)
    for item in filtered:
        by_kind[item.kind] += 1
        by_severity[item.severity] += 1
    total = len(filtered)
    start = (page - 1) * page_size
    page_items = tuple(filtered[start : start + page_size])
    return AttentionPageView(
        as_of=as_of,
        summary=AttentionSummaryView(
            total=total,
            by_kind=by_kind,
            by_severity=by_severity,
        ),
        items=page_items,
        page=page,
        page_size=page_size,
        total=total,
        has_next=start + len(page_items) < total,
    )


def build_evaluation_summary(
    *,
    rows: list[EvaluationSummaryRow],
    as_of: datetime,
) -> EvaluationSummaryView:
    as_of = _aware_utc(as_of)
    by_type = {row.evaluation_type: row for row in rows}
    items: list[EvaluationMetricView] = []
    for evaluation_type in ("jd_parsing", "resume_extraction", "matching"):
        row = by_type.get(evaluation_type)
        primary_metric = "f1"
        if row is None:
            items.append(
                EvaluationMetricView(
                    evaluation_type=evaluation_type,
                    status=DashboardMetricStatus.UNAVAILABLE.value,
                    primary_metric=primary_metric,
                    value=None,
                    numerator=0,
                    denominator=0,
                    metrics={},
                    thresholds={},
                    sample_count=0,
                    dataset_id=None,
                    run_id=None,
                    model_version=None,
                    metric_policy_version=None,
                    evaluated_at=None,
                )
            )
            continue

        primary_metric = row.primary_metric
        value = row.metrics.get(primary_metric)
        if primary_metric == "f1":
            numerator = int(row.metrics.get("f1_numerator", 0))
            denominator = int(row.metrics.get("f1_denominator", 0))
        elif primary_metric == "accuracy":
            numerator = int(row.metrics.get("exact_cases", 0))
            denominator = int(row.metrics.get("sample_count", row.sample_count))
        else:
            numerator = 0
            denominator = 0
        status = (
            DashboardMetricStatus.CERTIFIED.value
            if row.passed and value is not None
            else DashboardMetricStatus.BELOW_THRESHOLD.value
        )
        if value is None:
            status = DashboardMetricStatus.UNAVAILABLE.value
        items.append(
            EvaluationMetricView(
                evaluation_type=evaluation_type,
                status=status,
                primary_metric=primary_metric,
                value=round(float(value), 6) if value is not None else None,
                numerator=numerator,
                denominator=denominator,
                metrics=dict(row.metrics),
                thresholds=dict(row.thresholds),
                sample_count=row.sample_count,
                dataset_id=row.dataset_id,
                run_id=row.run_id,
                model_version=row.model_version,
                metric_policy_version=row.metric_policy_version,
                evaluated_at=row.finished_at,
            )
        )
    return EvaluationSummaryView(as_of=as_of, items=tuple(items))


def prepare_comparison_windows(
    *,
    from_: datetime,
    to: datetime,
) -> tuple[TimeWindowView, TimeWindowView]:
    current_from = _aware_utc(from_)
    current_to = _aware_utc(to)
    if current_to <= current_from:
        raise DashboardValidationError("to 必须晚于 from")
    duration = current_to - current_from
    if duration > timedelta(days=366):
        raise DashboardValidationError("统计窗口不能超过 366 天")
    return (
        TimeWindowView(from_=current_from - duration, to=current_from),
        TimeWindowView(from_=current_from, to=current_to),
    )


def build_role_growth(
    *,
    rows: list[RoleGrowthPopulationRow],
    as_of: datetime,
    baseline_window: TimeWindowView,
    current_window: TimeWindowView,
    baseline_total: int,
    current_total: int,
    page: int,
    page_size: int,
    minimum_window_sample: int = ROLE_GROWTH_MINIMUM_WINDOW_SAMPLE,
) -> RoleGrowthView:
    items: list[RoleGrowthItemView] = []
    for row in rows:
        baseline_share = row.baseline_count / baseline_total if baseline_total else 0.0
        current_share = row.current_count / current_total if current_total else 0.0
        delta = current_share - baseline_share
        growth_rate = current_share / baseline_share - 1 if baseline_share > 0 else None
        p_value = _two_proportion_p_value(
            baseline_count=row.baseline_count,
            baseline_total=baseline_total,
            current_count=row.current_count,
            current_total=current_total,
            minimum_window_sample=minimum_window_sample,
        )
        significant = p_value is not None and p_value < 0.05
        if baseline_share == 0 and current_share > 0:
            trend = RoleGrowthTrend.NEW.value
        elif not significant or delta == 0:
            trend = RoleGrowthTrend.STABLE.value
        elif delta > 0:
            trend = RoleGrowthTrend.GROWING.value
        else:
            trend = RoleGrowthTrend.DECLINING.value
        items.append(
            RoleGrowthItemView(
                job_id=row.job_id,
                job_name=row.job_name,
                field=row.field,
                level=row.level,
                baseline_count=row.baseline_count,
                current_count=row.current_count,
                baseline_share=round(baseline_share, 6),
                current_share=round(current_share, 6),
                delta_pp=round(delta, 6),
                growth_rate=(
                    round(growth_rate, 6) if growth_rate is not None else None
                ),
                trend=trend,
                change_p_value=(round(p_value, 6) if p_value is not None else None),
                change_significant=significant,
                support_source_count=row.support_source_count,
                support_company_count=row.support_company_count,
            )
        )
    items.sort(key=lambda item: (-item.delta_pp, -item.current_count, item.job_id))
    total = len(items)
    start = (page - 1) * page_size
    selected = tuple(items[start : start + page_size])
    return RoleGrowthView(
        as_of=_aware_utc(as_of),
        baseline_window=baseline_window,
        current_window=current_window,
        baseline_total=baseline_total,
        current_total=current_total,
        minimum_window_sample=minimum_window_sample,
        items=selected,
        page=page,
        page_size=page_size,
        total=total,
        has_next=start + len(selected) < total,
    )


def build_cleaning_validation(
    *,
    aggregate: CleaningAggregateRow,
    cross_source_rows: list[CrossSourceValidationRow],
    evaluation_rows: list[EvaluationSummaryRow],
    as_of: datetime,
    window: TimeWindowView,
    source_id: str | None,
) -> CleaningValidationView:
    cross_source_numerator = sum(
        1 for row in cross_source_rows if row.source_count >= 2
    )
    comparable = [
        row
        for row in cross_source_rows
        if row.source_count >= 2 and row.extracted_source_count >= 2
    ]
    agreement_numerator = sum(1 for row in comparable if row.distinct_field_count == 1)
    repeat_metric = _repeat_extraction_metric(evaluation_rows)
    # 按单一数据源筛选时，population 里每个岗位最多只有一个 source_id，
    # `source_count >= 2` 恒为假。继续按比率上报会得到一个「available 且恒为 0」
    # 的指标，读起来像「一条都没有互证上」——那是筛选条件的产物，不是观测结果。
    # 跨源指标在这个口径下无定义，必须显式标成不可用。
    cross_source_scope_supported = source_id is None
    return CleaningValidationView(
        as_of=_aware_utc(as_of),
        window=window,
        source_id=source_id,
        raw_record_count=aggregate.raw_record_count,
        cleaning_coverage=_validation_ratio(
            aggregate.cleaned_record_count,
            aggregate.raw_record_count,
            CLEANING_COVERAGE_DEFINITION_VERSION,
        ),
        duplicate_record_rate=_validation_ratio(
            aggregate.duplicate_record_count,
            aggregate.cleaned_record_count,
            DUPLICATE_RECORD_DEFINITION_VERSION,
        ),
        duplicate_segment_rate=_validation_ratio(
            aggregate.removed_duplicate_segment_count,
            aggregate.removed_duplicate_segment_count
            + aggregate.retained_segment_count,
            DUPLICATE_SEGMENT_DEFINITION_VERSION,
        ),
        schema_evidence_valid_rate=_validation_ratio(
            aggregate.valid_extraction_count,
            aggregate.extraction_attempt_count,
            SCHEMA_EVIDENCE_DEFINITION_VERSION,
        ),
        cross_source_coverage=_validation_ratio(
            cross_source_numerator,
            len(cross_source_rows),
            CROSS_SOURCE_COVERAGE_DEFINITION_VERSION,
        )
        if cross_source_scope_supported
        else _validation_unavailable(CROSS_SOURCE_COVERAGE_DEFINITION_VERSION),
        cross_source_field_agreement=_validation_ratio(
            agreement_numerator,
            len(comparable),
            CROSS_SOURCE_AGREEMENT_DEFINITION_VERSION,
        )
        if cross_source_scope_supported
        else _validation_unavailable(CROSS_SOURCE_AGREEMENT_DEFINITION_VERSION),
        repeat_extraction_consistency=repeat_metric,
    )


def _attention_item(
    *,
    kind: AttentionKind,
    rule_code: str,
    severity: str,
    resource_type: AttentionResourceType,
    resource_id: str,
    title: str,
    summary: str,
    policy_version: str = ATTENTION_POLICY_VERSION,
    source_id: str | None = None,
    run_id: str | None = None,
    job_id: str | None = None,
    evaluation_id: str | None = None,
    dimension: str | None = None,
    remediation: str | None = None,
    observed_at: datetime | None = None,
    affected_count: int = 1,
    identity_extra: str = "",
) -> AttentionItemView:
    identity = "|".join(
        (kind.value, rule_code, resource_type.value, resource_id, identity_extra)
    )
    return AttentionItemView(
        item_id=f"attn_{sha256(identity.encode('utf-8')).hexdigest()[:24]}",
        kind=kind.value,
        rule_code=rule_code,
        policy_version=policy_version,
        severity=severity,
        resource_type=resource_type.value,
        resource_id=resource_id,
        source_id=source_id,
        run_id=run_id,
        job_id=job_id,
        evaluation_id=evaluation_id,
        dimension=dimension,
        title=title,
        summary=summary,
        remediation=remediation,
        observed_at=observed_at,
        affected_count=affected_count,
    )


POSTING_TREND_DEDUPE_BASIS = "per_source_posting"
ROLE_GROWTH_BY_SOURCE_DEDUPE_BASIS = "per_source_posting"
ROLE_GROWTH_BY_SOURCE_DEFAULT_JOB_LIMIT = 10
ROLE_GROWTH_BY_SOURCE_MAX_JOB_LIMIT = 50


def build_role_growth_by_source(
    *,
    source_rows: list[RoleGrowthSourceTotalRow],
    cell_rows: list[RoleGrowthSourceCellRow],
    as_of: datetime,
    baseline_window: TimeWindowView,
    current_window: TimeWindowView,
    job_limit: int,
    minimum_window_sample: int = ROLE_GROWTH_MINIMUM_WINDOW_SAMPLE,
) -> RoleGrowthBySourceView:
    """按来源的份额变化。

    份额的分母是**该来源自己**在同一窗口内的帖数，不是全体来源的合计。这是唯一
    能让跨来源比较成立的做法：各来源的抓取覆盖天差地别，用同一个全局分母的话，
    这张表读出来的只是「谁被我们抓得多」。

    岗位数按跨来源合计的份额变化排序后截断到 ``job_limit``：不做分页，是因为这张
    表要被读成一个透视（岗位 × 来源），把某个岗位的一部分来源分到下一页去，读者
    没有任何办法把它拼回来。截断了就把 ``truncated`` 摆出来。
    """

    totals_by_source = {row.source_id: row for row in source_rows}

    # 排序键：各来源份额变化的合计。等权相加而不是按帖数加权——加权等于让抓得最
    # 多的那个站决定排序，正是这个接口要避免的偏差。
    overall_delta: dict[str, float] = {}
    job_names: dict[str, str] = {}
    for cell in cell_rows:
        totals = totals_by_source.get(cell.source_id)
        if totals is None:
            continue
        baseline_share = (
            cell.baseline_count / totals.baseline_total if totals.baseline_total else 0.0
        )
        current_share = (
            cell.current_count / totals.current_total if totals.current_total else 0.0
        )
        overall_delta[cell.job_id] = overall_delta.get(cell.job_id, 0.0) + (
            current_share - baseline_share
        )
        job_names.setdefault(cell.job_id, cell.job_name)

    ranked_jobs = sorted(
        overall_delta,
        key=lambda job_id: (-overall_delta[job_id], job_names.get(job_id, ""), job_id),
    )
    selected = set(ranked_jobs[:job_limit])

    cells: list[RoleGrowthSourceCellView] = []
    for cell in cell_rows:
        if cell.job_id not in selected:
            continue
        totals = totals_by_source.get(cell.source_id)
        if totals is None:
            continue
        baseline_share = (
            cell.baseline_count / totals.baseline_total if totals.baseline_total else 0.0
        )
        current_share = (
            cell.current_count / totals.current_total if totals.current_total else 0.0
        )
        delta = current_share - baseline_share
        growth_rate = current_share / baseline_share - 1 if baseline_share > 0 else None
        p_value = _two_proportion_p_value(
            baseline_count=cell.baseline_count,
            baseline_total=totals.baseline_total,
            current_count=cell.current_count,
            current_total=totals.current_total,
            minimum_window_sample=minimum_window_sample,
        )
        significant = p_value is not None and p_value < 0.05
        if baseline_share == 0 and current_share > 0:
            trend = RoleGrowthTrend.NEW.value
        elif not significant or delta == 0:
            trend = RoleGrowthTrend.STABLE.value
        elif delta > 0:
            trend = RoleGrowthTrend.GROWING.value
        else:
            trend = RoleGrowthTrend.DECLINING.value
        cells.append(
            RoleGrowthSourceCellView(
                source_id=cell.source_id,
                job_id=cell.job_id,
                job_name=cell.job_name,
                field=cell.field,
                level=cell.level,
                baseline_count=cell.baseline_count,
                current_count=cell.current_count,
                baseline_share=round(baseline_share, 6),
                current_share=round(current_share, 6),
                delta_pp=round(delta, 6),
                growth_rate=(round(growth_rate, 6) if growth_rate is not None else None),
                trend=trend,
                change_p_value=(round(p_value, 6) if p_value is not None else None),
                change_significant=significant,
            )
        )
    cells.sort(key=lambda cell: (cell.job_id, cell.source_id))

    sources = tuple(
        RoleGrowthSourceTotalsView(
            source_id=row.source_id,
            source_name=row.source_name,
            baseline_total=row.baseline_total,
            current_total=row.current_total,
            published_at_coverage=_ratio(
                row.published_at_numerator,
                row.published_at_denominator,
            ),
        )
        for row in sorted(source_rows, key=lambda row: row.source_id)
    )

    return RoleGrowthBySourceView(
        as_of=_aware_utc(as_of),
        baseline_window=baseline_window,
        current_window=current_window,
        dedupe_basis=ROLE_GROWTH_BY_SOURCE_DEDUPE_BASIS,
        minimum_window_sample=minimum_window_sample,
        job_limit=job_limit,
        total_jobs=len(ranked_jobs),
        truncated=len(ranked_jobs) > job_limit,
        sources=sources,
        cells=tuple(cells),
    )


def build_posting_trend(
    *,
    rows: list[PostingTrendRow],
    coverage_rows: list[PublishedAtCoverageRow],
    as_of: datetime,
    prepared: PreparedDynamicsScope,
    field: str | None,
    level: str | None,
    published_only: bool,
) -> PostingTrendView:
    """招聘帖按时间桶与来源计数。

    ``published_only`` 决定时间轴到底在说什么，所以它被原样写进 ``scope``：
    ``published`` 是站点发布节奏（只统计给了发布时间的帖子），``collected``
    是我们的采集节奏。两者不做「有就用、没有就回落」的合成——那种合成量在覆盖率
    变化时会自己动，读者无法分辨是市场变了还是我们的抓取变了。

    分桶边界直接复用 dynamics 那套日历分桶，连夏令时的处理都是同一份代码。
    """

    counts: dict[str, dict[str, int]] = {}
    source_totals: dict[str, int] = {}
    source_names: dict[str, str] = {}
    for row in rows:
        key = _bucket_key(
            row.bucket_start, prepared.timezone_info, prepared.view.bucket
        )
        source_names[row.source_id] = row.source_name
        source_totals[row.source_id] = (
            source_totals.get(row.source_id, 0) + row.posting_count
        )
        bucket_counts = counts.setdefault(key, {})
        bucket_counts[row.source_id] = (
            bucket_counts.get(row.source_id, 0) + row.posting_count
        )

    bucket_views: list[PostingTrendBucketView] = []
    for item in prepared.buckets:
        key = _bucket_key(item.key, prepared.timezone_info, prepared.view.bucket)
        by_source = counts.get(key, {})
        bucket_views.append(
            PostingTrendBucketView(
                start=item.start.astimezone(UTC),
                end=item.end.astimezone(UTC),
                complete=item.boundary_end.astimezone(UTC) <= as_of,
                total=sum(by_source.values()),
                by_source=dict(sorted(by_source.items())),
            )
        )

    published_numerator = sum(row.published_count for row in coverage_rows)
    published_denominator = sum(row.posting_count for row in coverage_rows)

    return PostingTrendView(
        as_of=_aware_utc(as_of),
        scope=PostingTrendScopeView(
            from_=prepared.view.from_,
            to=prepared.view.to,
            bucket=prepared.view.bucket,
            timezone=prepared.view.timezone,
            field=field,
            level=level,
            time_basis="published" if published_only else "collected",
            dedupe_basis=POSTING_TREND_DEDUPE_BASIS,
        ),
        sources=tuple(
            PostingTrendSourceView(
                source_id=source_id,
                source_name=source_names.get(source_id, source_id),
                total=total,
            )
            for source_id, total in sorted(source_totals.items())
        ),
        buckets=tuple(bucket_views),
        published_at_coverage=_ratio(published_numerator, published_denominator),
        published_at_coverage_by_source=tuple(
            RoleGrowthSourceTotalsView(
                source_id=row.source_id,
                source_name=row.source_name,
                baseline_total=0,
                current_total=row.posting_count,
                published_at_coverage=_ratio(row.published_count, row.posting_count),
            )
            for row in sorted(coverage_rows, key=lambda row: row.source_id)
        ),
    )


def _two_proportion_p_value(
    *,
    baseline_count: int,
    baseline_total: int,
    current_count: int,
    current_total: int,
    minimum_window_sample: int,
) -> float | None:
    if (
        baseline_total < minimum_window_sample
        or current_total < minimum_window_sample
        or baseline_total == 0
        or current_total == 0
    ):
        return None
    baseline_share = baseline_count / baseline_total
    current_share = current_count / current_total
    pooled = (baseline_count + current_count) / (baseline_total + current_total)
    variance = pooled * (1 - pooled) * (1 / baseline_total + 1 / current_total)
    if variance == 0:
        return 1.0 if baseline_share == current_share else 0.0
    z_score = (current_share - baseline_share) / math.sqrt(variance)
    return math.erfc(abs(z_score) / math.sqrt(2))


def _validation_unavailable(definition_version: str) -> ValidationMetricView:
    """A metric that is undefined under the requested scope, not merely empty."""

    return ValidationMetricView(
        status=DashboardValidationStatus.UNAVAILABLE.value,
        value=None,
        numerator=0,
        denominator=0,
        definition_version=definition_version,
        source_run_id=None,
    )


def _validation_ratio(
    numerator: int,
    denominator: int,
    definition_version: str,
    *,
    source_run_id: str | None = None,
) -> ValidationMetricView:
    return ValidationMetricView(
        status=(
            DashboardValidationStatus.AVAILABLE.value
            if denominator > 0
            else DashboardValidationStatus.UNAVAILABLE.value
        ),
        value=round(numerator / denominator, 6) if denominator else None,
        numerator=numerator,
        denominator=denominator,
        definition_version=definition_version,
        source_run_id=source_run_id,
    )


def _repeat_extraction_metric(
    rows: list[EvaluationSummaryRow],
) -> ValidationMetricView:
    row = next(
        (item for item in rows if item.evaluation_type == "jd_parsing"),
        None,
    )
    if row is None:
        return _validation_ratio(0, 0, REPEAT_EXTRACTION_DEFINITION_VERSION)
    numerator = int(row.metrics.get("repeat_extraction_consistency_numerator", 0))
    denominator = int(row.metrics.get("repeat_extraction_consistency_denominator", 0))
    return _validation_ratio(
        numerator,
        denominator,
        REPEAT_EXTRACTION_DEFINITION_VERSION,
        source_run_id=row.run_id if denominator else None,
    )


def _as_local(value: datetime, zone: ZoneInfo) -> datetime:
    if value.tzinfo is None or value.utcoffset() is None:
        return value.replace(tzinfo=zone)
    return value.astimezone(zone)


def _aware_utc(value: datetime) -> datetime:
    if value.tzinfo is None or value.utcoffset() is None:
        raise DashboardValidationError("as_of 必须包含时区")
    return value.astimezone(UTC)


def _calendar_buckets(
    *,
    local_from: datetime,
    local_to: datetime,
    bucket: DynamicsBucket,
) -> tuple[_CalendarBucket, ...]:
    from_utc = local_from.astimezone(UTC)
    to_utc = local_to.astimezone(UTC)
    if bucket is DynamicsBucket.HOUR:
        cursor_utc = _floor_local(local_from, bucket).astimezone(UTC)
        items: list[_CalendarBucket] = []
        while cursor_utc < to_utc:
            next_cursor_utc = cursor_utc + timedelta(hours=1)
            start = max(cursor_utc, from_utc)
            end = min(next_cursor_utc, to_utc)
            if start < end:
                items.append(
                    _CalendarBucket(
                        key=cursor_utc.astimezone(local_from.tzinfo),
                        start=start,
                        end=end,
                        boundary_end=next_cursor_utc.astimezone(local_from.tzinfo),
                    )
                )
            cursor_utc = next_cursor_utc
            if len(items) > 366:
                break
        return tuple(items)

    cursor = _floor_local(local_from, bucket)
    items: list[_CalendarBucket] = []
    while cursor.astimezone(UTC) < to_utc:
        next_cursor = _advance_local(cursor, bucket)
        # Datetimes sharing the same ZoneInfo compare by wall time, which loses
        # fold ordering during the repeated hour at the end of DST. Clip in UTC
        # while retaining local natural boundaries for bucket identity.
        start = max(cursor.astimezone(UTC), from_utc)
        end = min(next_cursor.astimezone(UTC), to_utc)
        if start < end:
            items.append(
                _CalendarBucket(
                    key=cursor,
                    start=start,
                    end=end,
                    boundary_end=next_cursor,
                )
            )
        cursor = next_cursor
        if len(items) > 366:
            break
    return tuple(items)


def _floor_local(value: datetime, bucket: DynamicsBucket) -> datetime:
    if bucket is DynamicsBucket.HOUR:
        return value.replace(minute=0, second=0, microsecond=0)
    day = value.replace(hour=0, minute=0, second=0, microsecond=0)
    if bucket is DynamicsBucket.DAY:
        return day
    if bucket is DynamicsBucket.WEEK:
        return day - timedelta(days=day.weekday())
    return day.replace(day=1)


def _advance_local(value: datetime, bucket: DynamicsBucket) -> datetime:
    if bucket is DynamicsBucket.HOUR:
        return (value.astimezone(UTC) + timedelta(hours=1)).astimezone(value.tzinfo)
    if bucket is DynamicsBucket.DAY:
        return value + timedelta(days=1)
    if bucket is DynamicsBucket.WEEK:
        return value + timedelta(days=7)
    if value.month == 12:
        return value.replace(year=value.year + 1, month=1, day=1)
    return value.replace(month=value.month + 1, day=1)


def _bucket_key(value: datetime, zone: ZoneInfo, bucket: str) -> str:
    local = (
        value.replace(tzinfo=zone) if value.tzinfo is None else value.astimezone(zone)
    )
    return _floor_local(local, DynamicsBucket(bucket)).isoformat()


def _ratio(numerator: int, denominator: int) -> RatioView:
    return RatioView(
        value=(round(numerator / denominator, 6) if denominator else None),
        numerator=numerator,
        denominator=denominator,
    )


def _zero_counts(values: tuple[str, ...]) -> dict[str, int]:
    return dict.fromkeys(values, 0)


def _findings(result: dict[str, Any] | None) -> list[dict[str, Any]]:
    if not isinstance(result, dict):
        return []
    findings = result.get("findings")
    if isinstance(findings, list):
        return [finding for finding in findings if isinstance(finding, dict)]

    dimensions = result.get("finding_dimensions")
    severities = result.get("finding_severities")
    if not isinstance(dimensions, list) or not isinstance(severities, list):
        return []
    return [
        {"dimension": dimension, "severity": severity}
        for dimension, severity in zip(dimensions, severities, strict=False)
        if isinstance(dimension, str) and isinstance(severity, str)
    ]


def _single_or_mixed(values: list[str]) -> str | None:
    if not values:
        return None
    return values[0] if len(values) == 1 else "mixed"


def _mean(values: list[float]) -> float | None:
    return round(sum(values) / len(values), 4) if values else None


def _sum(values: list[float]) -> float:
    return round(sum(values), 4)


def _safe_rule_code(value: object) -> str:
    if isinstance(value, str):
        normalized = value.strip().upper()
        if (
            normalized
            and len(normalized) <= 100
            and all(character.isalnum() or character == "_" for character in normalized)
        ):
            return normalized
    return "QUALITY_MAJOR_FINDING"


def _timestamp(value: datetime | None) -> float:
    if value is None:
        return float("-inf")
    if value.tzinfo is None or value.utcoffset() is None:
        value = value.replace(tzinfo=UTC)
    return value.timestamp()


__all__ = [
    "ATTENTION_KINDS",
    "ATTENTION_POLICY_VERSION",
    "BACKLOG_STATUSES",
    "BASE_RUN_TYPES",
    "CANDIDATE_STATUSES",
    "COMPREHENSIVE_SCORE_SCOPE",
    "CLEANING_COVERAGE_DEFINITION_VERSION",
    "CROSS_SOURCE_AGREEMENT_DEFINITION_VERSION",
    "CROSS_SOURCE_COVERAGE_DEFINITION_VERSION",
    "CURRENT_RUBRIC_VERSION",
    "CURRENT_SCORE_POLICY_VERSION",
    "DYNAMICS_DEFINITION_VERSION",
    "DUPLICATE_RECORD_DEFINITION_VERSION",
    "DUPLICATE_SEGMENT_DEFINITION_VERSION",
    "MAINTENANCE_RUN_TYPES",
    "QUALITY_POPULATION_DEFINITION",
    "QUALITY_DIMENSION_FIELDS",
    "REPEAT_EXTRACTION_DEFINITION_VERSION",
    "ROLE_GROWTH_DEFINITION_VERSION",
    "ROLE_GROWTH_MINIMUM_WINDOW_SAMPLE",
    "RUN_STATUSES",
    "SEVERITIES",
    "AttentionItemView",
    "AttentionKind",
    "AttentionPageView",
    "AttentionResourceType",
    "AttentionSeverity",
    "CleaningAggregateRow",
    "CleaningValidationView",
    "CrossSourceValidationRow",
    "DashboardAttentionKind",
    "DashboardAttentionResourceType",
    "DashboardMetricStatus",
    "DashboardTimeBucket",
    "DashboardValidationStatus",
    "CandidateFailureAttentionRow",
    "DashboardSourceNotFoundError",
    "DashboardValidationError",
    "DynamicsBucket",
    "DynamicsView",
    "EvaluationMetricView",
    "EvaluationSummaryRow",
    "EvaluationSummaryView",
    "ExtractionFailureAttentionRow",
    "ImportAttentionRow",
    "JobQualityDimensionKey",
    "PreparedDynamicsScope",
    "QualityPopulationRow",
    "QualityFindingSeverity",
    "QualitySummaryView",
    "RecordAggregateRow",
    "RunAggregateRow",
    "RunAttentionRow",
    "RoleGrowthItemView",
    "RoleGrowthPopulationRow",
    "RoleGrowthTrend",
    "RoleGrowthView",
    "SourceAttentionRow",
    "SourceSnapshotRow",
    "TimeWindowView",
    "ValidationMetricView",
    "build_attention_page",
    "build_cleaning_validation",
    "build_dynamics_view",
    "build_evaluation_summary",
    "build_quality_summary",
    "build_role_growth",
    "effective_quality_status",
    "prepare_dynamics_scope",
    "prepare_comparison_windows",
]
