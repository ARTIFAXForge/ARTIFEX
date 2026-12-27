from __future__ import annotations

from copy import deepcopy
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from hashlib import sha256
import json
from typing import Any, Sequence
from uuid import uuid4

from sqlalchemy import (
    and_,
    case,
    false,
    func,
    literal,
    or_,
    select,
    true,
    update,
)
from sqlalchemy.dialects.mysql import insert as mysql_insert
from sqlalchemy.dialects.postgresql import insert as postgres_insert
from sqlalchemy.ext.asyncio import AsyncSession

from artifex.core.retry import capped_exponential_backoff
from artifex.models.data_source import DataSource, DataSourceStatus
from artifex.models.import_task import (
    ImportItemStatus,
    ImportReviewStatus,
    ImportTask,
    ImportTaskItem,
    ImportTaskOrigin,
    TaskStatus,
)
from artifex.models.job import Job, JobVersion, JobVersionSource
from artifex.models.raw_job_posting import RawJobPosting
from artifex.models.source_discovery import (
    CandidateStatus,
    CrawlProfile,
    CrawlProfileStatus,
    CrawlRun,
    CrawlRunStatus,
    CrawlRunType,
    CrawlTriggerType,
    DataSourceEndpoint,
    DiscoveryCheckpoint,
    EndpointStatus,
    JobCandidate,
    JobDiscoveryOccurrence,
    JobLocator,
    JobSourceBinding,
    LocatorStatus,
    LocatorType,
)
from artifex.storage.postgres.job_status import (
    DiscoveryListingObservation,
    JobStatusRepository,
)
from artifex.storage.postgres.workspace_scope import SKIP_WORKSPACE_SCOPE
from artifex.storage.postgres.sql_dialect import is_mysql, mysql_null_ordering


@dataclass(frozen=True, slots=True)
class EndpointInput:
    endpoint_id: str
    name: str
    url: str
    endpoint_type: str
    fetch_mode: str
    scope_json: dict[str, Any]
    priority: int
    enabled: bool


@dataclass(frozen=True, slots=True)
class EndpointRecord:
    endpoint_id: str
    source_id: str
    name: str
    url: str
    endpoint_type: str
    fetch_mode: str
    scope_json: dict[str, Any]
    priority: int
    enabled: bool
    endpoint_status: str


@dataclass(frozen=True, slots=True)
class CheckpointRecord:
    endpoint_id: str
    profile_id: str
    checkpoint_type: str
    checkpoint_json: dict[str, Any]
    last_successful_run_id: str | None
    last_full_scan_at: datetime | None


@dataclass(frozen=True, slots=True)
class CrawlRunRecord:
    run_id: str
    source_id: str
    endpoint_id: str | None
    profile_id: str | None
    run_type: str
    trigger_type: str
    status: str
    reason: str | None
    pages_fetched: int
    items_discovered: int
    known_items: int
    new_candidates: int
    new_jobs_created: int
    locator_updates: int
    failed_items: int
    error_summary: str | None
    stats_json: dict[str, Any]
    candidate_status_counts: dict[str, int]
    candidate_processing_complete: bool
    started_at: datetime | None
    finished_at: datetime | None
    created_at: datetime
    updated_at: datetime


@dataclass(frozen=True, slots=True)
class DiscoveredJobPreview:
    title: str
    location: str | None


@dataclass(frozen=True, slots=True)
class DiscoveryRunRecord:
    """Business-facing summary of one real岗位发现运行。"""

    run_id: str
    source_name: str
    run_type: str
    trigger_type: str
    status: str
    reason: str | None
    pages_fetched: int
    items_discovered: int
    known_items: int
    new_jobs: int
    imported_jobs: int
    locator_updates: int
    failed_items: int
    error_summary: str | None
    duration_ms: int | None
    input_tokens: int
    output_tokens: int
    total_tokens: int
    token_usage_available: bool
    new_job_previews: tuple[DiscoveredJobPreview, ...]
    started_at: datetime | None
    finished_at: datetime | None
    created_at: datetime
    updated_at: datetime


@dataclass(frozen=True, slots=True)
class CrawlRunClaim:
    run_id: str
    workspace_id: str
    source_id: str
    run_type: str
    worker_id: str
    attempt_count: int
    reclaimed: bool


@dataclass(frozen=True, slots=True)
class DiscoveryRunContext:
    run_id: str
    workspace_id: str
    source_id: str
    run_type: str
    requested_endpoint_ids: tuple[str, ...] | None
    allowed_domains: tuple[str, ...]
    crawl_interval_seconds: int
    active_profile_id: str | None
    profile_json: dict[str, Any] | None
    endpoints: tuple[EndpointRecord, ...]
    checkpoints: tuple[CheckpointRecord, ...]


@dataclass(frozen=True, slots=True)
class ObservedCandidate:
    source_job_key: str
    identity_kind: str
    external_job_id: str | None
    detail_url: str | None
    canonical_url: str | None
    api_resource_url: str | None
    title: str | None
    location: str | None
    date_posted: datetime | None
    description: str | None
    listing_url: str
    page_no: int
    cursor_token: str | None
    item_index: int
    scope_json: dict[str, Any]
    page_param: str | None = None
    cursor_param: str | None = None


@dataclass(frozen=True, slots=True)
class PagePersistenceResult:
    known_count: int
    new_candidate_ids: tuple[str, ...]
    locator_updates: int
    boundary_observed: bool
    active_status_count: int = 0


@dataclass(frozen=True, slots=True)
class CandidateClaim:
    candidate_id: str
    workspace_id: str
    source_id: str
    endpoint_id: str
    crawl_run_id: str
    source_job_key: str
    identity_kind: str
    external_job_id: str | None
    detail_url: str | None
    title: str | None
    location: str | None
    date_posted: datetime | None
    discovery_context_json: dict[str, Any]
    allowed_domains: tuple[str, ...]
    source_name: str
    profile_json: dict[str, Any] | None
    previous_status: str
    import_task_id: str | None
    worker_id: str
    attempt_count: int
    listing_observed_at: datetime | None = None


@dataclass(frozen=True, slots=True)
class CandidateImportOutcome:
    status: str
    job_id: str | None = None
    error_code: str | None = None
    error_message: str | None = None


@dataclass(frozen=True, slots=True)
class DiscoveryImportReviewOutcome:
    task_id: str
    import_task_id: str | None
    status: str
    review_status: str
    selected_count: int
    rejected_count: int
    pending_count: int
    reviewed_at: datetime
    reviewed_by_actor_id: str


@dataclass(frozen=True, slots=True)
class DiscoveryRecord:
    candidate_id: str
    source_id: str
    discovery_run_id: str
    import_task_id: str | None
    job_id: str | None
    job_number: str | None
    job_title: str
    source_name: str
    location: str | None
    source_url: str | None
    status: str
    date_posted: datetime | None
    first_discovered_at: datetime
    updated_at: datetime
    error_message: str | None


@dataclass(frozen=True, slots=True)
class LocatorRecord:
    locator_id: str
    locator_type: str
    locator_json: dict[str, Any]
    priority: int
    health_score: float
    locator_status: str
    profile_id: str | None
    last_success_at: datetime | None
    last_failure_at: datetime | None
    consecutive_failures: int


@dataclass(frozen=True, slots=True)
class BindingLocatorContext:
    workspace_id: str
    binding_id: str
    job_id: str
    source_id: str
    source_job_key: str
    external_job_id: str | None
    job_title: str
    allowed_domains: tuple[str, ...]
    source_status: str
    active_profile_id: str | None
    locators: tuple[LocatorRecord, ...]


class DiscoveryImportReviewConflictError(RuntimeError):
    pass


class DiscoveryImportSelectionError(ValueError):
    pass


