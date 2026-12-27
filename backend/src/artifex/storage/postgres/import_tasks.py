from collections.abc import Sequence
from copy import deepcopy
from dataclasses import dataclass
from datetime import UTC, datetime
from decimal import Decimal
from typing import Any

from sqlalchemy import (
    String,
    and_,
    case,
    column,
    func,
    or_,
    select,
    true,
    update,
    values,
)
from sqlalchemy.ext.asyncio import AsyncSession

from artifex.evaluation.job_comprehensive_quality import (
    JobComprehensiveEvaluationResult,
    JobQualityScoreSummary,
    StatusObservationInput,
    summarize_current_job_quality,
)
from artifex.models.data_source import DataSource
from artifex.models.import_task import (
    CleanedJobPosting,
    ImportItemStatus,
    ImportReviewStatus,
    ImportTask,
    ImportTaskOrigin,
    ImportTaskItem,
    RawJobPosting,
    TaskStatus,
)
from artifex.models.job_quality import JobQualityEvaluation
from artifex.models.job_comprehensive_quality import JobStatusObservation
from artifex.models.base import DEFAULT_WORKSPACE_ID
from artifex.models.source_discovery import CandidateStatus, JobCandidate
from artifex.storage.postgres.sql_dialect import acquire_transaction_locks, is_mysql


_TERMINAL_TASK_STATUSES = {
    TaskStatus.SUCCEEDED.value,
    TaskStatus.FAILED.value,
    TaskStatus.CANCELLED.value,
}
_ACTIVE_TASK_STATUSES = {
    TaskStatus.PENDING.value,
    TaskStatus.RUNNING.value,
}
_CANCELLABLE_ITEM_STATUSES = {
    ImportItemStatus.PENDING_REVIEW.value,
    ImportItemStatus.ACCEPTED.value,
    ImportItemStatus.PROCESSING.value,
}
_CANCELLABLE_CANDIDATE_STATUSES = (
    CandidateStatus.APPROVED.value,
    CandidateStatus.QUEUED.value,
    CandidateStatus.FETCHING.value,
    CandidateStatus.RETRYABLE_FAILED.value,
)
_CONTENT_HASH_LOCK_BATCH_SIZE = 1000


def _review_ready_clause():
    return or_(
        and_(
            ImportTask.origin == ImportTaskOrigin.MANUAL.value,
            ImportTask.review_status == ImportReviewStatus.NOT_REQUIRED.value,
        ),
        and_(
            ImportTask.origin == ImportTaskOrigin.DISCOVERY.value,
            ImportTask.review_status == ImportReviewStatus.APPROVED.value,
        ),
    )


def _cancellable_task_clause():
    return or_(
        and_(
            ImportTask.origin == ImportTaskOrigin.MANUAL.value,
            ImportTask.review_status == ImportReviewStatus.NOT_REQUIRED.value,
        ),
        and_(
            ImportTask.origin == ImportTaskOrigin.DISCOVERY.value,
            ImportTask.review_status.in_(
                (
                    ImportReviewStatus.PREPARING.value,
                    ImportReviewStatus.APPROVED.value,
                )
            ),
        ),
    )


@dataclass(frozen=True, slots=True)
class ImportWorkItem:
    item_id: int
    raw_posting_id: str
    source_id: str
    external_id: str
    cleaned_posting_id: str
    cleaning_result: dict[str, Any]
    content_hash: str = ""


@dataclass(frozen=True, slots=True)
class ImportTaskClaim:
    task_id: str
    attempt_count: int
    reclaimed: bool
    workspace_id: str = DEFAULT_WORKSPACE_ID


@dataclass(frozen=True, slots=True)
class ClaimedImportWorkItem:
    item_id: int
    task_id: str
    raw_posting_id: str
    source_id: str
    external_id: str
    cleaned_posting_id: str
    cleaning_result: dict[str, Any]
    content_hash: str
    worker_id: str
    attempt_count: int
    reclaimed: bool
    import_origin: str = ImportTaskOrigin.MANUAL.value
    candidate_id: str | None = None
    discovery_run_id: str | None = None
    base_revision_id: str | None = None
    title: str = ""
    company: str | None = None
    location: str | None = None
    raw_text: str = ""
    source_url: str | None = None
    raw_content_hash: str = ""
    published_at: datetime | None = None
    collected_at: datetime | None = None
    source_name: str | None = None
    source_type: str | None = None
    canonical_raw_posting_id: str | None = None
    dedup_status: str = "canonical"


@dataclass(frozen=True, slots=True)
class ImportRerunItem:
    raw_posting_id: str
    external_id: str


@dataclass(frozen=True, slots=True)
class ImportReprocessablePosting:
    raw_posting_id: str
    source_id: str
    external_id: str


ImportTaskItemQualityScoresRecord = JobQualityScoreSummary


@dataclass(frozen=True, slots=True)
class ImportTaskItemRecord:
    item_id: int
    raw_posting_id: str | None
    external_id: str
    title: str | None
    status: str
    error_code: str | None
    error_message: str | None
    created_at: datetime
    updated_at: datetime
    quality_scores: ImportTaskItemQualityScoresRecord | None = None
    candidate_id: str | None = None
    location: str | None = None
    source_url: str | None = None
    published_at: datetime | None = None


