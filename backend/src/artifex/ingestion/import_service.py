from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, datetime
from hashlib import sha256
from uuid import uuid4

from sqlalchemy.exc import DataError, IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from artifex.cleaning import EmptyJobPostingError, JobCleaningResult, JobPostingCleaner
from artifex.evaluation import JobQualityScoreSummary
from artifex.models.import_task import (
    CleanedJobPosting,
    ImportItemStatus,
    ImportReviewStatus,
    ImportTask,
    ImportTaskItem,
    ImportTaskOrigin,
    RawJobPosting,
    TaskStatus,
)
from artifex.storage.postgres.import_tasks import ImportTaskRepository


# raw_job_postings 里三个定长字符串列的上限，直接取自模型定义，避免与迁移漂移。
# 清洗层没有传 title 时会把正文第一段当标题，而正文段落上限是 500 个规范化字符，
# 超出 String(300) 的标题会让整批 INSERT 以 SQLSTATE 22001 失败，所以必须在服务层
# 先按列宽收口。
_RAW_POSTING_TITLE_MAX_CHARS = RawJobPosting.__table__.c.title.type.length
_RAW_POSTING_COMPANY_MAX_CHARS = RawJobPosting.__table__.c.company.type.length
_RAW_POSTING_LOCATION_MAX_CHARS = RawJobPosting.__table__.c.location.type.length
_DATA_VALUE_INVALID_CODE = "DATA_VALUE_INVALID"


class SourceNotFoundError(Exception):
    pass


class ImportConflictError(Exception):
    pass


class ImportTaskNotFoundError(Exception):
    pass


class ImportTaskNotRerunnableError(Exception):
    pass


class ImportTaskNotCancellableError(Exception):
    pass


class DiscoveryImportPreparationError(Exception):
    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code


@dataclass(frozen=True, slots=True)
class RawJobPostingCommand:
    external_id: str
    title: str | None
    company: str | None
    location: str | None
    raw_text: str
    url: str | None
    published_at: datetime | None


@dataclass(frozen=True, slots=True)
class ImportJobPostingsCommand:
    source_id: str
    items: list[RawJobPostingCommand]


@dataclass(frozen=True, slots=True)
class _PreparedJobPosting:
    command: RawJobPostingCommand
    cleaning_result: JobCleaningResult
    raw_posting_id: str


@dataclass(frozen=True, slots=True)
class ImportAcceptedResult:
    task_id: str
    status: str
    accepted_count: int
    rejected_count: int


@dataclass(frozen=True, slots=True)
class ImportTaskResult:
    task_id: str
    task_type: str
    status: str
    progress: float
    message: str | None
    result: dict[str, int]
    created_at: datetime
    updated_at: datetime
    origin: str = ImportTaskOrigin.MANUAL.value
    review_status: str = ImportReviewStatus.NOT_REQUIRED.value
    discovery_run_id: str | None = None
    discovery_run_count: int = 0
    reviewed_by_actor_id: str | None = None
    reviewed_at: datetime | None = None


@dataclass(frozen=True, slots=True)
class ImportTaskSummaryResult:
    task_id: str
    source_id: str
    task_type: str
    status: str
    progress: float
    accepted_count: int
    pending_count: int
    rejected_count: int
    processed_count: int
    failed_count: int
    message: str | None
    created_at: datetime
    updated_at: datetime
    origin: str = ImportTaskOrigin.MANUAL.value
    review_status: str = ImportReviewStatus.NOT_REQUIRED.value
    discovery_run_id: str | None = None
    discovery_run_count: int = 0
    reviewed_by_actor_id: str | None = None
    reviewed_at: datetime | None = None


@dataclass(frozen=True, slots=True)
class ImportTaskPageResult:
    items: list[ImportTaskSummaryResult]
    page: int
    page_size: int
    total: int
    has_next: bool


@dataclass(frozen=True, slots=True)
class ImportTaskClearResult:
    deleted_count: int
    deleted_at: datetime


@dataclass(frozen=True, slots=True)
class ImportTaskCancelResult:
    task_id: str
    status: str