class SourceDiscoveryRepository:
    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def get_source(
        self, source_id: str, *, for_update: bool = False
    ) -> DataSource | None:
        statement = select(DataSource).where(DataSource.source_id == source_id)
        if for_update:
            statement = statement.with_for_update()
        return await self._session.scalar(statement)

    def add_endpoints(
        self,
        *,
        workspace_id: str,
        source_id: str,
        endpoints: Sequence[EndpointInput],
    ) -> None:
        self._session.add_all(
            [
                DataSourceEndpoint(
                    workspace_id=workspace_id,
                    endpoint_id=item.endpoint_id,
                    source_id=source_id,
                    name=item.name,
                    url=item.url,
                    endpoint_type=item.endpoint_type,
                    fetch_mode=item.fetch_mode,
                    scope_json=deepcopy(item.scope_json),
                    priority=item.priority,
                    enabled=item.enabled,
                    endpoint_status=(
                        EndpointStatus.PENDING.value
                        if item.enabled
                        else EndpointStatus.DISABLED.value
                    ),
                )
                for item in endpoints
            ]
        )

    async def list_endpoints(self, source_id: str) -> tuple[EndpointRecord, ...]:
        rows = await self._session.scalars(
            select(DataSourceEndpoint)
            .where(DataSourceEndpoint.source_id == source_id)
            .order_by(
                DataSourceEndpoint.priority.asc(),
                DataSourceEndpoint.endpoint_id.asc(),
            )
        )
        return tuple(_endpoint_record(row) for row in rows.all())

    async def list_endpoint_models_for_update(
        self,
        source_id: str,
    ) -> tuple[DataSourceEndpoint, ...]:
        rows = await self._session.scalars(
            select(DataSourceEndpoint)
            .where(DataSourceEndpoint.source_id == source_id)
            .order_by(
                DataSourceEndpoint.priority.asc(),
                DataSourceEndpoint.endpoint_id.asc(),
            )
            .with_for_update()
        )
        return tuple(rows.all())

    async def list_endpoints_for_sources(
        self,
        source_ids: Sequence[str],
    ) -> dict[str, tuple[EndpointRecord, ...]]:
        if not source_ids:
            return {}
        rows = (
            await self._session.scalars(
                select(DataSourceEndpoint)
                .where(DataSourceEndpoint.source_id.in_(tuple(source_ids)))
                .order_by(
                    DataSourceEndpoint.source_id.asc(),
                    DataSourceEndpoint.priority.asc(),
                    DataSourceEndpoint.endpoint_id.asc(),
                )
            )
        ).all()
        grouped: dict[str, list[EndpointRecord]] = {
            source_id: [] for source_id in source_ids
        }
        for row in rows:
            grouped.setdefault(row.source_id, []).append(_endpoint_record(row))
        return {source_id: tuple(endpoints) for source_id, endpoints in grouped.items()}

    async def create_run(
        self,
        *,
        workspace_id: str,
        source_id: str,
        run_type: CrawlRunType | str,
        trigger_type: CrawlTriggerType | str,
        endpoint_ids: Sequence[str] | None = None,
        reason: str | None = None,
        dedupe_key: str | None = None,
        profile_id: str | None = None,
    ) -> CrawlRun:
        normalized_endpoint_ids = (
            list(dict.fromkeys(endpoint_ids)) if endpoint_ids is not None else None
        )
        run = CrawlRun(
            workspace_id=workspace_id,
            run_id=f"crawl_{uuid4().hex}",
            source_id=source_id,
            profile_id=profile_id,
            run_type=str(run_type),
            trigger_type=str(trigger_type),
            status=CrawlRunStatus.PENDING.value,
            requested_endpoint_ids=normalized_endpoint_ids,
            reason=reason,
            dedupe_key=dedupe_key,
            stats_json={},
        )
        self._session.add(run)
        await self._session.flush()
        return run

    async def suspend_source_work(
        self,
        source_id: str,
        *,
        now: datetime,
    ) -> tuple[int, int]:
        """Cancel discovery-only work while leaving manual imports untouched."""

        runs = list(
            (
                await self._session.scalars(
                    select(CrawlRun)
                    .where(
                        CrawlRun.source_id == source_id,
                        CrawlRun.status.in_(
                            (
                                CrawlRunStatus.PENDING.value,
                                CrawlRunStatus.RUNNING.value,
                            )
                        ),
                    )
                    .with_for_update()
                )
            ).all()
        )
        for run in runs:
            run.status = CrawlRunStatus.CANCELLED.value
            run.finished_at = now
            run.error_summary = "data_source_archived"
            run.locked_by = None
            run.locked_until = None
            run.updated_at = now

        candidates = list(
            (
                await self._session.scalars(
                    select(JobCandidate)
                    .where(
                        JobCandidate.source_id == source_id,
                        JobCandidate.candidate_status.in_(
                            (
                                CandidateStatus.DISCOVERED.value,
                                CandidateStatus.PENDING_REVIEW.value,
                                CandidateStatus.APPROVED.value,
                                CandidateStatus.QUEUED.value,
                                CandidateStatus.FETCHING.value,
                                CandidateStatus.RETRYABLE_FAILED.value,
                            )
                        ),
                    )
                    .with_for_update()
                )
            ).all()
        )
        for candidate in candidates:
            candidate.candidate_status = CandidateStatus.PERMANENT_FAILED.value
            candidate.next_retry_at = None
            candidate.last_error = "data_source_archived"
            candidate.locked_by = None
            candidate.locked_until = None
            candidate.updated_at = now
        review_tasks = list(
            (
                await self._session.scalars(
                    select(ImportTask)
                    .where(
                        ImportTask.source_id == source_id,
                        ImportTask.origin == ImportTaskOrigin.DISCOVERY.value,
                        ImportTask.status.in_(
                            (TaskStatus.PENDING.value, TaskStatus.RUNNING.value)
                        ),
                    )
                    .with_for_update()
                )
            ).all()
        )
        for task in review_tasks:
            task.status = TaskStatus.CANCELLED.value
            task.review_status = ImportReviewStatus.REJECTED.value
            task.progress = Decimal("1")
            task.message = "数据源已归档，岗位发现待确认任务已取消"
            task.finished_at = now
            task.locked_by = None
            task.locked_until = None
            task.updated_at = now
        if review_tasks:
            review_items = list(
                (
                    await self._session.scalars(
                        select(ImportTaskItem)
                        .where(
                            ImportTaskItem.task_id.in_(
                                [task.task_id for task in review_tasks]
                            ),
                            ImportTaskItem.status.in_(
                                (
                                    ImportItemStatus.PENDING_REVIEW.value,
                                    ImportItemStatus.ACCEPTED.value,
                                    ImportItemStatus.PROCESSING.value,
                                )
                            ),
                        )
                        .with_for_update()
                    )
                ).all()
            )
            for item in review_items:
                item.status = ImportItemStatus.REJECTED.value
                item.error_code = "DATA_SOURCE_ARCHIVED"
                item.error_message = "数据源已归档，岗位未导入"
                item.locked_by = None
                item.locked_until = None
                item.finished_at = now
                item.updated_at = now
        return len(runs), len(candidates)

    async def get_run(self, run_id: str) -> CrawlRunRecord | None:
        run = await self._session.scalar(
            select(CrawlRun).where(CrawlRun.run_id == run_id)
        )
        if run is None:
            return None
        status_counts = _empty_candidate_status_counts()
        rows = await self._session.execute(
            select(
                JobCandidate.candidate_status,
                func.count(JobCandidate.candidate_id),
            )
            .where(JobCandidate.crawl_run_id == run_id)
            .group_by(JobCandidate.candidate_status)
        )
        for candidate_status, count in rows:
            status_counts[str(candidate_status)] = int(count)
        return _run_record(
            run,
            candidate_status_counts=status_counts,
            candidate_processing_complete=_candidate_processing_complete(
                run.status,
                status_counts,
            ),
        )

    async def list_runs(
        self,
        *,
        page: int,
        page_size: int,
        source_id: str | None,
        status: str | None,
        run_type: str | None,
        trigger_type: str | None,
        created_from: datetime | None,
        created_to: datetime | None,
    ) -> tuple[list[CrawlRunRecord], int]:
        filters = []
        if source_id is not None:
            filters.append(CrawlRun.source_id == source_id)
        if status is not None:
            filters.append(CrawlRun.status == status)
        if run_type is not None:
            filters.append(CrawlRun.run_type == run_type)
        if trigger_type is not None:
            filters.append(CrawlRun.trigger_type == trigger_type)
        if created_from is not None:
            filters.append(CrawlRun.created_at >= created_from)
        if created_to is not None:
            filters.append(CrawlRun.created_at < created_to)

        total = await self._session.scalar(
            select(func.count()).select_from(CrawlRun).where(*filters)
        )
        runs = list(
            (
                await self._session.scalars(
                    select(CrawlRun)
                    .where(*filters)
                    .order_by(CrawlRun.created_at.desc(), CrawlRun.run_id.desc())
                    .offset((page - 1) * page_size)
                    .limit(page_size)
                )
            ).all()
        )
        if not runs:
            return [], int(total or 0)

        status_counts_by_run = {
            run.run_id: _empty_candidate_status_counts() for run in runs
        }
        rows = await self._session.execute(
            select(
                JobCandidate.crawl_run_id,
                JobCandidate.candidate_status,
                func.count(JobCandidate.candidate_id),
            )
            .where(JobCandidate.crawl_run_id.in_(tuple(status_counts_by_run)))
            .group_by(
                JobCandidate.crawl_run_id,
                JobCandidate.candidate_status,
            )
        )
        for run_id, candidate_status, count in rows:
            status_counts_by_run[str(run_id)][str(candidate_status)] = int(count)

        return (
            [
                _run_record(
                    run,
                    candidate_status_counts=status_counts_by_run[run.run_id],
                    candidate_processing_complete=_candidate_processing_complete(
                        run.status,
                        status_counts_by_run[run.run_id],
                    ),
                )
                for run in runs
            ],
            int(total or 0),
        )

    async def list_discovery_runs(
        self,
        *,
        page: int,
        page_size: int,
        status: str | None,
        source_id: str | None,
        run_type: str | None,
        trigger_type: str | None,
        keyword: str | None,
        created_from: datetime | None,
        created_to: datetime | None,
    ) -> tuple[list[DiscoveryRunRecord], int]:
        """List one business record for each actual岗位发现运行.

        Probe and profile-maintenance runs intentionally stay out of this
        list.  They prepare a source; they are not a岗位发现 event.
        """
        discovery_run_types = (
            CrawlRunType.INCREMENTAL.value,
            CrawlRunType.EXTENDED.value,
            CrawlRunType.FULL.value,
        )
        filters = [CrawlRun.run_type.in_(discovery_run_types)]
        if status is not None:
            filters.append(CrawlRun.status == status)
        if source_id is not None:
            filters.append(CrawlRun.source_id == source_id)
        if run_type is not None:
            filters.append(CrawlRun.run_type == run_type)
        if trigger_type is not None:
            filters.append(CrawlRun.trigger_type == trigger_type)
        if keyword is not None:
            pattern = f"%{keyword}%"
            filters.append(
                or_(
                    DataSource.name.ilike(pattern),
                    CrawlRun.reason.ilike(pattern),
                )
            )
        if created_from is not None:
            filters.append(CrawlRun.created_at >= created_from)
        if created_to is not None:
            filters.append(CrawlRun.created_at < created_to)

        count_statement = (
            select(func.count())
            .select_from(CrawlRun)
            .join(DataSource, DataSource.source_id == CrawlRun.source_id)
        )
        total = await self._session.scalar(count_statement.where(*filters))

        rows = (
            await self._session.execute(
                select(CrawlRun, DataSource.name.label("source_name"))
                .join(DataSource, DataSource.source_id == CrawlRun.source_id)
                .where(*filters)
                .order_by(CrawlRun.created_at.desc(), CrawlRun.run_id.desc())
                .offset((page - 1) * page_size)
                .limit(page_size)
            )
        ).all()
        run_ids = [run.run_id for run, _source_name in rows]
        previews_by_run: dict[str, list[DiscoveredJobPreview]] = {
            run_id: [] for run_id in run_ids
        }
        if run_ids:
            ranked_previews = (
                select(
                    JobCandidate.crawl_run_id.label("crawl_run_id"),
                    JobCandidate.observed_title.label("observed_title"),
                    JobCandidate.observed_location.label("observed_location"),
                    func.row_number()
                    .over(
                        partition_by=JobCandidate.crawl_run_id,
                        order_by=(
                            JobCandidate.first_discovered_at.asc(),
                            JobCandidate.candidate_id.asc(),
                        ),
                    )
                    .label("preview_rank"),
                )
                .where(JobCandidate.crawl_run_id.in_(run_ids))
                .subquery()
            )
            preview_rows = (
                await self._session.execute(
                    select(
                        ranked_previews.c.crawl_run_id,
                        ranked_previews.c.observed_title,
                        ranked_previews.c.observed_location,
                    )
                    .where(ranked_previews.c.preview_rank <= 5)
                    .order_by(
                        ranked_previews.c.crawl_run_id,
                        ranked_previews.c.preview_rank,
                    )
                )
            ).all()
            for run_id, title, location in preview_rows:
                previews_by_run.setdefault(run_id, []).append(
                    DiscoveredJobPreview(
                        title=title or "未命名岗位",
                        location=location,
                    )
                )

        now = datetime.now(UTC)
        return (
            [
                _discovery_run_record(
                    run,
                    source_name=source_name,
                    new_job_previews=previews_by_run.get(run.run_id, []),
                    now=now,
                )
                for run, source_name in rows
            ],
            int(total or 0),
        )

    async def list_discovery_records(
        self,
        *,
        page: int,
        page_size: int,
        status: str | None,
        source_id: str | None,
        discovery_run_id: str | None,
        keyword: str | None,
        first_discovered_from: datetime | None,
        first_discovered_to: datetime | None,
    ) -> tuple[list[DiscoveryRecord], int]:
        """List unique jobs found by source discovery without exposing locator IDs."""
        filters = []
        if status is not None:
            filters.append(JobCandidate.candidate_status == status)
        if source_id is not None:
            filters.append(JobCandidate.source_id == source_id)
        if discovery_run_id is not None:
            filters.append(JobCandidate.crawl_run_id == discovery_run_id)
        if keyword is not None:
            pattern = f"%{keyword}%"
            filters.append(
                or_(
                    JobCandidate.observed_title.ilike(pattern),
                    JobCandidate.observed_location.ilike(pattern),
                    DataSource.name.ilike(pattern),
                    Job.job_number.ilike(pattern),
                )
            )
        if first_discovered_from is not None:
            filters.append(
                JobCandidate.first_discovered_at >= first_discovered_from
            )
        if first_discovered_to is not None:
            filters.append(JobCandidate.first_discovered_at < first_discovered_to)

        def joined(statement):
            return (
                statement.join(
                    DataSource,
                    DataSource.source_id == JobCandidate.source_id,
                )
                .outerjoin(
                    JobSourceBinding,
                    and_(
                        JobSourceBinding.source_id == JobCandidate.source_id,
                        JobSourceBinding.source_job_key == JobCandidate.source_job_key,
                    ),
                )
                .outerjoin(Job, Job.job_id == JobSourceBinding.job_id)
            )

        total = await self._session.scalar(
            joined(select(func.count()).select_from(JobCandidate)).where(*filters)
        )
        rows = (
            await self._session.execute(
                joined(
                    select(
                        JobCandidate.candidate_id,
                        JobCandidate.source_id,
                        JobCandidate.crawl_run_id.label("discovery_run_id"),
                        JobCandidate.import_task_id,
                        Job.job_id,
                        Job.job_number,
                        func.coalesce(
                            JobCandidate.observed_title,
                            literal("未命名岗位"),
                        ).label("job_title"),
                        DataSource.name.label("source_name"),
                        JobCandidate.observed_location.label("location"),
                        JobCandidate.observed_detail_url.label("source_url"),
                        JobCandidate.candidate_status.label("status"),
                        JobCandidate.observed_date_posted.label("date_posted"),
                        JobCandidate.first_discovered_at,
                        JobCandidate.updated_at,
                        JobCandidate.last_error.label("error_message"),
                    )
                )
                .where(*filters)
                .order_by(
                    JobCandidate.first_discovered_at.desc(),
                    JobCandidate.candidate_id.desc(),
                )
                .offset((page - 1) * page_size)
                .limit(page_size)
            )
        ).all()
        return (
            [
                DiscoveryRecord(
                    candidate_id=row.candidate_id,
                    source_id=row.source_id,
                    discovery_run_id=row.discovery_run_id,
                    import_task_id=row.import_task_id,
                    job_id=row.job_id,
                    job_number=row.job_number,
                    job_title=row.job_title,
                    source_name=row.source_name,
                    location=row.location,
                    source_url=row.source_url,
                    status=row.status,
                    date_posted=row.date_posted,
                    first_discovered_at=row.first_discovered_at,
                    updated_at=row.updated_at,
                    error_message=row.error_message,
                )
                for row in rows
            ],
            int(total or 0),
        )

    async def schedule_due_runs(
        self,
        *,
        now: datetime,
        limit: int = 50,
        full_scan_interval: timedelta = timedelta(days=1),
    ) -> int:
        if full_scan_interval <= timedelta(0):
            raise ValueError("full_scan_interval 必须为正数")
        last_full_runs = (
            select(
                CrawlRun.workspace_id.label("workspace_id"),
                CrawlRun.source_id.label("source_id"),
                CrawlRun.profile_id.label("profile_id"),
                func.max(CrawlRun.created_at).label("last_full_attempt_at"),
            )
            .where(CrawlRun.run_type == CrawlRunType.FULL.value)
            .group_by(
                CrawlRun.workspace_id,
                CrawlRun.source_id,
                CrawlRun.profile_id,
            )
            .subquery()
        )
        full_scan_cutoff = now - full_scan_interval
        rows = (
            await self._session.execute(
                select(DataSource, last_full_runs.c.last_full_attempt_at)
                .outerjoin(
                    last_full_runs,
                    and_(
                        last_full_runs.c.workspace_id == DataSource.workspace_id,
                        last_full_runs.c.source_id == DataSource.source_id,
                        last_full_runs.c.profile_id == DataSource.active_profile_id,
                    ),
                )
                .where(
                    DataSource.crawl_enabled.is_(True),
                    DataSource.status.in_(
                        (
                            DataSourceStatus.ACTIVE.value,
                            DataSourceStatus.DEGRADED.value,
                        )
                    ),
                    DataSource.active_profile_id.is_not(None),
                    or_(
                        DataSource.next_discovery_at.is_(None),
                        DataSource.next_discovery_at <= now,
                        last_full_runs.c.last_full_attempt_at.is_(None),
                        last_full_runs.c.last_full_attempt_at <= full_scan_cutoff,
                    ),
                )
                .order_by(
                    *(
                        (
                            *mysql_null_ordering(
                                last_full_runs.c.last_full_attempt_at,
                                descending=True,
                            ),
                            *mysql_null_ordering(
                                DataSource.next_discovery_at,
                                descending=True,
                            ),
                            DataSource.source_id.asc(),
                        )
                        if is_mysql(self._session)
                        else (
                            last_full_runs.c.last_full_attempt_at.asc().nullsfirst(),
                            DataSource.next_discovery_at.asc().nullsfirst(),
                            DataSource.source_id.asc(),
                        )
                    )
                )
                .with_for_update(of=DataSource, skip_locked=True)
                .limit(limit)
            )
        ).all()
        run_values: list[dict[str, object]] = []
        for source, last_full_attempt_at in rows:
            full_scan_due = (
                last_full_attempt_at is None or last_full_attempt_at <= full_scan_cutoff
            )
            incremental_due = (
                source.next_discovery_at is None or source.next_discovery_at <= now
            )
            run_type = CrawlRunType.FULL if full_scan_due else CrawlRunType.INCREMENTAL
            profile_id = source.active_profile_id
            scheduled_for = now if full_scan_due else source.next_discovery_at or now
            dedupe_key = (
                f"{_scheduled_run_dedupe_key(source.source_id, scheduled_for)}:"
                f"{run_type.value}:{profile_id}"
            )
            run_values.append(
                {
                    "workspace_id": source.workspace_id,
                    "run_id": f"crawl_{uuid4().hex}",
                    "source_id": source.source_id,
                    "profile_id": profile_id,
                    "run_type": run_type.value,
                    "trigger_type": CrawlTriggerType.SCHEDULED.value,
                    "status": CrawlRunStatus.PENDING.value,
                    "requested_endpoint_ids": None,
                    "reason": (
                        "scheduled_full_reconciliation"
                        if full_scan_due
                        else "scheduled_interval"
                    ),
                    "dedupe_key": dedupe_key,
                    "stats_json": {},
                }
            )
            if incremental_due:
                source.next_discovery_at = now + timedelta(
                    seconds=source.crawl_interval_seconds
                )
        if run_values:
            if is_mysql(self._session):
                await self._session.execute(
                    mysql_insert(CrawlRun).prefix_with("IGNORE").values(run_values)
                )
            else:
                await self._session.execute(
                    postgres_insert(CrawlRun)
                    .values(run_values)
                    .on_conflict_do_nothing(constraint="uq_crawl_runs_dedupe_key")
                )
        return len(rows)

    async def package_discovered_candidates(
        self,
        *,
        now: datetime,
    ) -> tuple[str, ...]:
        """Append terminal candidates to the source's single pending review task."""

        candidate_exists = (
            select(JobCandidate.candidate_id)
            .where(
                JobCandidate.workspace_id == CrawlRun.workspace_id,
                JobCandidate.source_id == CrawlRun.source_id,
                JobCandidate.crawl_run_id == CrawlRun.run_id,
                JobCandidate.import_task_id.is_(None),
                JobCandidate.candidate_status.in_(
                    (
                        CandidateStatus.DISCOVERED.value,
                        CandidateStatus.RETRYABLE_FAILED.value,
                    )
                ),
            )
            .exists()
        )
        run = await self._session.scalar(
            select(CrawlRun)
            .where(
                CrawlRun.status.in_(
                    (
                        CrawlRunStatus.SUCCEEDED.value,
                        CrawlRunStatus.FAILED.value,
                        CrawlRunStatus.CANCELLED.value,
                    )
                ),
                candidate_exists,
            )
            .order_by(
                CrawlRun.workspace_id.asc(),
                CrawlRun.source_id.asc(),
                CrawlRun.created_at.asc(),
                CrawlRun.run_id.asc(),
            )
            .with_for_update(of=CrawlRun, skip_locked=True)
            .limit(1)
        )
        if run is None:
            return ()

        # The source row is the aggregation mutex.  Different sources still
        # package concurrently, while runs for one source cannot create
        # duplicate pending tasks or split candidates between tasks.
        source_id = await self._session.scalar(
            select(DataSource.source_id)
            .where(
                DataSource.workspace_id == run.workspace_id,
                DataSource.source_id == run.source_id,
            )
            .with_for_update(of=DataSource)
        )
        if source_id is None:
            return ()

        terminal_statuses = (
            CrawlRunStatus.SUCCEEDED.value,
            CrawlRunStatus.FAILED.value,
            CrawlRunStatus.CANCELLED.value,
        )
        eligible_statuses = (
            CandidateStatus.DISCOVERED.value,
            CandidateStatus.RETRYABLE_FAILED.value,
        )

        eligible_candidates = (
            select(
                JobCandidate.workspace_id,
                JobCandidate.candidate_id,
                JobCandidate.source_job_key,
            )
            .join(CrawlRun, CrawlRun.run_id == JobCandidate.crawl_run_id)
            .where(
                JobCandidate.workspace_id == run.workspace_id,
                JobCandidate.source_id == run.source_id,
                JobCandidate.import_task_id.is_(None),
                JobCandidate.candidate_status.in_(eligible_statuses),
                CrawlRun.workspace_id == run.workspace_id,
                CrawlRun.source_id == run.source_id,
                CrawlRun.status.in_(terminal_statuses),
            )
        )
        has_eligible_candidates = await self._session.scalar(
            eligible_candidates.with_only_columns(literal(1)).limit(1)
        )
        if has_eligible_candidates is None:
            return ()

        task = await self._session.scalar(
            select(ImportTask)
            .where(
                ImportTask.workspace_id == run.workspace_id,
                ImportTask.source_id == run.source_id,
                ImportTask.origin == ImportTaskOrigin.DISCOVERY.value,
                ImportTask.review_status == ImportReviewStatus.PENDING.value,
                ImportTask.deleted_at.is_(None),
            )
            .with_for_update(of=ImportTask)
        )
        if task is None:
            task = ImportTask(
                workspace_id=run.workspace_id,
                task_id=f"task_import_{uuid4().hex}",
                source_id=run.source_id,
                status=TaskStatus.PENDING.value,
                origin=ImportTaskOrigin.DISCOVERY.value,
                review_status=ImportReviewStatus.PENDING.value,
                discovery_run_id=run.run_id,
                discovery_run_count=1,
                accepted_count=0,
                rejected_count=0,
                processed_count=0,
                failed_count=0,
                progress=Decimal("0"),
                message="岗位发现结果正在汇总，等待人工确认",
            )
            self._session.add(task)
            await self._session.flush()

        task_id = task.task_id
        previous_count = int(
            await self._session.scalar(
                select(func.count(ImportTaskItem.item_id)).where(
                    ImportTaskItem.task_id == task_id
                )
            )
            or 0
        )
        item_source = eligible_candidates.with_only_columns(
            JobCandidate.workspace_id,
            literal(task_id),
            JobCandidate.candidate_id,
            JobCandidate.source_job_key,
            literal(ImportItemStatus.PENDING_REVIEW.value),
        )
        if is_mysql(self._session):
            item_statement = (
                mysql_insert(ImportTaskItem)
                .prefix_with("IGNORE")
                .from_select(
                    (
                        "workspace_id",
                        "task_id",
                        "candidate_id",
                        "external_id",
                        "status",
                    ),
                    item_source,
                )
            )
        else:
            item_statement = (
                postgres_insert(ImportTaskItem)
                .from_select(
                    (
                        "workspace_id",
                        "task_id",
                        "candidate_id",
                        "external_id",
                        "status",
                    ),
                    item_source,
                )
                .on_conflict_do_nothing(constraint="uq_import_task_items_candidate")
            )
        await self._session.execute(
            item_statement.execution_options(**{SKIP_WORKSPACE_SCOPE: True})
        )
        task_candidate_ids = select(ImportTaskItem.candidate_id).where(
            ImportTaskItem.task_id == task_id,
            ImportTaskItem.candidate_id.is_not(None),
        )
        await self._session.execute(
            update(JobCandidate)
            .where(
                JobCandidate.workspace_id == run.workspace_id,
                JobCandidate.source_id == run.source_id,
                JobCandidate.import_task_id.is_(None),
                JobCandidate.candidate_status.in_(eligible_statuses),
                JobCandidate.candidate_id.in_(task_candidate_ids),
            )
            .values(
                import_task_id=task_id,
                candidate_status=CandidateStatus.PENDING_REVIEW.value,
                attempt_count=0,
                next_retry_at=None,
                locked_by=None,
                locked_until=None,
                updated_at=now,
            )
            .execution_options(synchronize_session=False)
        )

        aggregate = (
            await self._session.execute(
                select(
                    func.count(ImportTaskItem.item_id),
                    func.count(func.distinct(JobCandidate.crawl_run_id)),
                    func.min(JobCandidate.crawl_run_id),
                )
                .join(
                    JobCandidate,
                    JobCandidate.candidate_id == ImportTaskItem.candidate_id,
                )
                .where(ImportTaskItem.task_id == task_id)
            )
        ).one()
        total_count = int(aggregate[0] or 0)
        run_count = int(aggregate[1] or 0)
        representative_run_id = str(aggregate[2]) if aggregate[2] is not None else None
        if total_count <= previous_count or run_count == 0:
            return ()

        task.discovery_run_count = run_count
        task.discovery_run_id = representative_run_id if run_count == 1 else None
        task.status = TaskStatus.PENDING.value
        task.progress = Decimal("0")
        task.finished_at = None
        task.locked_by = None
        task.locked_until = None
        task.message = (
            f"该数据源共汇总 {total_count} 条岗位发现结果（{run_count} 次运行），"
            "等待人工确认；默认导入 0 条"
        )
        task.updated_at = now
        await self._session.flush()
        return (task_id,)

    async def review_candidate_import_task(
        self,
        *,
        task_id: str,
        approve: bool,
        select_all: bool = False,
        selected_item_ids: Sequence[int],
        actor_id: str,
        now: datetime,
    ) -> DiscoveryImportReviewOutcome | None:
        task = await self._session.scalar(
            select(ImportTask)
            .where(
                ImportTask.task_id == task_id,
                ImportTask.deleted_at.is_(None),
            )
            .with_for_update()
        )
        if task is None:
            return None
        recoverable_premature_completion = (
            task.origin == ImportTaskOrigin.DISCOVERY.value
            and task.review_status == ImportReviewStatus.PENDING.value
            and task.status == TaskStatus.SUCCEEDED.value
            and task.accepted_count == 0
            and task.rejected_count == 0
            and task.processed_count == 0
            and task.failed_count == 0
            and task.reviewed_at is None
            and task.reviewed_by_actor_id is None
        )
        if (
            task.origin != ImportTaskOrigin.DISCOVERY.value
            or task.review_status != ImportReviewStatus.PENDING.value
            or (
                task.status != TaskStatus.PENDING.value
                and not recoverable_premature_completion
            )
        ):
            raise DiscoveryImportReviewConflictError(
                "只有等待人工确认的岗位发现任务可以提交决定"
            )

        counts = (
            await self._session.execute(
                select(
                    func.count(ImportTaskItem.item_id),
                    (
                        func.coalesce(
                            func.sum(
                                case(
                                    (
                                        and_(
                                            ImportTaskItem.status
                                            == ImportItemStatus.PENDING_REVIEW.value,
                                            JobCandidate.candidate_status
                                            == CandidateStatus.PENDING_REVIEW.value,
                                        ),
                                        1,
                                    ),
                                    else_=0,
                                )
                            ),
                            0,
                        )
                        if is_mysql(self._session)
                        else func.count(ImportTaskItem.item_id).filter(
                            and_(
                                ImportTaskItem.status
                                == ImportItemStatus.PENDING_REVIEW.value,
                                JobCandidate.candidate_status
                                == CandidateStatus.PENDING_REVIEW.value,
                            )
                        )
                    ),
                )
                .join(
                    JobCandidate,
                    JobCandidate.candidate_id == ImportTaskItem.candidate_id,
                )
                .where(ImportTaskItem.task_id == task_id)
            )
        ).one()
        total_count = int(counts[0] or 0)
        reviewable_count = int(counts[1] or 0)
        if total_count == 0:
            raise DiscoveryImportReviewConflictError("岗位发现任务没有可审核条目")
        if reviewable_count != total_count:
            raise DiscoveryImportReviewConflictError(
                "岗位发现任务的条目状态已变化，请刷新后重试"
            )

        selected = set(selected_item_ids)
        if len(selected) != len(selected_item_ids):
            raise DiscoveryImportSelectionError("选择中包含重复或不属于该任务的条目")
        if select_all and (not approve or selected):
            raise DiscoveryImportSelectionError("全部导入不能同时指定岗位或用于放弃操作")
        if approve and not select_all and not selected:
            raise DiscoveryImportSelectionError("确认导入时至少选择一个岗位")
        if not approve and selected:
            raise DiscoveryImportSelectionError("放弃整批时不能同时选择岗位")
        if selected:
            selected_count = int(
                await self._session.scalar(
                    select(func.count(ImportTaskItem.item_id)).where(
                        ImportTaskItem.task_id == task_id,
                        ImportTaskItem.item_id.in_(selected),
                    )
                )
                or 0
            )
            if selected_count != len(selected):
                raise DiscoveryImportSelectionError(
                    "选择中包含重复或不属于该任务的条目"
                )
        else:
            selected_count = total_count if select_all else 0

        if recoverable_premature_completion:
            task.status = TaskStatus.PENDING.value
            task.progress = Decimal("0")
            task.finished_at = None
            task.locked_by = None
            task.locked_until = None

        selected_condition = (
            true()
            if select_all
            else (
                ImportTaskItem.item_id.in_(selected)
                if selected
                else false()
            )
        )
        pending_count = total_count - selected_count if approve else 0
        import_task_id: str | None = None

        if approve and pending_count:
            selected_aggregate = (
                await self._session.execute(
                    select(
                        func.count(ImportTaskItem.item_id),
                        func.count(func.distinct(JobCandidate.crawl_run_id)),
                        func.min(JobCandidate.crawl_run_id),
                    )
                    .join(
                        JobCandidate,
                        JobCandidate.candidate_id == ImportTaskItem.candidate_id,
                    )
                    .where(
                        ImportTaskItem.task_id == task_id,
                        selected_condition,
                    )
                )
            ).one()
            selected_run_count = int(selected_aggregate[1] or 0)
            selected_run_id = (
                str(selected_aggregate[2])
                if selected_aggregate[2] is not None
                else None
            )
            if (
                int(selected_aggregate[0] or 0) != selected_count
                or selected_run_count == 0
            ):
                raise DiscoveryImportReviewConflictError(
                    "岗位发现任务的条目状态已变化，请刷新后重试"
                )

            import_task_id = f"task_import_{uuid4().hex}"
            selected_task = ImportTask(
                workspace_id=task.workspace_id,
                task_id=import_task_id,
                source_id=task.source_id,
                status=TaskStatus.PENDING.value,
                origin=ImportTaskOrigin.DISCOVERY.value,
                review_status=ImportReviewStatus.PREPARING.value,
                discovery_run_id=(
                    selected_run_id if selected_run_count == 1 else None
                ),
                discovery_run_count=selected_run_count,
                reviewed_by_actor_id=actor_id,
                reviewed_at=now,
                accepted_count=selected_count,
                rejected_count=0,
                processed_count=0,
                failed_count=0,
                progress=Decimal("0"),
                message=(
                    f"人工已选择 {selected_count} 条岗位，正在准备详情与导入数据"
                ),
                updated_at=now,
            )
            self._session.add(selected_task)
            await self._session.flush()

        selected_candidate_ids = select(ImportTaskItem.candidate_id).where(
            ImportTaskItem.task_id == task_id,
            selected_condition,
            ImportTaskItem.candidate_id.is_not(None),
        )
        if selected_count:
            await self._session.execute(
                update(JobCandidate)
                .where(JobCandidate.candidate_id.in_(selected_candidate_ids))
                .values(
                    import_task_id=import_task_id or task_id,
                    candidate_status=CandidateStatus.APPROVED.value,
                    attempt_count=0,
                    next_retry_at=None,
                    last_error=None,
                    updated_at=now,
                )
                .execution_options(synchronize_session=False)
            )

        if import_task_id is not None:
            await self._session.execute(
                update(ImportTaskItem)
                .where(
                    ImportTaskItem.task_id == task_id,
                    selected_condition,
                )
                .values(task_id=import_task_id, updated_at=now)
                .execution_options(synchronize_session=False)
            )
            remaining_aggregate = (
                await self._session.execute(
                    select(
                        func.count(ImportTaskItem.item_id),
                        func.count(func.distinct(JobCandidate.crawl_run_id)),
                        func.min(JobCandidate.crawl_run_id),
                    )
                    .join(
                        JobCandidate,
                        JobCandidate.candidate_id == ImportTaskItem.candidate_id,
                    )
                    .where(ImportTaskItem.task_id == task_id)
                )
            ).one()
            remaining_total = int(remaining_aggregate[0] or 0)
            remaining_run_count = int(remaining_aggregate[1] or 0)
            remaining_run_id = (
                str(remaining_aggregate[2])
                if remaining_aggregate[2] is not None
                else None
            )
            if remaining_total != pending_count or remaining_run_count == 0:
                raise DiscoveryImportReviewConflictError(
                    "岗位发现任务的条目状态已变化，请刷新后重试"
                )
            task.discovery_run_count = remaining_run_count
            task.discovery_run_id = (
                remaining_run_id if remaining_run_count == 1 else None
            )
            task.accepted_count = 0
            task.rejected_count = 0
            task.reviewed_by_actor_id = None
            task.reviewed_at = None
            task.message = (
                f"已提交 {selected_count} 条岗位导入；剩余 {pending_count} 条"
                f"（{remaining_run_count} 次发现）继续待人工确认"
            )
            task.updated_at = now
            return DiscoveryImportReviewOutcome(
                task_id=task.task_id,
                import_task_id=import_task_id,
                status=task.status,
                review_status=task.review_status,
                selected_count=selected_count,
                rejected_count=0,
                pending_count=pending_count,
                reviewed_at=now,
                reviewed_by_actor_id=actor_id,
            )

        rejected_count = total_count if not approve else 0
        if rejected_count:
            rejected_candidate_ids = select(ImportTaskItem.candidate_id).where(
                ImportTaskItem.task_id == task_id,
                ImportTaskItem.candidate_id.is_not(None),
            )
            await self._session.execute(
                update(JobCandidate)
                .where(JobCandidate.candidate_id.in_(rejected_candidate_ids))
                .values(
                    candidate_status=CandidateStatus.DISMISSED.value,
                    next_retry_at=None,
                    last_error="人工明确选择不导入该岗位",
                    updated_at=now,
                )
                .execution_options(synchronize_session=False)
            )
            await self._session.execute(
                update(ImportTaskItem)
                .where(ImportTaskItem.task_id == task_id)
                .values(
                    status=ImportItemStatus.REJECTED.value,
                    error_code="MANUAL_REJECTED",
                    error_message="人工明确选择不导入该岗位",
                    updated_at=now,
                )
                .execution_options(synchronize_session=False)
            )

        task.accepted_count = selected_count
        task.rejected_count = rejected_count
        task.reviewed_by_actor_id = actor_id
        task.reviewed_at = now
        task.updated_at = now
        if approve:
            task.review_status = ImportReviewStatus.PREPARING.value
            task.message = (
                f"人工已选择 {selected_count} 条岗位，正在准备详情与导入数据"
            )
        else:
            task.review_status = ImportReviewStatus.REJECTED.value
            task.status = TaskStatus.CANCELLED.value
            task.progress = Decimal("1")
            task.finished_at = now
            task.message = "人工已放弃该数据源的岗位发现结果，未导入任何岗位"

        return DiscoveryImportReviewOutcome(
            task_id=task.task_id,
            import_task_id=task.task_id if approve else None,
            status=task.status,
            review_status=task.review_status,
            selected_count=task.accepted_count,
            rejected_count=task.rejected_count,
            pending_count=0,
            reviewed_at=now,
            reviewed_by_actor_id=actor_id,
        )

    async def claim_next_run(
        self,
        *,
        worker_id: str,
        now: datetime,
        locked_until: datetime,
    ) -> CrawlRunClaim | None:
        run = await self._session.scalar(
            select(CrawlRun)
            .where(
                or_(
                    CrawlRun.status == CrawlRunStatus.PENDING.value,
                    and_(
                        CrawlRun.status == CrawlRunStatus.RUNNING.value,
                        or_(
                            CrawlRun.locked_until.is_(None),
                            CrawlRun.locked_until <= now,
                        ),
                    ),
                )
            )
            .order_by(CrawlRun.created_at.asc(), CrawlRun.run_id.asc())
            .with_for_update(skip_locked=True)
            .limit(1)
        )
        if run is None:
            return None
        reclaimed = run.status == CrawlRunStatus.RUNNING.value
        run.status = CrawlRunStatus.RUNNING.value
        run.locked_by = worker_id
        run.locked_until = locked_until
        run.attempt_count = int(run.attempt_count or 0) + 1
        run.started_at = run.started_at or now
        run.finished_at = None
        run.updated_at = now
        return CrawlRunClaim(
            run_id=run.run_id,
            workspace_id=run.workspace_id,
            source_id=run.source_id,
            run_type=run.run_type,
            worker_id=worker_id,
            attempt_count=run.attempt_count,
            reclaimed=reclaimed,
        )

    async def renew_run_claim(
        self,
        claim: CrawlRunClaim,
        *,
        now: datetime,
        locked_until: datetime,
    ) -> bool:
        run = await self._lock_active_run_claim(claim, now=now)
        if run is None:
            return False
        run.locked_until = locked_until
        run.updated_at = now
        return True

    async def release_run_claim(
        self,
        claim: CrawlRunClaim,
        *,
        now: datetime,
    ) -> bool:
        """Return a cancelled worker claim to the queue without degrading its source."""

        run = await self._lock_active_run_claim(claim, now=now, allow_expired=True)
        if run is None:
            return False
        run.status = CrawlRunStatus.PENDING.value
        run.finished_at = None
        run.updated_at = now
        _clear_run_lease(run)
        return True

    async def load_run_context(
        self, claim: CrawlRunClaim
    ) -> DiscoveryRunContext | None:
        row = (
            await self._session.execute(
                select(CrawlRun, DataSource, CrawlProfile)
                .join(DataSource, DataSource.source_id == CrawlRun.source_id)
                .outerjoin(CrawlProfile, CrawlProfile.profile_id == CrawlRun.profile_id)
                .where(
                    CrawlRun.run_id == claim.run_id,
                    CrawlRun.workspace_id == claim.workspace_id,
                )
            )
        ).one_or_none()
        if row is None:
            return None
        run, source, profile = row
        endpoints = await self.list_endpoints(source.source_id)
        requested = (
            tuple(str(item) for item in run.requested_endpoint_ids)
            if isinstance(run.requested_endpoint_ids, list)
            else None
        )
        if requested is not None:
            requested_set = set(requested)
            endpoints = tuple(
                endpoint
                for endpoint in endpoints
                if endpoint.endpoint_id in requested_set
            )
        else:
            endpoints = tuple(endpoint for endpoint in endpoints if endpoint.enabled)
        endpoint_ids = tuple(endpoint.endpoint_id for endpoint in endpoints)
        checkpoints = (
            tuple(
                CheckpointRecord(
                    endpoint_id=item.endpoint_id,
                    profile_id=item.profile_id,
                    checkpoint_type=item.checkpoint_type,
                    checkpoint_json=deepcopy(item.checkpoint_json),
                    last_successful_run_id=item.last_successful_run_id,
                    last_full_scan_at=item.last_full_scan_at,
                )
                for item in (
                    await self._session.scalars(
                        select(DiscoveryCheckpoint).where(
                            DiscoveryCheckpoint.endpoint_id.in_(endpoint_ids),
                            DiscoveryCheckpoint.profile_id == run.profile_id,
                        )
                    )
                ).all()
            )
            if endpoint_ids and run.profile_id is not None
            else ()
        )
        return DiscoveryRunContext(
            run_id=run.run_id,
            workspace_id=run.workspace_id,
            source_id=source.source_id,
            run_type=run.run_type,
            requested_endpoint_ids=requested,
            allowed_domains=tuple(str(item) for item in source.allowed_domains),
            crawl_interval_seconds=source.crawl_interval_seconds,
            active_profile_id=source.active_profile_id,
            profile_json=(
                deepcopy(profile.profile_json) if profile is not None else None
            ),
            endpoints=endpoints,
            checkpoints=checkpoints,
        )

    async def persist_discovery_page(
        self,
        *,
        claim: CrawlRunClaim,
        endpoint: EndpointRecord,
        profile_id: str,
        observations: Sequence[ObservedCandidate],
        fetched_at: datetime,
        checkpoint_type: str,
        checkpoint_json: dict[str, Any],
        boundary_job_key: str | None,
        full_scan: bool,
    ) -> PagePersistenceResult:
        run = await self._lock_active_run_claim(claim, now=fetched_at)
        if run is None:
            raise RuntimeError("发现运行 lease 已丢失")
        page_commit_key = _page_commit_key(
            endpoint_id=endpoint.endpoint_id,
            checkpoint_json=checkpoint_json,
        )
        run_progress = deepcopy(run.stats_json)
        page_commits = run_progress.get("_page_commits")
        if not isinstance(page_commits, dict):
            page_commits = {}
        previous_commit = page_commits.get(page_commit_key)
        if isinstance(previous_commit, dict):
            return PagePersistenceResult(
                known_count=int(previous_commit.get("known_count") or 0),
                new_candidate_ids=(),
                locator_updates=0,
                boundary_observed=bool(previous_commit.get("boundary_observed", False)),
                active_status_count=0,
            )
        keys = tuple(dict.fromkeys(item.source_job_key for item in observations))
        bindings = (
            {
                row.source_job_key: row
                for row in (
                    await self._session.scalars(
                        select(JobSourceBinding).where(
                            JobSourceBinding.source_id == claim.source_id,
                            JobSourceBinding.source_job_key.in_(keys),
                        )
                    )
                ).all()
            }
            if keys
            else {}
        )
        discovery_postings = (
            await self._discovery_postings_by_source_key(
                source_id=claim.source_id,
                source_job_keys=tuple(bindings),
            )
            if bindings
            else {}
        )
        new_candidate_ids: list[str] = []
        pending_candidates: list[dict[str, Any]] = []
        listing_status_observations: list[DiscoveryListingObservation] = []
        locator_updates = 0
        known_count = 0
        known_observations = tuple(
            (binding, observation)
            for observation in observations
            if (binding := bindings.get(observation.source_job_key)) is not None
        )
        if known_observations:
            locator_updates = await self._upsert_observation_locators_batch(
                workspace_id=claim.workspace_id,
                observations=known_observations,
                endpoint=endpoint,
                profile_id=profile_id,
                now=fetched_at,
            )
        for observation in observations:
            binding = bindings.get(observation.source_job_key)
            if binding is not None:
                known_count += 1
                binding.last_observed_in_listing_at = fetched_at
                self._add_occurrence(
                    workspace_id=claim.workspace_id,
                    binding_id=binding.binding_id,
                    crawl_run_id=claim.run_id,
                    endpoint_id=endpoint.endpoint_id,
                    observation=observation,
                    observed_at=fetched_at,
                )
                raw_posting_id = discovery_postings.get(observation.source_job_key)
                if raw_posting_id is not None:
                    listing_status_observations.append(
                        DiscoveryListingObservation(
                            raw_posting_id=raw_posting_id,
                            source_id=claim.source_id,
                            source_job_key=observation.source_job_key,
                            crawl_run_id=claim.run_id,
                            endpoint_id=endpoint.endpoint_id,
                            observed_status="active",
                            observed_at=fetched_at,
                            listing_url=observation.listing_url,
                        )
                    )
                continue

            candidate_id = _stable_id(
                "candidate",
                claim.workspace_id,
                claim.source_id,
                observation.source_job_key,
            )
            context = _observation_context(observation, profile_id=profile_id)
            pending_candidates.append(
                {
                    "workspace_id": claim.workspace_id,
                    "candidate_id": candidate_id,
                    "source_id": claim.source_id,
                    "endpoint_id": endpoint.endpoint_id,
                    "crawl_run_id": claim.run_id,
                    "source_job_key": observation.source_job_key,
                    "identity_kind": observation.identity_kind,
                    "external_job_id": observation.external_job_id,
                    "observed_detail_url": observation.detail_url,
                    "observed_title": observation.title,
                    "observed_location": observation.location,
                    "observed_date_posted": observation.date_posted,
                    "discovery_context_json": context,
                    "candidate_status": CandidateStatus.DISCOVERED.value,
                    "attempt_count": 0,
                    "first_discovered_at": fetched_at,
                    "updated_at": fetched_at,
                }
            )
        if pending_candidates:
            if is_mysql(self._session):
                candidate_ids = [str(item["candidate_id"]) for item in pending_candidates]
                existing_candidate_ids = set(
                    (
                        await self._session.scalars(
                            select(JobCandidate.candidate_id).where(
                                JobCandidate.workspace_id == claim.workspace_id,
                                JobCandidate.candidate_id.in_(candidate_ids),
                            )
                        )
                    ).all()
                )
                await self._session.execute(
                    mysql_insert(JobCandidate)
                    .prefix_with("IGNORE")
                    .values(pending_candidates)
                )
                inserted_ids = [
                    candidate_id
                    for candidate_id in dict.fromkeys(candidate_ids)
                    if candidate_id not in existing_candidate_ids
                ]
                new_candidate_ids.extend(inserted_ids)
                known_count += len(pending_candidates) - len(inserted_ids)
            else:
                statement = (
                    postgres_insert(JobCandidate)
                    .values(pending_candidates)
                    .on_conflict_do_nothing(
                        constraint="uq_job_candidates_source_key",
                    )
                    .returning(JobCandidate.candidate_id)
                )
                inserted_candidates = await self._session.scalars(statement)
                inserted_list = [str(item) for item in inserted_candidates.all()]
                new_candidate_ids.extend(inserted_list)
                known_count += len(pending_candidates) - len(inserted_list)

        active_status_count = await JobStatusRepository(
            self._session
        ).record_discovery_observations(
            workspace_id=claim.workspace_id,
            observations=listing_status_observations,
            now=fetched_at,
        )
        checkpoint_id = _stable_id(
            "checkpoint", claim.workspace_id, endpoint.endpoint_id
        )
        checkpoint_values = {
            "workspace_id": claim.workspace_id,
            "checkpoint_id": checkpoint_id,
            "endpoint_id": endpoint.endpoint_id,
            "profile_id": profile_id,
            "checkpoint_type": checkpoint_type,
            "checkpoint_json": deepcopy(checkpoint_json),
            "last_successful_run_id": claim.run_id,
            "last_full_scan_at": fetched_at if full_scan else None,
            "updated_at": fetched_at,
        }
        if is_mysql(self._session):
            await self._session.execute(
                mysql_insert(DiscoveryCheckpoint)
                .values(**checkpoint_values)
                .on_duplicate_key_update(
                    profile_id=profile_id,
                    checkpoint_type=checkpoint_type,
                    checkpoint_json=deepcopy(checkpoint_json),
                    last_successful_run_id=claim.run_id,
                    last_full_scan_at=(
                        fetched_at
                        if full_scan
                        else DiscoveryCheckpoint.__table__.c.last_full_scan_at
                    ),
                    updated_at=fetched_at,
                )
            )
        else:
            await self._session.execute(
                postgres_insert(DiscoveryCheckpoint)
                .values(**checkpoint_values)
                .on_conflict_do_update(
                    constraint="uq_discovery_checkpoints_endpoint",
                    set_={
                        "profile_id": profile_id,
                        "checkpoint_type": checkpoint_type,
                        "checkpoint_json": deepcopy(checkpoint_json),
                        "last_successful_run_id": claim.run_id,
                        "last_full_scan_at": (
                            fetched_at
                            if full_scan
                            else DiscoveryCheckpoint.last_full_scan_at
                        ),
                        "updated_at": fetched_at,
                    },
                )
            )
        run.pages_fetched += 1
        run.items_discovered += len(observations)
        boundary_observed = boundary_job_key is not None and boundary_job_key in keys
        run.known_items += known_count
        run.new_candidates += len(new_candidate_ids)
        run.locator_updates += locator_updates
        run.updated_at = fetched_at
        page_commits[page_commit_key] = {
            "known_count": known_count,
            "new_candidate_count": len(new_candidate_ids),
            "locator_updates": locator_updates,
            "boundary_observed": boundary_observed,
            "active_status_count": active_status_count,
        }
        run_progress["_page_commits"] = page_commits
        run.stats_json = run_progress
        return PagePersistenceResult(
            known_count=known_count,
            new_candidate_ids=tuple(new_candidate_ids),
            locator_updates=locator_updates,
            boundary_observed=boundary_observed,
            active_status_count=active_status_count,
        )

    async def _discovery_postings_by_source_key(
        self,
        *,
        source_id: str,
        source_job_keys: Sequence[str],
    ) -> dict[str, str]:
        if not source_job_keys:
            return {}
        rows = await self._session.execute(
            select(
                RawJobPosting.external_id,
                RawJobPosting.raw_posting_id,
            )
            .join(
                ImportTaskItem,
                and_(
                    ImportTaskItem.raw_posting_id == RawJobPosting.raw_posting_id,
                    ImportTaskItem.workspace_id == RawJobPosting.workspace_id,
                ),
            )
            .join(
                ImportTask,
                and_(
                    ImportTask.task_id == ImportTaskItem.task_id,
                    ImportTask.workspace_id == ImportTaskItem.workspace_id,
                ),
            )
            .where(
                RawJobPosting.source_id == source_id,
                RawJobPosting.external_id.in_(tuple(source_job_keys)),
                ImportTask.origin == ImportTaskOrigin.DISCOVERY.value,
                ImportTaskItem.candidate_id.is_not(None),
                ImportTaskItem.status == ImportItemStatus.SUCCEEDED.value,
            )
        )
        return {
            str(row.external_id): str(row.raw_posting_id)
            for row in rows.all()
        }

    async def _record_missing_discovery_postings(
        self,
        *,
        claim: CrawlRunClaim,
        endpoint_ids: Sequence[str],
        now: datetime,
    ) -> int:
        if not endpoint_ids:
            return 0
        observed_in_run = (
            select(JobDiscoveryOccurrence.occurrence_id)
            .where(
                JobDiscoveryOccurrence.workspace_id
                == JobSourceBinding.workspace_id,
                JobDiscoveryOccurrence.binding_id == JobSourceBinding.binding_id,
                JobDiscoveryOccurrence.crawl_run_id == claim.run_id,
            )
            .exists()
        )
        rows = await self._session.execute(
            select(
                JobSourceBinding,
                RawJobPosting.raw_posting_id,
                JobCandidate.endpoint_id,
                DataSourceEndpoint.url.label("listing_url"),
            )
            .join(
                RawJobPosting,
                and_(
                    RawJobPosting.workspace_id == JobSourceBinding.workspace_id,
                    RawJobPosting.source_id == JobSourceBinding.source_id,
                    RawJobPosting.external_id == JobSourceBinding.source_job_key,
                ),
            )
            .join(
                ImportTaskItem,
                and_(
                    ImportTaskItem.workspace_id == RawJobPosting.workspace_id,
                    ImportTaskItem.raw_posting_id == RawJobPosting.raw_posting_id,
                    ImportTaskItem.status == ImportItemStatus.SUCCEEDED.value,
                ),
            )
            .join(
                ImportTask,
                and_(
                    ImportTask.workspace_id == ImportTaskItem.workspace_id,
                    ImportTask.task_id == ImportTaskItem.task_id,
                    ImportTask.origin == ImportTaskOrigin.DISCOVERY.value,
                ),
            )
            .join(
                JobCandidate,
                and_(
                    JobCandidate.workspace_id == ImportTaskItem.workspace_id,
                    JobCandidate.candidate_id == ImportTaskItem.candidate_id,
                ),
            )
            .join(
                DataSourceEndpoint,
                and_(
                    DataSourceEndpoint.workspace_id == JobCandidate.workspace_id,
                    DataSourceEndpoint.endpoint_id == JobCandidate.endpoint_id,
                ),
            )
            .where(
                JobSourceBinding.source_id == claim.source_id,
                JobCandidate.endpoint_id.in_(tuple(endpoint_ids)),
                ~observed_in_run,
            )
            .with_for_update(of=JobSourceBinding)
        )
        observations = [
            DiscoveryListingObservation(
                raw_posting_id=str(row.raw_posting_id),
                source_id=claim.source_id,
                source_job_key=row[0].source_job_key,
                crawl_run_id=claim.run_id,
                endpoint_id=str(row.endpoint_id),
                observed_status="inactive",
                observed_at=now,
                listing_url=str(row.listing_url),
                listing_scan_complete=True,
            )
            for row in rows.all()
        ]
        return await JobStatusRepository(self._session).record_discovery_observations(
            workspace_id=claim.workspace_id,
            observations=observations,
            now=now,
        )

    async def complete_run(
        self,
        claim: CrawlRunClaim,
        *,
        now: datetime,
        stats_json: dict[str, Any],
    ) -> bool:
        run = await self._lock_active_run_claim(claim, now=now)
        if run is None:
            return False
        completed_endpoint_ids = _fully_scanned_endpoint_ids(stats_json)
        inactive_status_count = await self._record_missing_discovery_postings(
            claim=claim,
            endpoint_ids=completed_endpoint_ids,
            now=now,
        )
        completed_stats = deepcopy(stats_json)
        if isinstance(completed_stats.get("endpoints"), list):
            completed_stats["listing_status"] = {
                "fully_scanned_endpoint_ids": list(completed_endpoint_ids),
                "inactive_observations": inactive_status_count,
            }
        run.status = CrawlRunStatus.SUCCEEDED.value
        run.finished_at = now
        run.stats_json = completed_stats
        run.error_summary = None
        _clear_run_lease(run)
        source = await self.get_source(claim.source_id, for_update=True)
        if source is not None:
            if claim.run_type in {
                CrawlRunType.PROBE.value,
                CrawlRunType.REPROFILE.value,
            }:
                source.last_probe_at = now
            else:
                source.last_discovery_at = now
            source.last_success_at = now
            source.consecutive_failures = 0
            source.health_score = Decimal("1")
            if source.status == DataSourceStatus.DEGRADED.value:
                source.status = DataSourceStatus.ACTIVE.value
        return True

    async def fail_run(
        self,
        claim: CrawlRunClaim,
        *,
        now: datetime,
        error_summary: str,
        source_status: DataSourceStatus = DataSourceStatus.DEGRADED,
        retryable: bool,
        retry_base: timedelta,
        retry_max: timedelta,
        error_code: str | None = None,
        endpoint_reports: Sequence[dict[str, Any]] = (),
    ) -> bool:
        run = await self._lock_active_run_claim(claim, now=now, allow_expired=True)
        if run is None:
            return False
        run.status = CrawlRunStatus.FAILED.value
        run.finished_at = now
        run.error_summary = error_summary[:4000]
        if endpoint_reports:
            failure_stats = deepcopy(run.stats_json)
            failure_stats["error_code"] = (error_code or "SOURCE_DISCOVERY_FAILED")[
                :100
            ]
            failure_stats["retryable"] = retryable
            failure_stats["endpoints"] = [
                {
                    "endpoint_id": str(report.get("endpoint_id") or "")[:200],
                    "status": str(report.get("status") or "failed")[:30],
                    "error_code": str(report.get("error_code") or "")[:100],
                    "message": str(report.get("message") or "")[:500],
                    "retryable": bool(report.get("retryable", False)),
                }
                for report in endpoint_reports[:50]
                if isinstance(report, dict)
            ]
            run.stats_json = failure_stats
        run.failed_items += 1
        _clear_run_lease(run)
        source = await self.get_source(claim.source_id, for_update=True)
        if source is not None:
            if source.status != DataSourceStatus.ARCHIVED.value:
                source.status = source_status.value
            source.consecutive_failures += 1
            source.health_score = max(
                Decimal("0"), Decimal(str(source.health_score)) - Decimal("0.1")
            )
            if claim.run_type in {
                CrawlRunType.PROBE.value,
                CrawlRunType.REPROFILE.value,
            }:
                source.last_probe_at = now
            if (
                retryable
                and source.crawl_enabled
                and source.active_profile_id is not None
            ):
                retry_at = now + _capped_retry_delay(
                    retry_base,
                    retry_max,
                    consecutive_failures=source.consecutive_failures,
                )
                if (
                    source.next_discovery_at is None
                    or retry_at < source.next_discovery_at
                ):
                    source.next_discovery_at = retry_at
        return True

    async def save_active_profile(
        self,
        claim: CrawlRunClaim,
        *,
        profile_json: dict[str, Any],
        confidence: float,
        report_json: dict[str, Any],
        active_endpoint_ids: Sequence[str],
        now: datetime,
        created_by: str,
    ) -> str:
        run = await self._lock_active_run_claim(claim, now=now)
        if run is None:
            raise RuntimeError("Profile 保存时发现运行 lease 已丢失")
        source = await self.get_source(claim.source_id, for_update=True)
        if source is None:
            raise RuntimeError("DataSource 不存在")
        version = (
            int(
                await self._session.scalar(
                    select(func.coalesce(func.max(CrawlProfile.version), 0)).where(
                        CrawlProfile.source_id == claim.source_id
                    )
                )
                or 0
            )
            + 1
        )
        previous_profiles = list(
            (
                await self._session.scalars(
                    select(CrawlProfile).where(
                        CrawlProfile.source_id == claim.source_id,
                        CrawlProfile.profile_status == CrawlProfileStatus.ACTIVE.value,
                    )
                )
            ).all()
        )
        for previous in previous_profiles:
            previous.profile_status = CrawlProfileStatus.SUPERSEDED.value
        profile_id = f"profile_{uuid4().hex}"
        self._session.add(
            CrawlProfile(
                workspace_id=claim.workspace_id,
                profile_id=profile_id,
                source_id=claim.source_id,
                version=version,
                profile_json=deepcopy(profile_json),
                confidence=Decimal(str(confidence)),
                test_report_json=deepcopy(report_json),
                profile_status=CrawlProfileStatus.ACTIVE.value,
                created_by=created_by,
                activated_at=now,
            )
        )
        active_set = set(active_endpoint_ids)
        endpoints = list(
            (
                await self._session.scalars(
                    select(DataSourceEndpoint).where(
                        DataSourceEndpoint.source_id == claim.source_id
                    )
                )
            ).all()
        )
        for endpoint in endpoints:
            endpoint.endpoint_status = (
                EndpointStatus.ACTIVE.value
                if endpoint.endpoint_id in active_set
                else EndpointStatus.DEGRADED.value
            )
        source.active_profile_id = profile_id
        source.status = DataSourceStatus.ACTIVE.value
        source.last_probe_at = now
        source.last_success_at = now
        source.next_discovery_at = now
        source.health_score = Decimal("1")
        source.consecutive_failures = 0
        run.profile_id = profile_id
        return profile_id

    async def claim_next_candidate(
        self,
        *,
        worker_id: str,
        now: datetime,
        locked_until: datetime,
        max_attempts: int,
    ) -> CandidateClaim | None:
        row = (
            await self._session.execute(
                select(JobCandidate, DataSource, CrawlProfile)
                .join(DataSource, DataSource.source_id == JobCandidate.source_id)
                .join(CrawlRun, CrawlRun.run_id == JobCandidate.crawl_run_id)
                .join(
                    ImportTask,
                    ImportTask.task_id == JobCandidate.import_task_id,
                )
                .outerjoin(CrawlProfile, CrawlProfile.profile_id == CrawlRun.profile_id)
                .where(
                    DataSource.status != DataSourceStatus.ARCHIVED.value,
                    JobCandidate.candidate_status.in_(
                        (
                            CandidateStatus.APPROVED.value,
                            CandidateStatus.RETRYABLE_FAILED.value,
                            CandidateStatus.QUEUED.value,
                        )
                    ),
                    or_(
                        JobCandidate.candidate_status == CandidateStatus.QUEUED.value,
                        and_(
                            ImportTask.origin == ImportTaskOrigin.DISCOVERY.value,
                            ImportTask.review_status
                            == ImportReviewStatus.PREPARING.value,
                        ),
                    ),
                    or_(
                        JobCandidate.candidate_status == CandidateStatus.QUEUED.value,
                        JobCandidate.attempt_count < max_attempts,
                    ),
                    or_(
                        JobCandidate.next_retry_at.is_(None),
                        JobCandidate.next_retry_at <= now,
                    ),
                    or_(
                        JobCandidate.locked_until.is_(None),
                        JobCandidate.locked_until <= now,
                    ),
                )
                .order_by(
                    case(
                        (
                            ImportTask.review_status
                            == ImportReviewStatus.PREPARING.value,
                            0,
                        ),
                        else_=1,
                    ).asc(),
                    *(
                        (
                            *mysql_null_ordering(
                                JobCandidate.next_retry_at,
                                descending=True,
                            ),
                            JobCandidate.first_discovered_at.asc(),
                            JobCandidate.candidate_id.asc(),
                        )
                        if is_mysql(self._session)
                        else (
                            JobCandidate.next_retry_at.asc().nullsfirst(),
                            JobCandidate.first_discovered_at.asc(),
                            JobCandidate.candidate_id.asc(),
                        )
                    ),
                )
                .with_for_update(of=JobCandidate, skip_locked=True)
                .limit(1)
            )
        ).one_or_none()
        if row is None:
            return None
        candidate, source, profile = row
        previous_status = candidate.candidate_status
        candidate.locked_by = worker_id
        candidate.locked_until = locked_until
        if previous_status != CandidateStatus.QUEUED.value:
            candidate.attempt_count += 1
            candidate.candidate_status = CandidateStatus.FETCHING.value
        candidate.updated_at = now
        return CandidateClaim(
            candidate_id=candidate.candidate_id,
            workspace_id=candidate.workspace_id,
            source_id=candidate.source_id,
            endpoint_id=candidate.endpoint_id,
            crawl_run_id=candidate.crawl_run_id,
            source_job_key=candidate.source_job_key,
            identity_kind=candidate.identity_kind,
            external_job_id=candidate.external_job_id,
            detail_url=candidate.observed_detail_url,
            title=candidate.observed_title,
            location=candidate.observed_location,
            date_posted=candidate.observed_date_posted,
            discovery_context_json=deepcopy(candidate.discovery_context_json),
            allowed_domains=tuple(str(item) for item in source.allowed_domains),
            source_name=source.name,
            profile_json=(
                deepcopy(profile.profile_json) if profile is not None else None
            ),
            previous_status=previous_status,
            import_task_id=candidate.import_task_id,
            worker_id=worker_id,
            attempt_count=candidate.attempt_count,
            listing_observed_at=candidate.first_discovered_at,
        )

    async def renew_candidate_claim(
        self,
        claim: CandidateClaim,
        *,
        now: datetime,
        locked_until: datetime,
    ) -> bool:
        candidate = await self._lock_candidate_claim(claim, now=now)
        if candidate is None:
            return False
        candidate.locked_until = locked_until
        candidate.updated_at = now
        return True

    async def release_candidate_claim(
        self,
        claim: CandidateClaim,
        *,
        now: datetime,
    ) -> bool:
        """Release shutdown cancellation without counting it as a failed attempt."""

        candidate = await self._lock_candidate_claim(
            claim,
            now=now,
            allow_expired=True,
        )
        if candidate is None:
            return False
        candidate.candidate_status = claim.previous_status
        if claim.previous_status != CandidateStatus.QUEUED.value:
            candidate.attempt_count = max(0, candidate.attempt_count - 1)
        candidate.updated_at = now
        _clear_candidate_lease(candidate)
        return True

    async def queue_candidate_import(
        self,
        claim: CandidateClaim,
        *,
        import_task_id: str,
        now: datetime,
        check_after: timedelta,
    ) -> bool:
        candidate = await self._lock_candidate_claim(claim, now=now)
        if candidate is None:
            return False
        if candidate.import_task_id not in {None, import_task_id}:
            return False
        candidate.candidate_status = CandidateStatus.QUEUED.value
        candidate.import_task_id = import_task_id
        candidate.next_retry_at = now + check_after
        candidate.last_error = None
        candidate.updated_at = now
        _clear_candidate_lease(candidate)
        await self._finalize_discovery_task_preparation(
            import_task_id,
            now=now,
        )
        return True

    async def defer_queued_candidate(
        self,
        claim: CandidateClaim,
        *,
        now: datetime,
        check_after: timedelta,
    ) -> bool:
        candidate = await self._lock_candidate_claim(claim, now=now)
        if candidate is None:
            return False
        candidate.candidate_status = CandidateStatus.QUEUED.value
        candidate.next_retry_at = now + check_after
        candidate.updated_at = now
        _clear_candidate_lease(candidate)
        return True

    async def fail_candidate(
        self,
        claim: CandidateClaim,
        *,
        now: datetime,
        error_summary: str,
        error_code: str,
        retryable: bool,
        retry_after: timedelta,
        max_attempts: int,
    ) -> bool:
        candidate = await self._lock_candidate_claim(claim, now=now, allow_expired=True)
        if candidate is None:
            return False
        can_retry = retryable and candidate.attempt_count < max_attempts
        candidate.candidate_status = (
            CandidateStatus.RETRYABLE_FAILED.value
            if can_retry
            else CandidateStatus.PERMANENT_FAILED.value
        )
        candidate.next_retry_at = now + retry_after if can_retry else None
        candidate.last_error = error_summary[:4000]
        candidate.updated_at = now
        _clear_candidate_lease(candidate)
        if not can_retry and candidate.import_task_id is not None:
            item = await self._session.scalar(
                select(ImportTaskItem)
                .where(
                    ImportTaskItem.task_id == candidate.import_task_id,
                    ImportTaskItem.candidate_id == candidate.candidate_id,
                    ImportTaskItem.status == ImportItemStatus.PENDING_REVIEW.value,
                )
                .with_for_update()
            )
            task = await self._session.scalar(
                select(ImportTask)
                .where(ImportTask.task_id == candidate.import_task_id)
                .with_for_update()
            )
            if item is not None and task is not None:
                item.status = ImportItemStatus.REJECTED.value
                item.error_code = error_code[:100]
                item.error_message = error_summary[:4000]
                item.updated_at = now
                task.accepted_count = max(0, task.accepted_count - 1)
                task.rejected_count += 1
                task.updated_at = now
                await self._finalize_discovery_task_preparation(
                    candidate.import_task_id,
                    now=now,
                    task=task,
                )
        run = await self._session.scalar(
            select(CrawlRun).where(CrawlRun.run_id == candidate.crawl_run_id)
        )
        if run is not None:
            run.failed_items += 1
        return True

    async def _finalize_discovery_task_preparation(
        self,
        task_id: str,
        *,
        now: datetime,
        task: ImportTask | None = None,
    ) -> None:
        current = task or await self._session.scalar(
            select(ImportTask).where(ImportTask.task_id == task_id).with_for_update()
        )
        if (
            current is None
            or current.origin != ImportTaskOrigin.DISCOVERY.value
            or current.review_status != ImportReviewStatus.PREPARING.value
        ):
            return
        pending_count = int(
            await self._session.scalar(
                select(func.count())
                .select_from(ImportTaskItem)
                .where(
                    ImportTaskItem.task_id == task_id,
                    ImportTaskItem.status == ImportItemStatus.PENDING_REVIEW.value,
                )
            )
            or 0
        )
        if pending_count:
            return
        current.review_status = ImportReviewStatus.APPROVED.value
        current.updated_at = now
        if current.accepted_count == 0:
            current.status = TaskStatus.FAILED.value
            current.progress = Decimal("1")
            current.finished_at = now
            current.message = "人工选择的岗位详情均准备失败，未开始导入"
            return
        current.message = (
            f"人工确认 {current.accepted_count} 条岗位，等待 LLM 岗位结构化抽取"
        )

    async def candidate_import_outcome(
        self, claim: CandidateClaim
    ) -> CandidateImportOutcome:
        if claim.import_task_id is None:
            return CandidateImportOutcome(status="missing")
        row = (
            await self._session.execute(
                select(
                    ImportTask.status.label("task_status"),
                    ImportTaskItem.status.label("item_status"),
                    ImportTaskItem.error_code,
                    ImportTaskItem.error_message,
                    ImportTaskItem.raw_posting_id,
                )
                .join(ImportTaskItem, ImportTaskItem.task_id == ImportTask.task_id)
                .where(
                    ImportTask.task_id == claim.import_task_id,
                    ImportTaskItem.external_id == claim.source_job_key,
                )
            )
        ).one_or_none()
        if row is None:
            return CandidateImportOutcome(status="missing")
        if row.item_status == ImportItemStatus.SUCCEEDED.value and row.raw_posting_id:
            job_id = await self._session.scalar(
                select(JobVersion.job_id)
                .join(
                    JobVersionSource,
                    JobVersionSource.job_version_id == JobVersion.job_version_id,
                )
                .where(JobVersionSource.raw_posting_id == row.raw_posting_id)
                .order_by(JobVersion.version.desc(), JobVersion.job_version_id.desc())
                .limit(1)
            )
            if job_id is not None:
                return CandidateImportOutcome(status="succeeded", job_id=job_id)
            return CandidateImportOutcome(
                status="failed",
                error_code="CANDIDATE_IMPORT_RESULT_MISSING",
                error_message="导入项已成功但没有可追溯的 JobVersionSource",
            )
        if row.item_status == ImportItemStatus.SUCCEEDED.value:
            return CandidateImportOutcome(
                status="failed",
                error_code="CANDIDATE_IMPORT_RAW_POSTING_MISSING",
                error_message="导入项已成功但没有 raw_posting_id",
            )
        if row.item_status in {
            ImportItemStatus.FAILED.value,
            ImportItemStatus.REJECTED.value,
        } or row.task_status in {TaskStatus.FAILED.value, TaskStatus.CANCELLED.value}:
            return CandidateImportOutcome(
                status="failed",
                error_code=row.error_code,
                error_message=row.error_message,
            )
        return CandidateImportOutcome(status="pending")

    async def finalize_candidate(
        self,
        claim: CandidateClaim,
        *,
        job_id: str,
        now: datetime,
    ) -> tuple[str, tuple[str, ...]] | None:
        candidate = await self._lock_candidate_claim(claim, now=now)
        if candidate is None:
            return None
        if (
            await self._session.scalar(select(Job.job_id).where(Job.job_id == job_id))
            is None
        ):
            raise RuntimeError("导入任务成功但 Job 不存在")
        binding = await self._session.scalar(
            select(JobSourceBinding)
            .where(
                JobSourceBinding.source_id == candidate.source_id,
                JobSourceBinding.source_job_key == candidate.source_job_key,
            )
            .with_for_update()
        )
        if binding is None:
            binding = JobSourceBinding(
                workspace_id=candidate.workspace_id,
                binding_id=_stable_id(
                    "binding",
                    candidate.workspace_id,
                    candidate.source_id,
                    candidate.source_job_key,
                ),
                job_id=job_id,
                source_id=candidate.source_id,
                source_job_key=candidate.source_job_key,
                external_job_id=candidate.external_job_id,
                first_discovered_at=candidate.first_discovered_at,
                last_observed_in_listing_at=now,
            )
            self._session.add(binding)
            await self._session.flush()
        context = candidate.discovery_context_json
        locator_ids = await self._upsert_candidate_locators(
            candidate=candidate,
            binding=binding,
            now=now,
        )
        self._session.add(
            JobDiscoveryOccurrence(
                workspace_id=candidate.workspace_id,
                binding_id=binding.binding_id,
                crawl_run_id=candidate.crawl_run_id,
                endpoint_id=candidate.endpoint_id,
                listing_url=str(
                    context.get("listing_url") or candidate.observed_detail_url
                ),
                page_no=_optional_int(context.get("page_no")),
                cursor_token=_optional_str(context.get("cursor_token")),
                item_index=_optional_int(context.get("item_index")),
                observed_detail_url=candidate.observed_detail_url,
                observed_at=now,
            )
        )
        candidate.candidate_status = CandidateStatus.INGESTED.value
        candidate.next_retry_at = None
        candidate.last_error = None
        candidate.updated_at = now
        _clear_candidate_lease(candidate)
        run = await self._session.scalar(
            select(CrawlRun).where(CrawlRun.run_id == candidate.crawl_run_id)
        )
        if run is not None:
            run.new_jobs_created += 1
            run.locator_updates += len(locator_ids)
        return binding.binding_id, tuple(locator_ids)

    async def get_binding_context(
        self, binding_id: str
    ) -> BindingLocatorContext | None:
        row = (
            await self._session.execute(
                select(JobSourceBinding, DataSource, JobVersion.job_name)
                .join(DataSource, DataSource.source_id == JobSourceBinding.source_id)
                .join(Job, Job.job_id == JobSourceBinding.job_id)
                .join(
                    JobVersion,
                    and_(
                        JobVersion.job_id == Job.job_id,
                        JobVersion.version == Job.current_version,
                    ),
                )
                .where(JobSourceBinding.binding_id == binding_id)
            )
        ).one_or_none()
        if row is None:
            return None
        binding, source, job_title = row
        locators = tuple(
            _locator_record(locator)
            for locator in (
                await self._session.scalars(
                    select(JobLocator)
                    .where(JobLocator.binding_id == binding_id)
                    .order_by(
                        *(
                            (
                                JobLocator.priority.asc(),
                                JobLocator.health_score.desc(),
                                *mysql_null_ordering(
                                    JobLocator.last_success_at,
                                    descending=True,
                                ),
                                JobLocator.locator_id.asc(),
                            )
                            if is_mysql(self._session)
                            else (
                                JobLocator.priority.asc(),
                                JobLocator.health_score.desc(),
                                JobLocator.last_success_at.desc().nullslast(),
                                JobLocator.locator_id.asc(),
                            )
                        )
                    )
                )
            ).all()
        )
        return BindingLocatorContext(
            workspace_id=binding.workspace_id,
            binding_id=binding.binding_id,
            job_id=binding.job_id,
            source_id=binding.source_id,
            source_job_key=binding.source_job_key,
            external_job_id=binding.external_job_id,
            job_title=job_title,
            allowed_domains=tuple(str(item) for item in source.allowed_domains),
            source_status=source.status,
            active_profile_id=source.active_profile_id,
            locators=locators,
        )

    async def record_locator_result(
        self,
        *,
        context: BindingLocatorContext,
        successful_locator_id: str | None,
        failed_locator_ids: Sequence[str],
        resolved_url: str | None,
        now: datetime,
    ) -> str | None:
        binding = await self._session.scalar(
            select(JobSourceBinding)
            .where(JobSourceBinding.binding_id == context.binding_id)
            .with_for_update()
        )
        if binding is None:
            return None
        failed = (
            list(
                (
                    await self._session.scalars(
                        select(JobLocator)
                        .where(
                            JobLocator.binding_id == context.binding_id,
                            JobLocator.locator_id.in_(tuple(failed_locator_ids)),
                        )
                        .with_for_update()
                    )
                ).all()
            )
            if failed_locator_ids
            else []
        )
        for locator in failed:
            locator.consecutive_failures += 1
            locator.last_failure_at = now
            locator.health_score = max(
                Decimal("0"), Decimal(str(locator.health_score)) - Decimal("0.2")
            )
            locator.locator_status = (
                LocatorStatus.INVALID.value
                if locator.consecutive_failures >= 3
                else LocatorStatus.DEGRADED.value
            )
        selected = None
        if successful_locator_id is not None:
            selected = await self._session.scalar(
                select(JobLocator)
                .where(
                    JobLocator.binding_id == context.binding_id,
                    JobLocator.locator_id == successful_locator_id,
                )
                .with_for_update()
            )
        if selected is not None:
            selected.locator_status = LocatorStatus.HEALTHY.value
            selected.health_score = min(
                Decimal("1"), Decimal(str(selected.health_score)) + Decimal("0.05")
            )
            selected.consecutive_failures = 0
            selected.last_success_at = now
            binding.current_locator_id = selected.locator_id
            binding.last_locator_verified_at = now
        if resolved_url is not None:
            resolved = await self._upsert_locator(
                workspace_id=context.workspace_id,
                binding=binding,
                locator_type=LocatorType.DETAIL_URL.value,
                locator_json={"url": resolved_url, "normalized_url": resolved_url},
                priority=10,
                profile_id=context.active_profile_id,
                now=now,
            )
            resolved.locator_status = LocatorStatus.HEALTHY.value
            resolved.last_success_at = now
            resolved.consecutive_failures = 0
            binding.current_locator_id = resolved.locator_id
            binding.last_locator_verified_at = now
            selected = resolved
        source = await self.get_source(context.source_id, for_update=True)
        if source is not None:
            if selected is not None:
                source.consecutive_failures = 0
                source.health_score = min(
                    Decimal("1"), Decimal(str(source.health_score)) + Decimal("0.02")
                )
            elif failed:
                source.consecutive_failures += 1
                source.health_score = max(
                    Decimal("0"), Decimal(str(source.health_score)) - Decimal("0.05")
                )
        return selected.locator_id if selected is not None else None

    async def _lock_active_run_claim(
        self,
        claim: CrawlRunClaim,
        *,
        now: datetime,
        allow_expired: bool = False,
    ) -> CrawlRun | None:
        filters = [
            CrawlRun.run_id == claim.run_id,
            CrawlRun.status == CrawlRunStatus.RUNNING.value,
            CrawlRun.locked_by == claim.worker_id,
            CrawlRun.attempt_count == claim.attempt_count,
        ]
        if not allow_expired:
            filters.append(CrawlRun.locked_until > now)
        return await self._session.scalar(
            select(CrawlRun).where(*filters).with_for_update()
        )

    async def _lock_candidate_claim(
        self,
        claim: CandidateClaim,
        *,
        now: datetime,
        allow_expired: bool = False,
    ) -> JobCandidate | None:
        filters = [
            JobCandidate.candidate_id == claim.candidate_id,
            JobCandidate.locked_by == claim.worker_id,
            JobCandidate.attempt_count == claim.attempt_count,
        ]
        if not allow_expired:
            filters.append(JobCandidate.locked_until > now)
        return await self._session.scalar(
            select(JobCandidate).where(*filters).with_for_update()
        )

    async def _upsert_observation_locators_batch(
        self,
        *,
        workspace_id: str,
        observations: Sequence[tuple[JobSourceBinding, ObservedCandidate]],
        endpoint: EndpointRecord,
        profile_id: str,
        now: datetime,
    ) -> int:
        binding_by_id = {binding.binding_id: binding for binding, _ in observations}
        values_by_key: dict[tuple[str, str, str], dict[str, Any]] = {}
        for binding, observation in observations:
            for locator_type, locator_json, priority in _locator_payloads(
                observation,
                endpoint_id=endpoint.endpoint_id,
            ):
                fingerprint = _locator_fingerprint(locator_json)
                key = (binding.binding_id, locator_type, fingerprint)
                current = values_by_key.get(key)
                if current is not None:
                    current["priority"] = min(int(current["priority"]), priority)
                    continue
                values_by_key[key] = {
                    "workspace_id": workspace_id,
                    "locator_id": f"locator_{uuid4().hex}",
                    "binding_id": binding.binding_id,
                    "locator_type": locator_type,
                    "locator_json": deepcopy(locator_json),
                    "locator_fingerprint": fingerprint,
                    "priority": priority,
                    "health_score": Decimal("1" if priority <= 20 else "0.7"),
                    "locator_status": LocatorStatus.HEALTHY.value,
                    "profile_id": profile_id,
                    "last_success_at": now if priority <= 20 else None,
                    "consecutive_failures": 0,
                    "updated_at": now,
                }
        if not values_by_key:
            return 0

        existing_rows = (
            await self._session.execute(
                select(
                    JobLocator.binding_id,
                    JobLocator.locator_type,
                    JobLocator.locator_fingerprint,
                ).where(JobLocator.binding_id.in_(binding_by_id))
            )
        ).all()
        existing_keys = {
            (binding_id, locator_type, fingerprint)
            for binding_id, locator_type, fingerprint in existing_rows
        }
        created_count = len(set(values_by_key) - existing_keys)
        await self._upsert_locator_values_batch(
            values_by_key=values_by_key,
            binding_by_id=binding_by_id,
            now=now,
        )
        return created_count

    async def _upsert_locator_values_batch(
        self,
        *,
        values_by_key: dict[tuple[str, str, str], dict[str, Any]],
        binding_by_id: dict[str, JobSourceBinding],
        now: datetime,
    ) -> dict[tuple[str, str, str], JobLocator]:
        if is_mysql(self._session):
            mysql_statement = mysql_insert(JobLocator).values(list(values_by_key.values()))
            await self._session.execute(
                mysql_statement.on_duplicate_key_update(
                    priority=func.least(
                        JobLocator.priority,
                        mysql_statement.inserted.priority,
                    ),
                    profile_id=func.coalesce(
                        mysql_statement.inserted.profile_id,
                        JobLocator.profile_id,
                    ),
                    updated_at=now,
                )
            )
            candidates = (
                await self._session.scalars(
                    select(JobLocator).where(
                        JobLocator.binding_id.in_(tuple(binding_by_id))
                    )
                )
            ).all()
            result_rows = [
                locator
                for locator in candidates
                if (
                    locator.binding_id,
                    locator.locator_type,
                    locator.locator_fingerprint,
                )
                in values_by_key
            ]
        else:
            insert = postgres_insert(JobLocator).values(list(values_by_key.values()))
            result = await self._session.scalars(
                insert.on_conflict_do_update(
                    constraint="uq_job_locators_binding_fingerprint",
                    set_={
                        "priority": func.least(
                            JobLocator.priority, insert.excluded.priority
                        ),
                        "profile_id": func.coalesce(
                            insert.excluded.profile_id,
                            JobLocator.profile_id,
                        ),
                        "updated_at": now,
                    },
                ).returning(JobLocator)
            )
            result_rows = result.all()
        locator_by_key: dict[tuple[str, str, str], JobLocator] = {}
        detail_by_binding: dict[str, JobLocator] = {}
        for locator in result_rows:
            locator_by_key[
                (
                    locator.binding_id,
                    locator.locator_type,
                    locator.locator_fingerprint,
                )
            ] = locator
            if locator.locator_type != LocatorType.DETAIL_URL.value:
                continue
            current = detail_by_binding.get(locator.binding_id)
            if current is None or (locator.priority, locator.locator_id) < (
                current.priority,
                current.locator_id,
            ):
                detail_by_binding[locator.binding_id] = locator
        for binding_id, locator in detail_by_binding.items():
            binding_by_id[binding_id].current_locator_id = locator.locator_id
        return locator_by_key

    async def _upsert_candidate_locators(
        self,
        *,
        candidate: JobCandidate,
        binding: JobSourceBinding,
        now: datetime,
    ) -> list[str]:
        context = candidate.discovery_context_json
        observation = ObservedCandidate(
            source_job_key=candidate.source_job_key,
            identity_kind=candidate.identity_kind,
            external_job_id=candidate.external_job_id,
            detail_url=candidate.observed_detail_url,
            canonical_url=_optional_str(context.get("canonical_url")),
            api_resource_url=_optional_str(context.get("api_resource_url")),
            title=candidate.observed_title,
            location=candidate.observed_location,
            date_posted=candidate.observed_date_posted,
            description=_optional_str(context.get("description")),
            listing_url=str(
                context.get("listing_url") or candidate.observed_detail_url
            ),
            page_no=_optional_int(context.get("page_no")) or 1,
            cursor_token=_optional_str(context.get("cursor_token")),
            item_index=_optional_int(context.get("item_index")) or 0,
            scope_json=(
                deepcopy(context.get("scope_json"))
                if isinstance(context.get("scope_json"), dict)
                else {}
            ),
            page_param=_optional_str(context.get("page_param")),
            cursor_param=_optional_str(context.get("cursor_param")),
        )
        values_by_key: dict[tuple[str, str, str], dict[str, Any]] = {}
        ordered_keys: list[tuple[str, str, str]] = []
        for locator_type, locator_json, priority in _locator_payloads(
            observation, endpoint_id=candidate.endpoint_id
        ):
            fingerprint = _locator_fingerprint(locator_json)
            key = (binding.binding_id, locator_type, fingerprint)
            ordered_keys.append(key)
            values_by_key[key] = {
                "workspace_id": candidate.workspace_id,
                "locator_id": f"locator_{uuid4().hex}",
                "binding_id": binding.binding_id,
                "locator_type": locator_type,
                "locator_json": deepcopy(locator_json),
                "locator_fingerprint": fingerprint,
                "priority": priority,
                "health_score": Decimal("1" if priority <= 20 else "0.7"),
                "locator_status": LocatorStatus.HEALTHY.value,
                "profile_id": _optional_str(context.get("profile_id")),
                "last_success_at": now if priority <= 20 else None,
                "consecutive_failures": 0,
                "updated_at": now,
            }
        locator_by_key = await self._upsert_locator_values_batch(
            values_by_key=values_by_key,
            binding_by_id={binding.binding_id: binding},
            now=now,
        )
        return [locator_by_key[key].locator_id for key in ordered_keys]

    def _add_occurrence(
        self,
        *,
        workspace_id: str,
        binding_id: str,
        crawl_run_id: str,
        endpoint_id: str,
        observation: ObservedCandidate,
        observed_at: datetime,
    ) -> None:
        self._session.add(
            JobDiscoveryOccurrence(
                workspace_id=workspace_id,
                binding_id=binding_id,
                crawl_run_id=crawl_run_id,
                endpoint_id=endpoint_id,
                listing_url=observation.listing_url,
                page_no=observation.page_no,
                cursor_token=observation.cursor_token,
                item_index=observation.item_index,
                observed_detail_url=observation.detail_url,
                observed_at=observed_at,
            )
        )