class ImportTaskRepository:
    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def source_exists(self, source_id: str) -> bool:
        return await self._session.get(DataSource, source_id) is not None

    async def terminal_task_ids(self, task_ids: list[str]) -> set[str]:
        if not task_ids:
            return set()
        result = await self._session.scalars(
            select(ImportTask.task_id).where(
                ImportTask.task_id.in_(set(task_ids)),
                ImportTask.status.in_(_TERMINAL_TASK_STATUSES),
            )
        )
        return {str(task_id) for task_id in result.all()}

    async def existing_external_ids(
        self,
        source_id: str,
        external_ids: list[str],
    ) -> set[str]:
        result = await self._session.scalars(
            select(RawJobPosting.external_id).where(
                RawJobPosting.source_id == source_id,
                RawJobPosting.external_id.in_(external_ids),
            )
        )
        return set(result.all())

    async def lock_content_hashes(self, content_hashes: list[str]) -> None:
        lock_names = tuple(
            f"artifex:cleaned-content:{content_hash}"
            for content_hash in sorted(set(content_hashes))
        )
        if is_mysql(self._session):
            await acquire_transaction_locks(self._session, lock_names)
            return
        for offset in range(0, len(lock_names), _CONTENT_HASH_LOCK_BATCH_SIZE):
            lock_rows = values(
                column("lock_name", String),
                name="content_hash_locks",
            ).data(
                (lock_name,)
                for lock_name in lock_names[
                    offset : offset + _CONTENT_HASH_LOCK_BATCH_SIZE
                ]
            )
            ordered_locks = (
                select(lock_rows.c.lock_name)
                .order_by(lock_rows.c.lock_name)
                .subquery()
            )
            await self._session.execute(
                select(
                    func.pg_advisory_xact_lock(
                        func.hashtextextended(ordered_locks.c.lock_name, 0)
                    )
                ).select_from(ordered_locks)
            )

    async def canonical_raw_posting_ids_by_content_hashes(
        self,
        content_hashes: list[str],
    ) -> dict[str, str]:
        if not content_hashes:
            return {}
        rows = await self._session.execute(
            select(
                CleanedJobPosting.content_hash,
                CleanedJobPosting.raw_posting_id,
            )
            .where(
                CleanedJobPosting.content_hash.in_(content_hashes),
                CleanedJobPosting.canonical_raw_posting_id.is_(None),
            )
            .order_by(CleanedJobPosting.created_at.asc())
        )
        canonical_by_hash: dict[str, str] = {}
        for row in rows:
            canonical_by_hash.setdefault(row.content_hash, row.raw_posting_id)
        return canonical_by_hash

    def add_task(self, task: ImportTask) -> None:
        self._session.add(task)

    def add_raw_postings(self, raw_postings: list[RawJobPosting]) -> None:
        self._session.add_all(raw_postings)

    def add_cleaned_postings(self, cleaned_postings: list[CleanedJobPosting]) -> None:
        self._session.add_all(cleaned_postings)

    def add_task_items(self, task_items: list[ImportTaskItem]) -> None:
        self._session.add_all(task_items)

    async def flush(self) -> None:
        await self._session.flush()

    async def get(self, task_id: str) -> ImportTask | None:
        return await self._session.scalar(
            select(ImportTask).where(
                ImportTask.task_id == task_id,
                ImportTask.deleted_at.is_(None),
            )
        )

    async def soft_delete_all(self, *, deleted_at: datetime) -> int:
        """Hide every visible run without interrupting background processing."""
        result = await self._session.execute(
            update(ImportTask)
            .where(ImportTask.deleted_at.is_(None))
            .values(deleted_at=deleted_at)
        )
        return int(result.rowcount or 0)

    async def cancel_tasks(
        self,
        task_ids: Sequence[str],
        *,
        now: datetime,
    ) -> list[str]:
        """Cancel queued/active import tasks and release their item work.

        The task row is locked before its items, matching the worker's claim
        order. This makes cancellation linearizable with task and item claims:
        either the worker owns the item first, or cancellation marks it before
        the worker can persist an outcome.
        """
        normalized_ids = tuple(dict.fromkeys(task_ids))
        if not normalized_ids:
            return []

        tasks = list(
            (
                await self._session.scalars(
                    select(ImportTask)
                    .where(
                        ImportTask.task_id.in_(normalized_ids),
                        ImportTask.deleted_at.is_(None),
                        ImportTask.status.in_(_ACTIVE_TASK_STATUSES),
                        _cancellable_task_clause(),
                    )
                    .order_by(ImportTask.task_id.asc())
                    .with_for_update()
                )
            ).all()
        )
        if not tasks:
            return []

        task_by_id = {task.task_id: task for task in tasks}
        # Keep the response stable and aligned with the caller's selection
        # order; PostgreSQL does not guarantee the order of a locked query.
        cancelled_ids = [
            task_id for task_id in normalized_ids if task_id in task_by_id
        ]
        for task in task_by_id.values():
            task.status = TaskStatus.CANCELLED.value
            task.progress = Decimal("1")
            task.message = "导入任务已取消，未处理的岗位不会继续导入"
            task.finished_at = now
            task.locked_by = None
            task.locked_until = None
            task.updated_at = now

        items = list(
            (
                await self._session.scalars(
                    select(ImportTaskItem)
                    .where(
                        ImportTaskItem.task_id.in_(cancelled_ids),
                        ImportTaskItem.status.in_(_CANCELLABLE_ITEM_STATUSES),
                    )
                    .with_for_update()
                )
            ).all()
        )
        for item in items:
            item.status = ImportItemStatus.REJECTED.value
            item.error_code = "IMPORT_TASK_CANCELLED"
            item.error_message = "导入任务已取消，岗位未导入"
            item.locked_by = None
            item.locked_until = None
            item.finished_at = now
            item.updated_at = now

        raw_posting_ids = [
            item.raw_posting_id
            for item in items
            if item.raw_posting_id is not None
        ]
        if raw_posting_ids:
            await self._session.execute(
                update(RawJobPosting)
                .where(
                    RawJobPosting.raw_posting_id.in_(raw_posting_ids),
                    RawJobPosting.processing_status.in_(
                        (
                            TaskStatus.PENDING.value,
                            TaskStatus.RUNNING.value,
                        )
                    ),
                )
                .values(
                    processing_status=TaskStatus.CANCELLED.value,
                    updated_at=now,
                )
                .execution_options(synchronize_session=False)
            )

        await self._session.execute(
            update(JobCandidate)
            .where(
                JobCandidate.import_task_id.in_(cancelled_ids),
                JobCandidate.candidate_status.in_(
                    _CANCELLABLE_CANDIDATE_STATUSES
                ),
            )
            .values(
                candidate_status=CandidateStatus.DISMISSED.value,
                next_retry_at=None,
                last_error="导入任务已取消，岗位未导入",
                locked_by=None,
                locked_until=None,
                updated_at=now,
            )
            .execution_options(synchronize_session=False)
        )
        return cancelled_ids

    async def get_discovery_item_for_update(
        self,
        *,
        task_id: str,
        candidate_id: str,
    ) -> tuple[ImportTask, ImportTaskItem] | None:
        row = (
            await self._session.execute(
                select(ImportTask, ImportTaskItem)
                .join(
                    ImportTaskItem,
                    ImportTaskItem.task_id == ImportTask.task_id,
                )
                .where(
                    ImportTask.task_id == task_id,
                    ImportTaskItem.candidate_id == candidate_id,
                )
                .with_for_update(of=(ImportTask, ImportTaskItem))
            )
        ).one_or_none()
        if row is None:
            return None
        return row[0], row[1]

    async def list_rerunnable_items(
        self,
        task_id: str,
        *,
        status: str | None = None,
    ) -> list[ImportRerunItem]:
        filters = [ImportTaskItem.task_id == task_id]
        if status is not None:
            filters.append(ImportTaskItem.status == status)
        rows = await self._session.execute(
            select(
                ImportTaskItem.raw_posting_id,
                ImportTaskItem.external_id,
            )
            .join(
                RawJobPosting,
                RawJobPosting.raw_posting_id == ImportTaskItem.raw_posting_id,
            )
            .join(
                CleanedJobPosting,
                CleanedJobPosting.raw_posting_id == RawJobPosting.raw_posting_id,
            )
            .where(*filters)
            .order_by(ImportTaskItem.item_id.asc())
        )
        return [
            ImportRerunItem(
                raw_posting_id=row.raw_posting_id,
                external_id=row.external_id,
            )
            for row in rows.all()
        ]

    async def get_reprocessable_posting(
        self,
        raw_posting_id: str,
    ) -> ImportReprocessablePosting | None:
        row = (
            await self._session.execute(
                select(
                    RawJobPosting.raw_posting_id,
                    RawJobPosting.source_id,
                    RawJobPosting.external_id,
                )
                .join(
                    CleanedJobPosting,
                    CleanedJobPosting.raw_posting_id == RawJobPosting.raw_posting_id,
                )
                .where(RawJobPosting.raw_posting_id == raw_posting_id)
                .limit(1)
            )
        ).one_or_none()
        if row is None:
            return None
        return ImportReprocessablePosting(
            raw_posting_id=str(row.raw_posting_id),
            source_id=str(row.source_id),
            external_id=str(row.external_id),
        )

    async def list_items(
        self,
        task_id: str,
        *,
        page: int,
        page_size: int,
        status: str | None,
    ) -> tuple[list[ImportTaskItemRecord], int]:
        query_as_of = datetime.now(UTC)
        filters = [ImportTaskItem.task_id == task_id]
        if status is not None:
            filters.append(ImportTaskItem.status == status)

        total = await self._session.scalar(
            select(func.count()).select_from(ImportTaskItem).where(*filters)
        )
        latest_quality = (
            select(
                JobQualityEvaluation.evaluation_id,
                JobQualityEvaluation.evaluation_result,
            )
            .where(
                JobQualityEvaluation.raw_posting_id == RawJobPosting.raw_posting_id,
                JobQualityEvaluation.workspace_id == RawJobPosting.workspace_id,
                JobQualityEvaluation.score_scope == "as_of_comprehensive",
            )
            .order_by(
                JobQualityEvaluation.score_as_of.desc(),
                JobQualityEvaluation.created_at.desc(),
                JobQualityEvaluation.evaluation_id.desc(),
            )
            .limit(1)
            .correlate(RawJobPosting)
            .lateral("latest_job_quality")
        )
        latest_status = (
            select(
                JobStatusObservation.observation_id,
                JobStatusObservation.observed_status,
                JobStatusObservation.observed_at,
                JobStatusObservation.confidence,
            )
            .where(
                JobStatusObservation.raw_posting_id == RawJobPosting.raw_posting_id,
                JobStatusObservation.workspace_id == RawJobPosting.workspace_id,
                JobStatusObservation.observed_at <= query_as_of,
            )
            .order_by(
                JobStatusObservation.observed_at.desc(),
                JobStatusObservation.created_at.desc(),
                JobStatusObservation.observation_id.desc(),
            )
            .limit(1)
            .correlate(RawJobPosting)
            .lateral("latest_job_status")
        )
        rows = await self._session.execute(
            select(
                ImportTaskItem.item_id,
                ImportTaskItem.raw_posting_id,
                ImportTaskItem.candidate_id,
                ImportTaskItem.external_id,
                func.coalesce(
                    RawJobPosting.title,
                    JobCandidate.observed_title,
                ).label("title"),
                func.coalesce(
                    RawJobPosting.location,
                    JobCandidate.observed_location,
                ).label("location"),
                func.coalesce(
                    RawJobPosting.source_url,
                    JobCandidate.observed_detail_url,
                ).label("source_url"),
                ImportTaskItem.status,
                ImportTaskItem.error_code,
                ImportTaskItem.error_message,
                ImportTaskItem.created_at,
                ImportTaskItem.updated_at,
                latest_quality.c.evaluation_id,
                latest_quality.c.evaluation_result,
                func.coalesce(
                    RawJobPosting.published_at,
                    JobCandidate.observed_date_posted,
                ).label("published_at"),
                RawJobPosting.collected_at,
                DataSource.source_type,
                latest_status.c.observation_id.label("status_observation_id"),
                latest_status.c.observed_status,
                latest_status.c.observed_at.label("status_observed_at"),
                latest_status.c.confidence.label("status_confidence"),
            )
            .outerjoin(
                RawJobPosting,
                RawJobPosting.raw_posting_id == ImportTaskItem.raw_posting_id,
            )
            .outerjoin(
                JobCandidate,
                JobCandidate.candidate_id == ImportTaskItem.candidate_id,
            )
            .outerjoin(DataSource, DataSource.source_id == RawJobPosting.source_id)
            .outerjoin(latest_quality, true())
            .outerjoin(latest_status, true())
            .where(*filters)
            .order_by(ImportTaskItem.item_id.asc())
            .offset((page - 1) * page_size)
            .limit(page_size)
        )
        return (
            [
                ImportTaskItemRecord(
                    item_id=row.item_id,
                    raw_posting_id=row.raw_posting_id,
                    candidate_id=row.candidate_id,
                    external_id=row.external_id,
                    title=row.title,
                    location=row.location,
                    source_url=row.source_url,
                    published_at=row.published_at,
                    status=row.status,
                    error_code=row.error_code,
                    error_message=row.error_message,
                    created_at=row.created_at,
                    updated_at=row.updated_at,
                    quality_scores=_quality_scores_record(
                        row,
                        query_as_of=query_as_of,
                    ),
                )
                for row in rows.all()
            ],
            int(total or 0),
        )

    async def claim_next_task(
        self,
        *,
        worker_id: str,
        now: datetime,
        locked_until: datetime,
    ) -> ImportTaskClaim | None:
        review_ready = _review_ready_clause()
        task = await self._session.scalar(
            select(ImportTask)
            .where(
                or_(
                    and_(
                        ImportTask.status == TaskStatus.PENDING.value,
                        review_ready,
                    ),
                    and_(
                        ImportTask.status == TaskStatus.RUNNING.value,
                        review_ready,
                        or_(
                            ImportTask.locked_until.is_(None),
                            ImportTask.locked_until <= now,
                        ),
                    ),
                )
            )
            # Human-approved discovery work has already crossed an explicit
            # decision boundary, so finish that path before ordinary FIFO work.
            .order_by(
                case(
                    (
                        and_(
                            ImportTask.origin
                            == ImportTaskOrigin.DISCOVERY.value,
                            ImportTask.review_status
                            == ImportReviewStatus.APPROVED.value,
                        ),
                        0,
                    ),
                    else_=1,
                ).asc(),
                ImportTask.created_at.asc(),
                ImportTask.task_id.asc(),
            )
            .with_for_update(skip_locked=True)
            .limit(1)
        )
        if task is None:
            return None

        reclaimed = task.status == TaskStatus.RUNNING.value
        await self.requeue_expired_processing_items(
            task.task_id,
            now=now,
        )
        task.status = TaskStatus.RUNNING.value
        task.message = "正在执行 LLM 岗位结构化抽取与 JD 评分"
        task.locked_by = worker_id
        task.locked_until = locked_until
        task.attempt_count = int(task.attempt_count or 0) + 1
        task.started_at = task.started_at or now
        task.finished_at = None
        task.updated_at = now
        return ImportTaskClaim(
            task_id=task.task_id,
            attempt_count=task.attempt_count,
            reclaimed=reclaimed,
            workspace_id=task.workspace_id or DEFAULT_WORKSPACE_ID,
        )

    async def release_task_claim(
        self,
        task_id: str,
        *,
        worker_id: str,
        attempt_count: int,
        now: datetime,
    ) -> bool:
        """Release only the exact running claim acquired by this worker."""
        task = await self._session.scalar(
            select(ImportTask)
            .where(
                ImportTask.task_id == task_id,
                ImportTask.status == TaskStatus.RUNNING.value,
                ImportTask.locked_by == worker_id,
                ImportTask.attempt_count == attempt_count,
            )
            .with_for_update()
        )
        if task is None:
            return False

        task.status = TaskStatus.PENDING.value
        task.message = "Worker 前置检查失败，已释放任务等待重试"
        task.locked_by = None
        task.locked_until = None
        task.finished_at = None
        task.updated_at = now
        return True

    async def renew_task_lease(
        self,
        task_id: str,
        *,
        worker_id: str,
        attempt_count: int,
        now: datetime,
        locked_until: datetime,
    ) -> bool:
        result = await self._session.execute(
            update(ImportTask)
            .where(
                ImportTask.task_id == task_id,
                ImportTask.status == TaskStatus.RUNNING.value,
                ImportTask.locked_by == worker_id,
                ImportTask.attempt_count == attempt_count,
                ImportTask.locked_until > now,
            )
            .values(
                locked_until=locked_until,
                updated_at=now,
            )
        )
        return result.rowcount == 1

    async def list_processable_items(self, task_id: str) -> list[ImportWorkItem]:
        rows = await self._session.execute(
            select(
                ImportTaskItem.item_id,
                RawJobPosting.raw_posting_id,
                RawJobPosting.source_id,
                RawJobPosting.external_id,
                CleanedJobPosting.cleaned_posting_id,
                CleanedJobPosting.content_hash,
                CleanedJobPosting.cleaning_result,
            )
            .join(
                RawJobPosting,
                RawJobPosting.raw_posting_id == ImportTaskItem.raw_posting_id,
            )
            .join(
                CleanedJobPosting,
                CleanedJobPosting.raw_posting_id == RawJobPosting.raw_posting_id,
            )
            .join(
                ImportTask,
                and_(
                    ImportTask.task_id == ImportTaskItem.task_id,
                    ImportTask.workspace_id == ImportTaskItem.workspace_id,
                ),
            )
            .where(
                ImportTaskItem.task_id == task_id,
                ImportTaskItem.status == ImportItemStatus.ACCEPTED.value,
                ImportTask.status.in_(_ACTIVE_TASK_STATUSES),
                _review_ready_clause(),
            )
            .order_by(ImportTaskItem.item_id.asc())
        )
        return [
            ImportWorkItem(
                item_id=row.item_id,
                raw_posting_id=row.raw_posting_id,
                source_id=row.source_id,
                external_id=row.external_id,
                cleaned_posting_id=row.cleaned_posting_id,
                content_hash=row.content_hash,
                cleaning_result=row.cleaning_result,
            )
            for row in rows.all()
        ]

    async def requeue_expired_processing_items(
        self,
        task_id: str,
        *,
        now: datetime,
    ) -> int:
        """Return expired processing items to the accepted state for retry."""
        result = await self._session.scalars(
            select(ImportTaskItem)
            .where(
                ImportTaskItem.task_id == task_id,
                ImportTaskItem.status == ImportItemStatus.PROCESSING.value,
                or_(
                    ImportTaskItem.locked_until.is_(None),
                    ImportTaskItem.locked_until <= now,
                ),
            )
            .order_by(ImportTaskItem.item_id.asc())
            .with_for_update()
        )
        items = list(result.all())
        raw_posting_ids = {
            item.raw_posting_id for item in items if item.raw_posting_id is not None
        }
        for item in items:
            item.status = ImportItemStatus.ACCEPTED.value
            item.error_code = None
            item.error_message = None
            item.locked_by = None
            item.locked_until = None
            item.finished_at = None
            item.updated_at = now
        if raw_posting_ids:
            await self._session.execute(
                update(RawJobPosting)
                .where(RawJobPosting.raw_posting_id.in_(raw_posting_ids))
                .values(processing_status=TaskStatus.PENDING.value)
            )
        return len(items)

    async def claim_item(
        self,
        *,
        task_id: str,
        item_id: int,
        worker_id: str,
        now: datetime,
        locked_until: datetime,
    ) -> ClaimedImportWorkItem | None:
        row = (
            await self._session.execute(
                select(
                    ImportTaskItem,
                    RawJobPosting,
                    CleanedJobPosting,
                    DataSource,
                    ImportTask,
                    JobCandidate.crawl_run_id.label("candidate_discovery_run_id"),
                )
                .join(
                    ImportTask,
                    and_(
                        ImportTask.task_id == ImportTaskItem.task_id,
                        ImportTask.workspace_id == ImportTaskItem.workspace_id,
                    ),
                )
                .join(
                    RawJobPosting,
                    RawJobPosting.raw_posting_id == ImportTaskItem.raw_posting_id,
                )
                .join(
                    CleanedJobPosting,
                    CleanedJobPosting.raw_posting_id == RawJobPosting.raw_posting_id,
                )
                .join(
                    DataSource,
                    DataSource.source_id == RawJobPosting.source_id,
                )
                .outerjoin(
                    JobCandidate,
                    and_(
                        JobCandidate.candidate_id == ImportTaskItem.candidate_id,
                        JobCandidate.workspace_id == ImportTaskItem.workspace_id,
                    ),
                )
                .where(
                    ImportTaskItem.task_id == task_id,
                    ImportTaskItem.item_id == item_id,
                    ImportTask.status.in_(_ACTIVE_TASK_STATUSES),
                    _review_ready_clause(),
                    or_(
                        ImportTaskItem.status == ImportItemStatus.ACCEPTED.value,
                        and_(
                            ImportTaskItem.status == ImportItemStatus.PROCESSING.value,
                            or_(
                                ImportTaskItem.locked_until.is_(None),
                                ImportTaskItem.locked_until <= now,
                            ),
                        ),
                    ),
                )
                .with_for_update(
                    of=ImportTaskItem,
                    skip_locked=True,
                )
            )
        ).one_or_none()
        if row is None:
            return None

        (
            item,
            raw_posting,
            cleaned_posting,
            data_source,
            task,
            candidate_discovery_run_id,
        ) = row
        reclaimed = item.status == ImportItemStatus.PROCESSING.value
        item.status = ImportItemStatus.PROCESSING.value
        item.error_code = None
        item.error_message = None
        item.locked_by = worker_id
        item.locked_until = locked_until
        item.attempt_count = int(item.attempt_count or 0) + 1
        item.started_at = now
        item.finished_at = None
        item.updated_at = now
        raw_posting.processing_status = TaskStatus.RUNNING.value
        return ClaimedImportWorkItem(
            item_id=item.item_id,
            task_id=item.task_id,
            raw_posting_id=raw_posting.raw_posting_id,
            source_id=raw_posting.source_id,
            external_id=raw_posting.external_id,
            cleaned_posting_id=cleaned_posting.cleaned_posting_id,
            cleaning_result=deepcopy(cleaned_posting.cleaning_result),
            content_hash=cleaned_posting.content_hash,
            worker_id=worker_id,
            attempt_count=item.attempt_count,
            reclaimed=reclaimed,
            import_origin=task.origin,
            candidate_id=item.candidate_id,
            discovery_run_id=candidate_discovery_run_id or task.discovery_run_id,
            title=raw_posting.title,
            company=raw_posting.company,
            location=raw_posting.location,
            raw_text=raw_posting.raw_text,
            source_url=raw_posting.source_url,
            raw_content_hash=raw_posting.content_hash,
            published_at=raw_posting.published_at,
            collected_at=raw_posting.collected_at,
            source_name=data_source.name,
            source_type=data_source.source_type,
            canonical_raw_posting_id=cleaned_posting.canonical_raw_posting_id,
            dedup_status=cleaned_posting.dedup_status,
        )

    async def renew_item_lease(
        self,
        *,
        item_id: int,
        worker_id: str,
        attempt_count: int,
        now: datetime,
        locked_until: datetime,
    ) -> bool:
        result = await self._session.execute(
            update(ImportTaskItem)
            .where(
                ImportTaskItem.item_id == item_id,
                ImportTaskItem.status == ImportItemStatus.PROCESSING.value,
                ImportTaskItem.locked_by == worker_id,
                ImportTaskItem.attempt_count == attempt_count,
                ImportTaskItem.locked_until > now,
            )
            .values(
                locked_until=locked_until,
                updated_at=now,
            )
        )
        return result.rowcount == 1

    async def lock_active_item_claim(
        self,
        *,
        item_id: int,
        worker_id: str,
        attempt_count: int,
        now: datetime,
    ) -> bool:
        item = await self._session.scalar(
            select(ImportTaskItem)
            .join(
                ImportTask,
                and_(
                    ImportTask.task_id == ImportTaskItem.task_id,
                    ImportTask.workspace_id == ImportTaskItem.workspace_id,
                ),
            )
            .where(
                ImportTaskItem.item_id == item_id,
                ImportTask.status == TaskStatus.RUNNING.value,
                ImportTaskItem.status == ImportItemStatus.PROCESSING.value,
                ImportTaskItem.locked_by == worker_id,
                ImportTaskItem.attempt_count == attempt_count,
                ImportTaskItem.locked_until > now,
            )
            .with_for_update(of=ImportTaskItem)
        )
        return item is not None

    async def release_item_claim(
        self,
        *,
        item_id: int,
        worker_id: str,
        attempt_count: int,
        now: datetime,
    ) -> bool:
        item = await self._session.scalar(
            select(ImportTaskItem)
            .where(
                ImportTaskItem.item_id == item_id,
                ImportTaskItem.status == ImportItemStatus.PROCESSING.value,
                ImportTaskItem.locked_by == worker_id,
                ImportTaskItem.attempt_count == attempt_count,
            )
            .with_for_update()
        )
        if item is None:
            return False
        item.status = ImportItemStatus.ACCEPTED.value
        item.error_code = None
        item.error_message = None
        item.locked_by = None
        item.locked_until = None
        item.finished_at = None
        item.updated_at = now
        if item.raw_posting_id is not None:
            raw_posting = await self._session.get(
                RawJobPosting,
                item.raw_posting_id,
            )
            if raw_posting is not None:
                raw_posting.processing_status = TaskStatus.PENDING.value
        return True

    async def record_item_outcome(
        self,
        *,
        item_id: int,
        raw_posting_id: str,
        worker_id: str,
        attempt_count: int,
        succeeded: bool,
        now: datetime,
        error_code: str | None = None,
        error_message: str | None = None,
    ) -> bool:
        item = await self._session.scalar(
            select(ImportTaskItem)
            .join(
                ImportTask,
                and_(
                    ImportTask.task_id == ImportTaskItem.task_id,
                    ImportTask.workspace_id == ImportTaskItem.workspace_id,
                ),
            )
            .where(
                ImportTaskItem.item_id == item_id,
                ImportTask.status == TaskStatus.RUNNING.value,
                ImportTaskItem.status == ImportItemStatus.PROCESSING.value,
                ImportTaskItem.locked_by == worker_id,
                ImportTaskItem.attempt_count == attempt_count,
            )
            .with_for_update(of=ImportTaskItem)
        )
        raw_posting = await self._session.get(RawJobPosting, raw_posting_id)
        if item is None or raw_posting is None:
            raise LookupError("导入任务明细或原始岗位不存在")
        if (
            item.status != ImportItemStatus.PROCESSING.value
            or item.locked_by != worker_id
            or item.attempt_count != attempt_count
        ):
            return False

        item.status = (
            ImportItemStatus.SUCCEEDED.value
            if succeeded
            else ImportItemStatus.FAILED.value
        )
        item.error_code = error_code
        item.error_message = error_message
        item.locked_by = None
        item.locked_until = None
        item.finished_at = now
        item.updated_at = now
        raw_posting.processing_status = (
            TaskStatus.SUCCEEDED.value if succeeded else TaskStatus.FAILED.value
        )
        return True

    async def record_processing_failure(
        self,
        *,
        item_id: int,
        raw_posting_id: str,
        worker_id: str,
        attempt_count: int,
        now: datetime,
        error_code: str,
        error_message: str,
    ) -> bool:
        """Fail an active item without overwriting an existing terminal outcome."""
        item = await self._session.scalar(
            select(ImportTaskItem)
            .join(
                ImportTask,
                and_(
                    ImportTask.task_id == ImportTaskItem.task_id,
                    ImportTask.workspace_id == ImportTaskItem.workspace_id,
                ),
            )
            .where(
                ImportTaskItem.item_id == item_id,
                ImportTask.status == TaskStatus.RUNNING.value,
                ImportTaskItem.status == ImportItemStatus.PROCESSING.value,
                ImportTaskItem.locked_by == worker_id,
                ImportTaskItem.attempt_count == attempt_count,
                ImportTaskItem.locked_until > now,
            )
            .with_for_update(of=ImportTaskItem)
        )
        raw_posting = await self._session.get(RawJobPosting, raw_posting_id)
        if item is None or raw_posting is None:
            return False

        item.status = ImportItemStatus.FAILED.value
        item.error_code = error_code
        item.error_message = error_message
        item.locked_by = None
        item.locked_until = None
        item.finished_at = now
        item.updated_at = now
        raw_posting.processing_status = TaskStatus.FAILED.value
        return True

    async def refresh_task_progress(
        self,
        task_id: str,
        *,
        now: datetime | None = None,
    ) -> bool:
        """Refresh counters and report only the first transition to terminal."""
        current_time = now or datetime.now(UTC)
        task = await self._session.scalar(
            select(ImportTask).where(ImportTask.task_id == task_id).with_for_update()
        )
        if task is None:
            raise LookupError("导入任务不存在")
        if task.status in _TERMINAL_TASK_STATUSES:
            return False
        review_ready = (
            task.origin == ImportTaskOrigin.MANUAL.value
            and task.review_status == ImportReviewStatus.NOT_REQUIRED.value
        ) or (
            task.origin == ImportTaskOrigin.DISCOVERY.value
            and task.review_status == ImportReviewStatus.APPROVED.value
        )
        if not review_ready:
            return False

        processed_count = int(
            await self._session.scalar(
                select(func.count())
                .select_from(ImportTaskItem)
                .where(
                    ImportTaskItem.task_id == task_id,
                    ImportTaskItem.status.in_(
                        (
                            ImportItemStatus.SUCCEEDED.value,
                            ImportItemStatus.FAILED.value,
                        )
                    ),
                )
            )
            or 0
        )
        failed_count = int(
            await self._session.scalar(
                select(func.count())
                .select_from(ImportTaskItem)
                .where(
                    ImportTaskItem.task_id == task_id,
                    ImportTaskItem.status == ImportItemStatus.FAILED.value,
                )
            )
            or 0
        )
        task.processed_count = processed_count
        task.failed_count = failed_count
        task.updated_at = current_time

        if task.accepted_count == 0 or processed_count >= task.accepted_count:
            task.progress = Decimal("1")
            task.finished_at = current_time
            task.locked_by = None
            task.locked_until = None
            if task.accepted_count > 0 and failed_count == task.accepted_count:
                task.status = TaskStatus.FAILED.value
                task.message = "岗位数据 LLM 抽取与评分全部失败"
            else:
                task.status = TaskStatus.SUCCEEDED.value
                task.resolution_status = "pending"
                task.resolution_page = 1
                task.resolution_retries = 0
                task.resolution_due_at = current_time
                task.resolution_error = None
                task.message = (
                    f"岗位数据导入完成，{failed_count} 条抽取或评分失败"
                    if failed_count
                    else "岗位数据导入完成"
                )
        else:
            task.status = TaskStatus.RUNNING.value
            task.progress = Decimal(processed_count) / Decimal(task.accepted_count)
            task.message = (
                f"正在执行 LLM 岗位结构化抽取与 JD 评分（{processed_count}/"
                f"{task.accepted_count}）"
            )
        return task.status in _TERMINAL_TASK_STATUSES

    async def list(
        self,
        *,
        page: int,
        page_size: int,
        status: str | None,
        source_id: str | None,
    ) -> tuple[list[ImportTask], int]:
        filters = [ImportTask.deleted_at.is_(None)]
        if status is not None:
            filters.append(ImportTask.status == status)
        if source_id is not None:
            filters.append(ImportTask.source_id == source_id)

        total = await self._session.scalar(
            select(func.count()).select_from(ImportTask).where(*filters)
        )
        result = await self._session.scalars(
            select(ImportTask)
            .where(*filters)
            # Pending human decisions are actionable inbox work and must stay
            # ahead of ordinary run history on every page. Preserve FIFO order
            # inside both priority tiers.
            .order_by(
                case(
                    (
                        ImportTask.review_status
                        == ImportReviewStatus.PENDING.value,
                        0,
                    ),
                    else_=1,
                ).asc(),
                ImportTask.created_at.asc(),
                ImportTask.task_id.asc(),
            )
            .offset((page - 1) * page_size)
            .limit(page_size)
        )
        return list(result.all()), int(total or 0)

    async def pending_item_counts(self, task_ids: Sequence[str]) -> dict[str, int]:
        """Count items that are still waiting to start processing."""
        if not task_ids:
            return {}
        rows = await self._session.execute(
            select(ImportTaskItem.task_id, func.count())
            .where(
                ImportTaskItem.task_id.in_(task_ids),
                ImportTaskItem.status.in_(
                    (
                        ImportItemStatus.PENDING_REVIEW.value,
                        ImportItemStatus.ACCEPTED.value,
                    )
                ),
            )
            .group_by(ImportTaskItem.task_id)
        )
        return {
            str(task_id): int(pending_count) for task_id, pending_count in rows.all()
        }