@dataclass(frozen=True, slots=True)
class ImportTaskBatchCancelResult:
    requested_count: int
    cancelled_count: int
    skipped_count: int
    cancelled_task_ids: list[str]
    skipped_task_ids: list[str]


ImportTaskItemQualityScoresResult = JobQualityScoreSummary


@dataclass(frozen=True, slots=True)
class ImportTaskItemResult:
    item_id: int
    raw_posting_id: str | None
    external_id: str
    title: str | None
    status: str
    error_code: str | None
    error_message: str | None
    created_at: datetime
    updated_at: datetime
    quality_scores: ImportTaskItemQualityScoresResult | None = None
    candidate_id: str | None = None
    location: str | None = None
    source_url: str | None = None
    published_at: datetime | None = None


@dataclass(frozen=True, slots=True)
class ImportTaskItemPageResult:
    items: list[ImportTaskItemResult]
    page: int
    page_size: int
    total: int
    has_next: bool


class ImportService:
    def __init__(
        self,
        repository: ImportTaskRepository,
        session: AsyncSession,
        cleaner: JobPostingCleaner,
    ) -> None:
        self._repository = repository
        self._session = session
        self._cleaner = cleaner

    async def create_job_postings_import(
        self, command: ImportJobPostingsCommand
    ) -> ImportAcceptedResult:
        try:
            return await self.create_job_postings_import_in_transaction(command)
        except IntegrityError as error:
            await self._session.rollback()
            raise ImportConflictError from error

    async def create_job_postings_import_in_transaction(
        self,
        command: ImportJobPostingsCommand,
    ) -> ImportAcceptedResult:
        """Create an import task without owning rollback or commit.

        Request handlers keep using :meth:`create_job_postings_import`, while
        the Agent Action runtime composes this method with its immutable
        Invocation, Decision, Receipt, and Event in one outer transaction.
        """

        if not await self._repository.source_exists(command.source_id):
            raise SourceNotFoundError(command.source_id)

        duplicates = await self._repository.existing_external_ids(
            command.source_id,
            [item.external_id for item in command.items],
        )
        task_id = f"task_import_{uuid4().hex}"
        seen: set[str] = set()
        recorded: set[str] = set()
        raw_postings: list[RawJobPosting] = []
        cleaned_postings: list[CleanedJobPosting] = []
        task_items: list[ImportTaskItem] = []
        prepared_items: list[ImportTaskItem | _PreparedJobPosting] = []
        rejected_count = 0

        for item in command.items:
            if item.external_id in duplicates or item.external_id in seen:
                rejected_count += 1
                if item.external_id not in recorded:
                    recorded.add(item.external_id)
                    prepared_items.append(
                        ImportTaskItem(
                            task_id=task_id,
                            external_id=item.external_id,
                            status=ImportItemStatus.REJECTED.value,
                            error_code="DUPLICATE_EXTERNAL_ID",
                            error_message="同一来源中的 external_id 已存在或在本次请求中重复",
                        )
                    )
                continue

            seen.add(item.external_id)
            recorded.add(item.external_id)
            try:
                cleaning_result = self._cleaner.clean(
                    title=item.title,
                    raw_text=item.raw_text,
                )
            except EmptyJobPostingError as error:
                rejected_count += 1
                prepared_items.append(
                    ImportTaskItem(
                        task_id=task_id,
                        external_id=item.external_id,
                        status=ImportItemStatus.REJECTED.value,
                        error_code="CLEANING_EMPTY_CONTENT",
                        error_message=str(error),
                    )
                )
                continue

            raw_posting_id = f"raw_job_{uuid4().hex}"
            prepared_items.append(
                _PreparedJobPosting(
                    command=item,
                    cleaning_result=cleaning_result,
                    raw_posting_id=raw_posting_id,
                )
            )

        prepared_postings = [
            item for item in prepared_items if isinstance(item, _PreparedJobPosting)
        ]
        content_hashes = [
            item.cleaning_result.content_hash for item in prepared_postings
        ]
        canonical_by_cleaned_hash: dict[str, str] = {}
        if content_hashes:
            await self._repository.lock_content_hashes(content_hashes)
            persisted_canonicals = (
                await self._repository.canonical_raw_posting_ids_by_content_hashes(
                    content_hashes
                )
            )
            if isinstance(persisted_canonicals, dict):
                canonical_by_cleaned_hash.update(persisted_canonicals)

        for prepared in prepared_items:
            if isinstance(prepared, ImportTaskItem):
                task_items.append(prepared)
                continue
            item = prepared.command
            cleaning_result = prepared.cleaning_result
            raw_posting_id = prepared.raw_posting_id
            cleaned_content_hash = cleaning_result.content_hash
            canonical_raw_posting_id = canonical_by_cleaned_hash.get(
                cleaned_content_hash
            )
            raw_posting = RawJobPosting(
                raw_posting_id=raw_posting_id,
                source_id=command.source_id,
                external_id=item.external_id,
                title=_bounded_column_text(
                    cleaning_result.normalized_title,
                    limit=_RAW_POSTING_TITLE_MAX_CHARS,
                ),
                company=_bounded_column_text(
                    item.company,
                    limit=_RAW_POSTING_COMPANY_MAX_CHARS,
                ),
                location=_bounded_column_text(
                    item.location,
                    limit=_RAW_POSTING_LOCATION_MAX_CHARS,
                ),
                raw_text=item.raw_text,
                source_url=item.url,
                content_hash=sha256(item.raw_text.encode("utf-8")).hexdigest(),
                published_at=item.published_at,
                processing_status=TaskStatus.PENDING.value,
            )
            cleaned_posting = CleanedJobPosting(
                cleaned_posting_id=f"cleaned_job_{uuid4().hex}",
                raw_posting_id=raw_posting_id,
                content_hash=cleaning_result.content_hash,
                canonical_raw_posting_id=canonical_raw_posting_id,
                dedup_status=(
                    "duplicate_content"
                    if canonical_raw_posting_id is not None
                    else "canonical"
                ),
                cleaning_result=cleaning_result.to_dict(),
            )
            try:
                await self._persist_posting_in_savepoint(raw_posting, cleaned_posting)
            except DataError as error:
                # 单条岗位触发数据库字段约束（SQLSTATE 22 类，例如 22001 字符串过长）
                # 只拒绝该条目，其余条目照常入队；SAVEPOINT 已回滚，外层事务仍可用。
                rejected_count += 1
                task_items.append(
                    ImportTaskItem(
                        task_id=task_id,
                        external_id=item.external_id,
                        status=ImportItemStatus.REJECTED.value,
                        error_code=_DATA_VALUE_INVALID_CODE,
                        error_message=_data_error_message(error),
                    )
                )
                continue
            # 只有真正落库成功的条目才能成为同哈希后续条目的 canonical，
            # 否则被拒绝条目的 raw_posting_id 会被引用成悬空外键。
            canonical_by_cleaned_hash.setdefault(
                cleaned_content_hash,
                canonical_raw_posting_id or raw_posting_id,
            )
            raw_postings.append(raw_posting)
            cleaned_postings.append(cleaned_posting)
            task_items.append(
                ImportTaskItem(
                    task_id=task_id,
                    raw_posting_id=raw_posting_id,
                    external_id=item.external_id,
                    status=ImportItemStatus.ACCEPTED.value,
                    error_code=(
                        "DUPLICATE_CONTENT_REUSED"
                        if canonical_raw_posting_id is not None
                        else None
                    ),
                    error_message=(
                        "清洗后的岗位内容已存在，将复用既有抽取结果并追加来源溯源"
                        if canonical_raw_posting_id is not None
                        else None
                    ),
                )
            )

        task = ImportTask(
            task_id=task_id,
            source_id=command.source_id,
            status=TaskStatus.PENDING.value,
            origin=ImportTaskOrigin.MANUAL.value,
            review_status=ImportReviewStatus.NOT_REQUIRED.value,
            accepted_count=len(raw_postings),
            rejected_count=rejected_count,
            processed_count=0,
            failed_count=0,
            progress=0,
            message="岗位数据已完成清洗，已进入结构化抽取队列",
        )
        # 任务行必须在明细行之前落库（外键），且不能混进上面的 SAVEPOINT：
        # 某条岗位回滚 SAVEPOINT 时会把其中新增的对象一并驱逐出 Session。
        self._repository.add_task(task)
        await self._repository.flush()
        self._repository.add_task_items(task_items)
        await self._repository.flush()

        return ImportAcceptedResult(
            task_id=task.task_id,
            status=task.status,
            accepted_count=task.accepted_count,
            rejected_count=task.rejected_count,
        )

    async def _persist_posting_in_savepoint(
        self,
        raw_posting: RawJobPosting,
        cleaned_posting: CleanedJobPosting,
    ) -> None:
        """在独立 SAVEPOINT 里落库一条岗位原文及其清洗结果。

        唯一性冲突（IntegrityError）仍按既有语义让整批失败并由调用方回滚/翻译成
        409；这里的 SAVEPOINT 只用来隔离单条岗位的数据约束错误（DataError），
        让调用方能把它记成被拒绝条目而不是丢掉整批。
        """

        async with self._session.begin_nested():
            self._repository.add_raw_postings([raw_posting])
            await self._repository.flush()
            self._repository.add_cleaned_postings([cleaned_posting])
            await self._repository.flush()

    async def stage_discovered_candidate_in_transaction(
        self,
        *,
        task_id: str,
        candidate_id: str,
        command: RawJobPostingCommand,
    ) -> str:
        """Attach one human-selected discovery candidate to its existing task."""

        context = await self._repository.get_discovery_item_for_update(
            task_id=task_id,
            candidate_id=candidate_id,
        )
        if context is None:
            raise DiscoveryImportPreparationError(
                "DISCOVERY_IMPORT_ITEM_MISSING",
                "岗位发现任务中不存在该候选条目",
            )
        task, task_item = context
        if (
            task.origin != ImportTaskOrigin.DISCOVERY.value
            or task.review_status != ImportReviewStatus.PREPARING.value
            or task.status != TaskStatus.PENDING.value
            or task_item.status != ImportItemStatus.PENDING_REVIEW.value
            or task_item.external_id != command.external_id
        ):
            raise DiscoveryImportPreparationError(
                "DISCOVERY_IMPORT_ITEM_NOT_READY",
                "岗位发现任务或候选条目当前不能准备导入",
            )
        duplicates = await self._repository.existing_external_ids(
            task.source_id,
            [command.external_id],
        )
        if command.external_id in duplicates:
            raise DiscoveryImportPreparationError(
                "DUPLICATE_EXTERNAL_ID",
                "该来源岗位已由其他导入任务接收",
            )
        try:
            cleaning_result = self._cleaner.clean(
                title=command.title,
                raw_text=command.raw_text,
            )
        except EmptyJobPostingError as error:
            raise DiscoveryImportPreparationError(
                "CLEANING_EMPTY_CONTENT",
                str(error),
            ) from error

        await self._repository.lock_content_hashes([cleaning_result.content_hash])
        persisted_canonicals = (
            await self._repository.canonical_raw_posting_ids_by_content_hashes(
                [cleaning_result.content_hash]
            )
        )
        canonical_raw_posting_id = persisted_canonicals.get(
            cleaning_result.content_hash
        )
        raw_posting_id = f"raw_job_{uuid4().hex}"
        raw_posting = RawJobPosting(
            raw_posting_id=raw_posting_id,
            source_id=task.source_id,
            external_id=command.external_id,
            title=_bounded_column_text(
                cleaning_result.normalized_title,
                limit=_RAW_POSTING_TITLE_MAX_CHARS,
            ),
            company=_bounded_column_text(
                command.company,
                limit=_RAW_POSTING_COMPANY_MAX_CHARS,
            ),
            location=_bounded_column_text(
                command.location,
                limit=_RAW_POSTING_LOCATION_MAX_CHARS,
            ),
            raw_text=command.raw_text,
            source_url=command.url,
            content_hash=sha256(command.raw_text.encode("utf-8")).hexdigest(),
            published_at=command.published_at,
            processing_status=TaskStatus.PENDING.value,
        )
        cleaned_posting = CleanedJobPosting(
            cleaned_posting_id=f"cleaned_job_{uuid4().hex}",
            raw_posting_id=raw_posting_id,
            content_hash=cleaning_result.content_hash,
            canonical_raw_posting_id=canonical_raw_posting_id,
            dedup_status=(
                "duplicate_content"
                if canonical_raw_posting_id is not None
                else "canonical"
            ),
            cleaning_result=cleaning_result.to_dict(),
        )
        try:
            self._repository.add_raw_postings([raw_posting])
            await self._repository.flush()
            self._repository.add_cleaned_postings([cleaned_posting])
            await self._repository.flush()
        except DataError as error:
            # 单候选事务：字段约束错误是确定性的，交给调用方按不可重试失败候选处理，
            # 由调用方回滚整个候选事务。
            raise DiscoveryImportPreparationError(
                _DATA_VALUE_INVALID_CODE,
                _data_error_message(error),
            ) from error
        task_item.raw_posting_id = raw_posting_id
        task_item.status = ImportItemStatus.ACCEPTED.value
        task_item.error_code = (
            "DUPLICATE_CONTENT_REUSED" if canonical_raw_posting_id is not None else None
        )
        task_item.error_message = (
            "清洗后的岗位内容已存在，将复用既有抽取结果并追加来源溯源"
            if canonical_raw_posting_id is not None
            else None
        )
        await self._repository.flush()
        return raw_posting_id

    async def get_task(self, task_id: str) -> ImportTaskResult | None:
        task = await self._repository.get(task_id)
        if task is None:
            return None
        return ImportTaskResult(
            task_id=task.task_id,
            task_type="import_job_postings",
            status=task.status,
            progress=float(task.progress),
            message=task.message,
            result={
                "accepted_count": task.accepted_count,
                "rejected_count": task.rejected_count,
                "processed_count": task.processed_count,
                "failed_count": task.failed_count,
            },
            created_at=task.created_at,
            updated_at=task.updated_at,
            origin=task.origin or ImportTaskOrigin.MANUAL.value,
            review_status=(task.review_status or ImportReviewStatus.NOT_REQUIRED.value),
            discovery_run_id=task.discovery_run_id,
            discovery_run_count=task.discovery_run_count,
            reviewed_by_actor_id=task.reviewed_by_actor_id,
            reviewed_at=task.reviewed_at,
        )

    async def rerun_task(self, task_id: str) -> ImportAcceptedResult:
        return await self._create_replay_task(task_id, failed_only=False)

    async def retry_failed_task(self, task_id: str) -> ImportAcceptedResult:
        return await self._create_replay_task(task_id, failed_only=True)

    async def reprocess_raw_posting_in_transaction(
        self,
        raw_posting_id: str,
        *,
        reason: str,
    ) -> ImportAcceptedResult:
        """Queue exactly one persisted JD without creating a duplicate raw row."""

        posting = await self._repository.get_reprocessable_posting(raw_posting_id)
        if posting is None:
            raise ImportTaskNotRerunnableError(
                "岗位原文或清洗结果不存在，无法按目标 cohort 重新抽取"
            )
        task_id = f"task_import_{uuid4().hex}"
        task = ImportTask(
            task_id=task_id,
            source_id=posting.source_id,
            status=TaskStatus.PENDING.value,
            accepted_count=1,
            rejected_count=0,
            processed_count=0,
            failed_count=0,
            progress=0,
            message=f"定向重抽取 {raw_posting_id}：{reason[:500]}",
        )
        item = ImportTaskItem(
            task_id=task_id,
            raw_posting_id=posting.raw_posting_id,
            external_id=posting.external_id,
            status=ImportItemStatus.ACCEPTED.value,
        )
        self._repository.add_task(task)
        await self._repository.flush()
        self._repository.add_task_items([item])
        await self._repository.flush()
        return ImportAcceptedResult(
            task_id=task_id,
            status=task.status,
            accepted_count=1,
            rejected_count=0,
        )

    async def _create_replay_task(
        self,
        task_id: str,
        *,
        failed_only: bool,
    ) -> ImportAcceptedResult:
        source_task = await self._repository.get(task_id)
        if source_task is None:
            raise ImportTaskNotFoundError(task_id)
        if source_task.status not in {
            TaskStatus.SUCCEEDED.value,
            TaskStatus.FAILED.value,
            TaskStatus.CANCELLED.value,
        }:
            message = (
                "导入任务尚未结束，不能重试失败条目"
                if failed_only
                else "导入任务尚未结束，不能重新运行"
            )
            raise ImportTaskNotRerunnableError(message)

        source_items = await self._repository.list_rerunnable_items(
            task_id,
            status=ImportItemStatus.FAILED.value if failed_only else None,
        )
        if not source_items:
            message = (
                "导入任务没有可重试的失败岗位数据"
                if failed_only
                else "导入任务没有可重新运行的岗位数据"
            )
            raise ImportTaskNotRerunnableError(message)

        new_task_id = f"task_import_{uuid4().hex}"
        new_task = ImportTask(
            task_id=new_task_id,
            source_id=source_task.source_id,
            status=TaskStatus.PENDING.value,
            origin=ImportTaskOrigin.MANUAL.value,
            review_status=ImportReviewStatus.NOT_REQUIRED.value,
            accepted_count=len(source_items),
            rejected_count=0,
            processed_count=0,
            failed_count=0,
            progress=0,
            message=(
                "由历史运行仅重试失败条目，等待 LLM 岗位结构化抽取"
                if failed_only
                else "由历史运行重新执行，等待 LLM 岗位结构化抽取"
            ),
        )
        new_items = [
            ImportTaskItem(
                task_id=new_task_id,
                raw_posting_id=item.raw_posting_id,
                external_id=item.external_id,
                status=ImportItemStatus.ACCEPTED.value,
            )
            for item in source_items
        ]
        try:
            self._repository.add_task(new_task)
            await self._repository.flush()
            self._repository.add_task_items(new_items)
            await self._repository.flush()
        except IntegrityError as error:
            await self._session.rollback()
            raise ImportConflictError from error

        return ImportAcceptedResult(
            task_id=new_task.task_id,
            status=new_task.status,
            accepted_count=new_task.accepted_count,
            rejected_count=new_task.rejected_count,
        )

    async def list_task_items(
        self,
        task_id: str,
        *,
        page: int,
        page_size: int,
        status: ImportItemStatus | None,
    ) -> ImportTaskItemPageResult:
        if await self._repository.get(task_id) is None:
            raise ImportTaskNotFoundError(task_id)

        items, total = await self._repository.list_items(
            task_id,
            page=page,
            page_size=page_size,
            status=status.value if status is not None else None,
        )
        return ImportTaskItemPageResult(
            items=[
                ImportTaskItemResult(
                    item_id=item.item_id,
                    raw_posting_id=item.raw_posting_id,
                    external_id=item.external_id,
                    title=item.title,
                    status=item.status,
                    error_code=item.error_code,
                    error_message=item.error_message,
                    created_at=item.created_at,
                    updated_at=item.updated_at,
                    quality_scores=item.quality_scores,
                    candidate_id=item.candidate_id,
                    location=item.location,
                    source_url=item.source_url,
                    published_at=item.published_at,
                )
                for item in items
            ],
            page=page,
            page_size=page_size,
            total=total,
            has_next=page * page_size < total,
        )

    async def list_tasks(
        self,
        *,
        page: int,
        page_size: int,
        status: TaskStatus | None,
        source_id: str | None,
    ) -> ImportTaskPageResult:
        tasks, total = await self._repository.list(
            page=page,
            page_size=page_size,
            status=status.value if status is not None else None,
            source_id=source_id,
        )
        pending_counts = await self._repository.pending_item_counts(
            [task.task_id for task in tasks]
        )
        return ImportTaskPageResult(
            items=[
                ImportTaskSummaryResult(
                    task_id=task.task_id,
                    source_id=task.source_id,
                    task_type="import_job_postings",
                    status=task.status,
                    progress=float(task.progress),
                    accepted_count=task.accepted_count,
                    pending_count=pending_counts.get(task.task_id, 0),
                    rejected_count=task.rejected_count,
                    processed_count=task.processed_count,
                    failed_count=task.failed_count,
                    message=task.message,
                    created_at=task.created_at,
                    updated_at=task.updated_at,
                    origin=task.origin or ImportTaskOrigin.MANUAL.value,
                    review_status=(
                        task.review_status or ImportReviewStatus.NOT_REQUIRED.value
                    ),
                    discovery_run_id=task.discovery_run_id,
                    discovery_run_count=task.discovery_run_count,
                    reviewed_by_actor_id=task.reviewed_by_actor_id,
                    reviewed_at=task.reviewed_at,
                )
                for task in tasks
            ],
            page=page,
            page_size=page_size,
            total=total,
            has_next=page * page_size < total,
        )

    async def clear_task_history(self) -> ImportTaskClearResult:
        deleted_at = datetime.now(UTC)
        deleted_count = await self._repository.soft_delete_all(
            deleted_at=deleted_at,
        )
        return ImportTaskClearResult(
            deleted_count=deleted_count,
            deleted_at=deleted_at,
        )

    async def cancel_task(self, task_id: str) -> ImportTaskCancelResult:
        """Cancel one queued or active import task."""
        if await self._repository.get(task_id) is None:
            raise ImportTaskNotFoundError(task_id)

        cancelled_ids = await self._repository.cancel_tasks(
            [task_id],
            now=datetime.now(UTC),
        )
        if not cancelled_ids:
            raise ImportTaskNotCancellableError(
                "只有正在准备、等待处理或处理中的实际导入任务可以取消"
            )
        return ImportTaskCancelResult(
            task_id=task_id,
            status=TaskStatus.CANCELLED.value,
        )

    async def cancel_tasks(
        self,
        task_ids: list[str],
    ) -> ImportTaskBatchCancelResult:
        """Cancel the requested tasks atomically and report skipped IDs."""
        normalized_ids = list(dict.fromkeys(task_ids))
        cancelled_ids = await self._repository.cancel_tasks(
            normalized_ids,
            now=datetime.now(UTC),
        )
        cancelled_set = set(cancelled_ids)
        skipped_ids = [
            task_id for task_id in normalized_ids if task_id not in cancelled_set
        ]
        return ImportTaskBatchCancelResult(
            requested_count=len(normalized_ids),
            cancelled_count=len(cancelled_ids),
            skipped_count=len(skipped_ids),
            cancelled_task_ids=cancelled_ids,
            skipped_task_ids=skipped_ids,
        )


def _bounded_column_text(value: str | None, *, limit: int | None) -> str | None:
    """把写入定长 String(N) 列的文本按列宽截断。

    PostgreSQL 的 varchar(N) 按字符而非字节计数，Python 切片同样按码点，
    所以直接截断不会切坏多字节字符。标题是清洗层从正文第一段推导出来的，
    调用方没有任何字段可以修正它，因此选择截断而不是拒绝整条岗位；
    清洗结果里的完整标题不受影响，仍用于内容哈希与抽取证据。
    """

    if value is None or limit is None or len(value) <= limit:
        return value
    return value[:limit].rstrip() or value[:limit]


def _data_error_message(error: DataError) -> str:
    """生成不含岗位原文的字段约束错误说明（引擎已隐藏参数，这里只取驱动原话）。"""

    origin = error.orig
    sqlstate = getattr(origin, "sqlstate", None)
    reason = str(origin if origin is not None else error).strip().splitlines()
    detail = reason[0] if reason else type(error).__name__
    code = sqlstate or (type(origin).__name__ if origin is not None else "DataError")
    return f"岗位数据不符合数据库字段约束（{code}）：{detail}"[:500]