def _scheduled_run_dedupe_key(source_id: str, scheduled_for: datetime) -> str:
    return f"scheduled:{source_id}:{scheduled_for.isoformat(timespec='microseconds')}"


def _capped_retry_delay(
    base: timedelta,
    maximum: timedelta,
    *,
    consecutive_failures: int,
) -> timedelta:
    if base <= timedelta(0) or maximum <= timedelta(0):
        raise ValueError("source discovery retry delays must be positive")
    return capped_exponential_backoff(
        base_seconds=min(base.total_seconds(), maximum.total_seconds()),
        maximum_seconds=maximum.total_seconds(),
        retry_count=max(consecutive_failures - 1, 0),
    )


def _endpoint_record(item: DataSourceEndpoint) -> EndpointRecord:
    return EndpointRecord(
        endpoint_id=item.endpoint_id,
        source_id=item.source_id,
        name=item.name,
        url=item.url,
        endpoint_type=item.endpoint_type,
        fetch_mode=item.fetch_mode,
        scope_json=deepcopy(item.scope_json),
        priority=item.priority,
        enabled=item.enabled,
        endpoint_status=item.endpoint_status,
    )


def _empty_candidate_status_counts() -> dict[str, int]:
    return {status.value: 0 for status in CandidateStatus}


def _candidate_processing_complete(
    run_status: str,
    status_counts: dict[str, int],
) -> bool:
    active_candidates = sum(
        count
        for candidate_status, count in status_counts.items()
        if candidate_status
        not in {
            CandidateStatus.INGESTED.value,
            CandidateStatus.KNOWN.value,
            CandidateStatus.DISMISSED.value,
            CandidateStatus.PERMANENT_FAILED.value,
        }
    )
    return (
        run_status
        in {
            CrawlRunStatus.SUCCEEDED.value,
            CrawlRunStatus.FAILED.value,
            CrawlRunStatus.CANCELLED.value,
        }
        and active_candidates == 0
    )