def _quality_scores_record(
    row: Any,
    *,
    query_as_of: datetime,
) -> ImportTaskItemQualityScoresRecord | None:
    evaluation_id = getattr(row, "evaluation_id", None)
    if not isinstance(evaluation_id, str):
        return None
    snapshot = JobComprehensiveEvaluationResult.model_validate(row.evaluation_result)
    observation_id = getattr(row, "status_observation_id", None)
    latest_observation = (
        StatusObservationInput(
            observation_id=observation_id,
            observed_status=row.observed_status,
            observed_at=row.status_observed_at,
            confidence=(
                float(row.status_confidence)
                if row.status_confidence is not None
                else None
            ),
        )
        if isinstance(observation_id, str)
        else None
    )
    return summarize_current_job_quality(
        snapshot_evaluation_id=evaluation_id,
        snapshot=snapshot,
        published_at=row.published_at,
        collected_at=row.collected_at,
        source_type=row.source_type,
        latest_observation=latest_observation,
        query_as_of=query_as_of,
    )


__all__ = [
    "ClaimedImportWorkItem",
    "ImportRerunItem",
    "ImportTaskClaim",
    "ImportTaskItemRecord",
    "ImportTaskItemQualityScoresRecord",
    "ImportTaskRepository",
    "ImportWorkItem",
]