def _run_record(
    item: CrawlRun,
    *,
    candidate_status_counts: dict[str, int],
    candidate_processing_complete: bool,
) -> CrawlRunRecord:
    return CrawlRunRecord(
        run_id=item.run_id,
        source_id=item.source_id,
        endpoint_id=item.endpoint_id,
        profile_id=item.profile_id,
        run_type=item.run_type,
        trigger_type=item.trigger_type,
        status=item.status,
        reason=item.reason,
        pages_fetched=item.pages_fetched,
        items_discovered=item.items_discovered,
        known_items=item.known_items,
        new_candidates=item.new_candidates,
        new_jobs_created=item.new_jobs_created,
        locator_updates=item.locator_updates,
        failed_items=item.failed_items,
        error_summary=item.error_summary,
        stats_json=deepcopy(item.stats_json),
        candidate_status_counts=deepcopy(candidate_status_counts),
        candidate_processing_complete=candidate_processing_complete,
        started_at=item.started_at,
        finished_at=item.finished_at,
        created_at=item.created_at,
        updated_at=item.updated_at,
    )


def _discovery_run_record(
    item: CrawlRun,
    *,
    source_name: str,
    new_job_previews: Sequence[DiscoveredJobPreview],
    now: datetime,
) -> DiscoveryRunRecord:
    input_tokens, output_tokens, total_tokens, token_usage_available = (
        _token_usage_from_stats(item.stats_json)
    )
    duration_end = item.finished_at
    if duration_end is None and item.status == CrawlRunStatus.RUNNING.value:
        duration_end = now
    duration_ms = (
        None
        if item.started_at is None or duration_end is None
        else max(0, round((duration_end - item.started_at).total_seconds() * 1000))
    )
    return DiscoveryRunRecord(
        run_id=item.run_id,
        source_name=source_name,
        run_type=item.run_type,
        trigger_type=item.trigger_type,
        status=item.status,
        reason=item.reason,
        pages_fetched=item.pages_fetched,
        items_discovered=item.items_discovered,
        known_items=item.known_items,
        new_jobs=item.new_candidates,
        imported_jobs=item.new_jobs_created,
        locator_updates=item.locator_updates,
        failed_items=item.failed_items,
        error_summary=item.error_summary,
        duration_ms=duration_ms,
        input_tokens=input_tokens,
        output_tokens=output_tokens,
        total_tokens=total_tokens,
        token_usage_available=token_usage_available,
        new_job_previews=tuple(new_job_previews),
        started_at=item.started_at,
        finished_at=item.finished_at,
        created_at=item.created_at,
        updated_at=item.updated_at,
    )


def _token_usage_from_stats(
    stats: dict[str, Any],
) -> tuple[int, int, int, bool]:
    usages: list[dict[str, Any]] = []
    top_level = stats.get("llm_usage")
    if isinstance(top_level, dict):
        usages.append(top_level)
    endpoint_stats = stats.get("endpoints")
    if isinstance(endpoint_stats, list):
        for endpoint in endpoint_stats:
            if not isinstance(endpoint, dict):
                continue
            usage = endpoint.get("llm_usage")
            if isinstance(usage, dict):
                usages.append(usage)

    input_tokens = 0
    output_tokens = 0
    reported_total = 0
    available = False
    for usage in usages:
        input_value = _nonnegative_int(usage.get("input_tokens"))
        output_value = _nonnegative_int(usage.get("output_tokens"))
        total_value = _nonnegative_int(usage.get("total_tokens"))
        if input_value is None and output_value is None and total_value is None:
            continue
        available = True
        input_tokens += input_value or 0
        output_tokens += output_value or 0
        reported_total += total_value or 0

    total_tokens = input_tokens + output_tokens
    if total_tokens == 0 and reported_total > 0:
        total_tokens = reported_total
    return input_tokens, output_tokens, total_tokens, available


def _nonnegative_int(value: object) -> int | None:
    if isinstance(value, bool):
        return None
    if isinstance(value, int):
        return value if value >= 0 else None
    if isinstance(value, float) and value.is_integer() and value >= 0:
        return int(value)
    return None


def _locator_record(item: JobLocator) -> LocatorRecord:
    return LocatorRecord(
        locator_id=item.locator_id,
        locator_type=item.locator_type,
        locator_json=deepcopy(item.locator_json),
        priority=item.priority,
        health_score=float(item.health_score),
        locator_status=item.locator_status,
        profile_id=item.profile_id,
        last_success_at=item.last_success_at,
        last_failure_at=item.last_failure_at,
        consecutive_failures=item.consecutive_failures,
    )


def _observation_context(item: ObservedCandidate, *, profile_id: str) -> dict[str, Any]:
    return {
        "profile_id": profile_id,
        "canonical_url": item.canonical_url,
        "api_resource_url": item.api_resource_url,
        "description": item.description,
        "listing_url": item.listing_url,
        "page_no": item.page_no,
        "cursor_token": item.cursor_token,
        "item_index": item.item_index,
        "scope_json": deepcopy(item.scope_json),
        "page_param": item.page_param,
        "cursor_param": item.cursor_param,
    }


def _locator_payloads(
    item: ObservedCandidate, *, endpoint_id: str
) -> tuple[tuple[str, dict[str, Any], int], ...]:
    payloads: list[tuple[str, dict[str, Any], int]] = []
    if item.detail_url:
        payloads.append(
            (
                LocatorType.DETAIL_URL.value,
                {"url": item.detail_url, "normalized_url": item.detail_url},
                10,
            )
        )
    if item.canonical_url and item.canonical_url != item.detail_url:
        payloads.append(
            (
                LocatorType.CANONICAL_URL.value,
                {"url": item.canonical_url, "normalized_url": item.canonical_url},
                20,
            )
        )
    if item.api_resource_url:
        payloads.append(
            (
                LocatorType.API_RESOURCE.value,
                {"url": item.api_resource_url, "external_job_id": item.external_job_id},
                15,
            )
        )
    payloads.append(
        (
            LocatorType.LISTING_POSITION.value,
            {
                "endpoint_id": endpoint_id,
                "listing_url": item.listing_url,
                "filters": deepcopy(item.scope_json),
                "page_no": item.page_no,
                "cursor_token": item.cursor_token,
                "item_index": item.item_index,
                "item_key": item.source_job_key,
                "page_param": item.page_param,
                "cursor_param": item.cursor_param,
            },
            60,
        )
    )
    if item.scope_json:
        payloads.append(
            (
                LocatorType.CATEGORY_PATH.value,
                {
                    "endpoint_id": endpoint_id,
                    "entry_url": item.listing_url,
                    "filters": deepcopy(item.scope_json),
                },
                70,
            )
        )
    return tuple(payloads)


def _locator_fingerprint(locator_json: dict[str, Any]) -> str:
    serialized = json.dumps(
        locator_json,
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
    )
    return sha256(serialized.encode()).hexdigest()


def _stable_id(prefix: str, *parts: str) -> str:
    digest = sha256("\x1f".join(parts).encode()).hexdigest()[:32]
    return f"{prefix}_{digest}"


def _page_commit_key(
    *,
    endpoint_id: str,
    checkpoint_json: dict[str, Any],
) -> str:
    identity = {
        "endpoint_id": endpoint_id,
        "url": checkpoint_json.get("url"),
        "page_no": checkpoint_json.get("page_no"),
        "cursor_token": checkpoint_json.get("cursor_token"),
    }
    serialized = json.dumps(
        identity,
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
    )
    return sha256(serialized.encode()).hexdigest()


def _fully_scanned_endpoint_ids(stats_json: dict[str, Any]) -> tuple[str, ...]:
    endpoint_stats = stats_json.get("endpoints")
    if not isinstance(endpoint_stats, list):
        return ()
    endpoint_ids: list[str] = []
    for stats in endpoint_stats:
        if not isinstance(stats, dict):
            continue
        endpoint_id = _optional_str(stats.get("endpoint_id"))
        if (
            endpoint_id is None
            or stats.get("status") != "succeeded"
            or stats.get("listing_exhausted") is not True
            or stats.get("repeated_page") is True
            or stats.get("stopped_by_known_streak") is True
            or _nonnegative_int(stats.get("invalid_items")) not in {0}
        ):
            continue
        total_available = _nonnegative_int(stats.get("total_available"))
        items = _nonnegative_int(stats.get("items"))
        if total_available is not None and (items is None or items < total_available):
            continue
        endpoint_ids.append(endpoint_id)
    return tuple(dict.fromkeys(endpoint_ids))


def _clear_run_lease(run: CrawlRun) -> None:
    run.locked_by = None
    run.locked_until = None


def _clear_candidate_lease(candidate: JobCandidate) -> None:
    candidate.locked_by = None
    candidate.locked_until = None


def _optional_str(value: object) -> str | None:
    return value if isinstance(value, str) and value else None


def _optional_int(value: object) -> int | None:
    return value if isinstance(value, int) and not isinstance(value, bool) else None


__all__ = [
    "BindingLocatorContext",
    "CandidateClaim",
    "CandidateImportOutcome",
    "CrawlRunClaim",
    "CrawlRunRecord",
    "DiscoveredJobPreview",
    "DiscoveryRunRecord",
    "DiscoveryRunContext",
    "DiscoveryRecord",
    "EndpointInput",
    "EndpointRecord",
    "LocatorRecord",
    "ObservedCandidate",
    "PagePersistenceResult",
    "SourceDiscoveryRepository",
]
