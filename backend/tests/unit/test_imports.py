import asyncio
import json
from datetime import UTC, datetime
from decimal import Decimal
from pathlib import Path
from unittest.mock import AsyncMock, MagicMock

import pytest
import yaml
from fastapi.responses import JSONResponse
from fastapi.testclient import TestClient
from jsonschema import Draft202012Validator
from pydantic import ValidationError
from sqlalchemy.exc import DataError, IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from artifex.api.routers.imports import (
    cancel_import_task,
    cancel_import_tasks,
    clear_import_tasks,
    get_import_task,
    import_job_postings,
    list_import_task_items,
    list_import_tasks,
    review_discovery_import_task,
    rerun_import_task,
    retry_failed_import_task,
)
from artifex.api.schemas.data_source import (
    CancelImportTasksRequest,
    ImportJobPostingsRequest,
    RawJobPostingInput,
    ReviewDiscoveryImportTaskRequest,
)
from artifex.cleaning import JobPostingCleaner
from artifex.ingestion.import_service import (
    ImportAcceptedResult,
    ImportConflictError,
    DiscoveryImportPreparationError,
    ImportJobPostingsCommand,
    ImportService,
    ImportTaskItemPageResult,
    ImportTaskClearResult,
    ImportTaskBatchCancelResult,
    ImportTaskCancelResult,
    ImportTaskItemResult,
    ImportTaskPageResult,
    ImportTaskResult,
    ImportTaskNotFoundError,
    ImportTaskNotCancellableError,
    ImportTaskNotRerunnableError,
    ImportTaskSummaryResult,
    RawJobPostingCommand,
    SourceNotFoundError,
)
from artifex.ingestion.source_discovery.service import SourceDiscoveryService
from artifex.main import create_app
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
from artifex.storage.postgres.import_tasks import (
    ImportReprocessablePosting,
    ImportRerunItem,
    ImportTaskItemRecord,
    ImportTaskRepository,
)
from artifex.storage.postgres.source_discovery import DiscoveryImportReviewOutcome


ROOT = Path(__file__).resolve().parents[3]


def import_payload() -> ImportJobPostingsRequest:
    return ImportJobPostingsRequest(
        source_id="src_test_001",
        items=[
            {
                "external_id": "job_new",
                "raw_jd": "AI Engineer\nBuild reliable AI systems.",
                "company": "Example Inc.",
                "url": "https://example.com/jobs/1",
            },
            {
                "external_id": "job_existing",
                "raw_jd": "Data Engineer\nBuild data pipelines.",
            },
            {
                "external_id": "job_new",
                "raw_jd": "Repeated AI Engineer\nDuplicate in the same request.",
            },
        ],
    )


def import_command() -> ImportJobPostingsCommand:
    payload = import_payload()
    return ImportJobPostingsCommand(
        source_id=payload.source_id,
        items=[
            RawJobPostingCommand(
                external_id=item.external_id,
                title=None,
                company=item.company,
                location=None,
                raw_text=item.raw_jd,
                url=str(item.url) if item.url is not None else None,
                published_at=item.published_at,
            )
            for item in payload.items
        ],
    )


@pytest.mark.parametrize(
    ("model", "payload"),
    [
        (
            RawJobPostingInput,
            {
                "external_id": "job_001",
                "raw_jd": "AI Engineer\nBuild reliable AI systems.",
                "job_number": "CLIENT-001",
                "title": "ignored client field",
            },
        ),
        (
            ImportJobPostingsRequest,
            {
                "source_id": "src_001",
                "items": [
                    {
                        "external_id": "job_001",
                        "raw_jd": "AI Engineer\nBuild reliable AI systems.",
                    }
                ],
                "mode": "replace",
            },
        ),
    ],
)
def test_import_requests_reject_unknown_fields(
    model: type[RawJobPostingInput] | type[ImportJobPostingsRequest],
    payload: dict[str, object],
) -> None:
    with pytest.raises(ValidationError, match="Extra inputs are not permitted"):
        model.model_validate(payload)


def test_import_request_rejects_unbounded_workloads() -> None:
    with pytest.raises(ValidationError, match="at most 20 items"):
        ImportJobPostingsRequest.model_validate(
            {
                "source_id": "src_001",
                "items": [
                    {
                        "external_id": f"job_{index:02d}",
                        "raw_jd": "Engineer\nBuild reliable services.",
                    }
                    for index in range(21)
                ],
            }
        )

    with pytest.raises(ValidationError, match="at most 100000 characters"):
        RawJobPostingInput.model_validate(
            {
                "external_id": "job_001",
                "raw_jd": "x" * 100_001,
            }
        )

    with pytest.raises(ValidationError, match="at most 300 characters"):
        RawJobPostingInput.model_validate(
            {
                "external_id": "x" * 301,
                "raw_jd": "Engineer\nBuild reliable services.",
            }
        )


def test_cancel_import_tasks_request_rejects_empty_or_duplicate_ids() -> None:
    with pytest.raises(ValidationError):
        CancelImportTasksRequest.model_validate({"task_ids": []})
    with pytest.raises(ValidationError):
        CancelImportTasksRequest.model_validate(
            {"task_ids": ["task_import_001", "task_import_001"]}
        )


def test_runtime_openapi_exposes_import_workload_limits() -> None:
    schemas = create_app().openapi()["components"]["schemas"]

    assert schemas["ImportJobPostingsRequest"]["properties"]["items"]["maxItems"] == 20
    raw_properties = schemas["RawJobPostingInput"]["properties"]
    assert raw_properties["external_id"]["maxLength"] == 300
    assert raw_properties["raw_jd"]["maxLength"] == 100_000


def test_raw_job_posting_rejects_url_credentials() -> None:
    with pytest.raises(ValidationError, match="cannot contain credentials"):
        RawJobPostingInput.model_validate(
            {
                "external_id": "job_001",
                "raw_jd": "Engineer\nBuild reliable services.",
                "url": "https://user:secret@example.com/jobs/1",
            }
        )


@pytest.mark.parametrize(
    "payload",
    [
        {"decision": "approve", "selected_item_ids": []},
        {"decision": "reject", "selected_item_ids": [1]},
        {"decision": "approve", "selected_item_ids": [1, 1]},
        {
            "decision": "approve",
            "selection_mode": "all",
            "selected_item_ids": [1],
        },
        {"decision": "reject", "selection_mode": "all"},
    ],
)
def test_discovery_import_review_request_rejects_unsafe_selections(
    payload: dict[str, object],
) -> None:
    with pytest.raises(ValidationError):
        ReviewDiscoveryImportTaskRequest.model_validate(payload)


def test_discovery_import_review_request_accepts_selected_all_or_rejection() -> None:
    approved = ReviewDiscoveryImportTaskRequest.model_validate(
        {"decision": "approve", "selected_item_ids": [3, 8]}
    )
    approved_all = ReviewDiscoveryImportTaskRequest.model_validate(
        {"decision": "approve", "selection_mode": "all"}
    )
    rejected = ReviewDiscoveryImportTaskRequest.model_validate({"decision": "reject"})

    assert approved.selection_mode == "selected"
    assert approved.selected_item_ids == [3, 8]
    assert approved_all.selection_mode == "all"
    assert approved_all.selected_item_ids == []
    assert rejected.selected_item_ids == []


def test_discovery_import_review_request_has_no_fifty_item_limit() -> None:
    selected_item_ids = list(range(1, 52))

    approved = ReviewDiscoveryImportTaskRequest.model_validate(
        {"decision": "approve", "selected_item_ids": selected_item_ids}
    )

    assert approved.selected_item_ids == selected_item_ids


def make_import_task(**overrides: object) -> ImportTask:
    now = datetime.now(UTC)
    values = {
        "task_id": "task_import_001",
        "source_id": "src_test_001",
        "status": "pending",
        "accepted_count": 1,
        "rejected_count": 2,
        "processed_count": 0,
        "failed_count": 0,
        "progress": Decimal("0"),
        "message": "岗位数据已接收，等待处理",
        "created_at": now,
        "updated_at": now,
    }
    values.update(overrides)
    return ImportTask(**values)


def test_service_creates_import_task_and_rejects_duplicates() -> None:
    session = MagicMock(spec=AsyncSession)
    repository = MagicMock(spec=ImportTaskRepository)
    repository.source_exists = AsyncMock(return_value=True)
    repository.existing_external_ids = AsyncMock(return_value={"job_existing"})
    repository.flush = AsyncMock()

    result = asyncio.run(
        ImportService(
            repository, session, JobPostingCleaner()
        ).create_job_postings_import(import_command())
    )

    assert result.task_id.startswith("task_import_")
    assert result.status == "pending"
    assert result.accepted_count == 1
    assert result.rejected_count == 2
    task = repository.add_task.call_args.args[0]
    assert task.origin == ImportTaskOrigin.MANUAL.value
    assert task.review_status == ImportReviewStatus.NOT_REQUIRED.value
    assert task.message == "岗位数据已完成清洗，已进入结构化抽取队列"
    raw_postings = repository.add_raw_postings.call_args.args[0]
    cleaned_postings = repository.add_cleaned_postings.call_args.args[0]
    task_items = repository.add_task_items.call_args.args[0]
    assert all(isinstance(record, RawJobPosting) for record in raw_postings)
    assert all(isinstance(record, CleanedJobPosting) for record in cleaned_postings)
    assert all(isinstance(record, ImportTaskItem) for record in task_items)
    assert len(raw_postings) == 1
    assert raw_postings[0].external_id == "job_new"
    assert raw_postings[0].company == "Example Inc."
    assert len(raw_postings[0].content_hash) == 64
    assert len(cleaned_postings) == 1
    assert cleaned_postings[0].raw_posting_id == raw_postings[0].raw_posting_id
    cleaning_schema = json.loads(
        (ROOT / "contracts/data/job-cleaning.schema.json").read_text(encoding="utf-8")
    )
    assert not list(
        Draft202012Validator(cleaning_schema).iter_errors(
            cleaned_postings[0].cleaning_result
        )
    )
    assert {item.status for item in task_items} == {"accepted", "rejected"}
    # 每条岗位在独立 SAVEPOINT 里落库，任务行与明细行随后各自 flush。
    assert repository.flush.await_count == 4
    session.begin_nested.assert_called_once_with()
    assert [call[0] for call in repository.method_calls] == [
        "source_exists",
        "existing_external_ids",
        "lock_content_hashes",
        "canonical_raw_posting_ids_by_content_hashes",
        "add_raw_postings",
        "flush",
        "add_cleaned_postings",
        "flush",
        "add_task",
        "flush",
        "add_task_items",
        "flush",
    ]


def test_service_stages_selected_discovery_candidate_in_existing_task() -> None:
    session = MagicMock(spec=AsyncSession)
    repository = MagicMock(spec=ImportTaskRepository)
    task = make_import_task(
        origin=ImportTaskOrigin.DISCOVERY.value,
        review_status=ImportReviewStatus.PREPARING.value,
        discovery_run_id="crawl_001",
    )
    item = ImportTaskItem(
        task_id=task.task_id,
        candidate_id="candidate_001",
        external_id="source:external:001",
        status=ImportItemStatus.PENDING_REVIEW.value,
    )
    repository.get_discovery_item_for_update = AsyncMock(return_value=(task, item))
    repository.existing_external_ids = AsyncMock(return_value=set())
    repository.lock_content_hashes = AsyncMock()
    repository.canonical_raw_posting_ids_by_content_hashes = AsyncMock(return_value={})
    repository.flush = AsyncMock()

    raw_posting_id = asyncio.run(
        ImportService(
            repository, session, JobPostingCleaner()
        ).stage_discovered_candidate_in_transaction(
            task_id=task.task_id,
            candidate_id="candidate_001",
            command=RawJobPostingCommand(
                external_id=item.external_id,
                title="AI 工程师",
                company=None,
                location="上海",
                raw_text="AI 工程师\n负责构建可靠的人工智能平台和数据处理流程。",
                url="https://jobs.example.com/001",
                published_at=None,
            ),
        )
    )

    assert raw_posting_id.startswith("raw_job_")
    assert item.raw_posting_id == raw_posting_id
    assert item.status == ImportItemStatus.ACCEPTED.value
    repository.add_task.assert_not_called()
    assert (
        repository.add_raw_postings.call_args.args[0][0].external_id == item.external_id
    )
    assert repository.flush.await_count == 3


def test_service_refuses_to_stage_unapproved_discovery_candidate() -> None:
    session = MagicMock(spec=AsyncSession)
    repository = MagicMock(spec=ImportTaskRepository)
    task = make_import_task(
        origin=ImportTaskOrigin.DISCOVERY.value,
        review_status=ImportReviewStatus.PENDING.value,
        discovery_run_id="crawl_001",
    )
    item = ImportTaskItem(
        task_id=task.task_id,
        candidate_id="candidate_001",
        external_id="source:external:001",
        status=ImportItemStatus.PENDING_REVIEW.value,
    )
    repository.get_discovery_item_for_update = AsyncMock(return_value=(task, item))

    with pytest.raises(
        DiscoveryImportPreparationError,
        match="当前不能准备导入",
    ):
        asyncio.run(
            ImportService(
                repository, session, JobPostingCleaner()
            ).stage_discovered_candidate_in_transaction(
                task_id=task.task_id,
                candidate_id="candidate_001",
                command=RawJobPostingCommand(
                    external_id=item.external_id,
                    title="AI 工程师",
                    company=None,
                    location=None,
                    raw_text="足够长的岗位详情文本用于验证默认不能导入。",
                    url=None,
                    published_at=None,
                ),
            )
        )

    repository.add_raw_postings.assert_not_called()


def test_service_reprocesses_exactly_one_existing_raw_posting() -> None:
    session = MagicMock(spec=AsyncSession)
    repository = MagicMock(spec=ImportTaskRepository)
    repository.get_reprocessable_posting = AsyncMock(
        return_value=ImportReprocessablePosting(
            raw_posting_id="raw_job_existing",
            source_id="src_existing",
            external_id="external_existing",
        )
    )
    repository.flush = AsyncMock()

    result = asyncio.run(
        ImportService(
            repository,
            session,
            JobPostingCleaner(),
        ).reprocess_raw_posting_in_transaction(
            "raw_job_existing",
            reason="target cohort",
        )
    )

    assert result.accepted_count == 1
    task = repository.add_task.call_args.args[0]
    item = repository.add_task_items.call_args.args[0][0]
    assert task.source_id == "src_existing"
    assert item.raw_posting_id == "raw_job_existing"
    assert item.external_id == "external_existing"
    assert item.status == ImportItemStatus.ACCEPTED.value
    assert repository.flush.await_count == 2


def test_service_rejects_duplicate_cleaned_content_without_reprocessing() -> None:
    session = MagicMock(spec=AsyncSession)
    repository = MagicMock(spec=ImportTaskRepository)
    repository.source_exists = AsyncMock(return_value=True)
    repository.existing_external_ids = AsyncMock(return_value=set())
    repository.canonical_raw_posting_ids_by_content_hashes = AsyncMock(
        return_value={
            JobPostingCleaner()
            .clean(title="AI Engineer", raw_text="Build reliable AI systems.")
            .content_hash: "raw_job_canonical"
        }
    )
    repository.flush = AsyncMock()
    command = ImportJobPostingsCommand(
        source_id="src_test_001",
        items=[
            RawJobPostingCommand(
                external_id="job_copied_elsewhere",
                title="AI Engineer",
                company=None,
                location=None,
                raw_text="Build reliable AI systems.",
                url=None,
                published_at=None,
            )
        ],
    )

    result = asyncio.run(
        ImportService(
            repository, session, JobPostingCleaner()
        ).create_job_postings_import(command)
    )

    assert result.accepted_count == 1
    assert result.rejected_count == 0
    cleaned_posting = repository.add_cleaned_postings.call_args.args[0][0]
    assert cleaned_posting.canonical_raw_posting_id == "raw_job_canonical"
    assert cleaned_posting.dedup_status == "duplicate_content"
    task_item = repository.add_task_items.call_args.args[0][0]
    assert task_item.status == ImportItemStatus.ACCEPTED.value
    assert task_item.error_code == "DUPLICATE_CONTENT_REUSED"


def test_service_rejects_item_when_cleaning_produces_no_body() -> None:
    session = MagicMock(spec=AsyncSession)
    repository = MagicMock(spec=ImportTaskRepository)
    repository.source_exists = AsyncMock(return_value=True)
    repository.existing_external_ids = AsyncMock(return_value=set())
    repository.flush = AsyncMock()
    command = ImportJobPostingsCommand(
        source_id="src_test_001",
        items=[
            RawJobPostingCommand(
                external_id="job_empty_after_cleaning",
                title="AI Engineer",
                company=None,
                location=None,
                raw_text="---\n===",
                url=None,
                published_at=None,
            )
        ],
    )

    result = asyncio.run(
        ImportService(
            repository, session, JobPostingCleaner()
        ).create_job_postings_import(command)
    )

    assert result.accepted_count == 0
    assert result.rejected_count == 1
    repository.add_raw_postings.assert_not_called()
    repository.add_cleaned_postings.assert_not_called()
    session.begin_nested.assert_not_called()
    task_item = repository.add_task_items.call_args.args[0][0]
    assert task_item.status == "rejected"
    assert task_item.error_code == "CLEANING_EMPTY_CONTENT"
    assert task_item.raw_posting_id is None


def test_service_rejects_unknown_data_source() -> None:
    session = MagicMock(spec=AsyncSession)
    repository = MagicMock(spec=ImportTaskRepository)
    repository.source_exists = AsyncMock(return_value=False)

    with pytest.raises(SourceNotFoundError):
        asyncio.run(
            ImportService(
                repository, session, JobPostingCleaner()
            ).create_job_postings_import(import_command())
        )

    repository.add_task.assert_not_called()


def test_service_translates_integrity_error_and_rolls_back() -> None:
    session = MagicMock(spec=AsyncSession)
    session.rollback = AsyncMock()
    repository = MagicMock(spec=ImportTaskRepository)
    repository.source_exists = AsyncMock(return_value=True)
    repository.existing_external_ids = AsyncMock(return_value=set())
    repository.flush = AsyncMock(
        side_effect=IntegrityError("INSERT", {}, Exception("conflict"))
    )

    with pytest.raises(ImportConflictError):
        asyncio.run(
            ImportService(
                repository, session, JobPostingCleaner()
            ).create_job_postings_import(import_command())
        )

    session.rollback.assert_awaited_once_with()


def test_composable_import_creation_leaves_rollback_to_outer_transaction() -> None:
    session = MagicMock(spec=AsyncSession)
    session.rollback = AsyncMock()
    repository = MagicMock(spec=ImportTaskRepository)
    repository.source_exists = AsyncMock(return_value=True)
    repository.existing_external_ids = AsyncMock(return_value=set())
    repository.flush = AsyncMock(
        side_effect=IntegrityError("INSERT", {}, Exception("conflict"))
    )

    with pytest.raises(IntegrityError):
        asyncio.run(
            ImportService(
                repository,
                session,
                JobPostingCleaner(),
            ).create_job_postings_import_in_transaction(import_command())
        )

    session.rollback.assert_not_awaited()


class _FakeDriverError(Exception):
    """模拟 psycopg 的 StringDataRightTruncation（SQLSTATE 22001）。"""

    sqlstate = "22001"


def _column_constraint_error() -> DataError:
    return DataError(
        "INSERT INTO raw_job_postings",
        {},
        _FakeDriverError("value too long for type character varying(300)"),
    )


def test_service_truncates_derived_title_to_the_column_width() -> None:
    session = MagicMock(spec=AsyncSession)
    repository = MagicMock(spec=ImportTaskRepository)
    repository.source_exists = AsyncMock(return_value=True)
    repository.existing_external_ids = AsyncMock(return_value=set())
    repository.canonical_raw_posting_ids_by_content_hashes = AsyncMock(return_value={})
    repository.flush = AsyncMock()
    # 接口不接收标题，清洗层会把正文第一段当标题；第一段可长达 500 个字符，
    # 而 raw_job_postings.title 只有 String(300)。
    first_line = "负责构建可靠的人工智能平台并持续优化数据处理流程" * 16
    raw_text = f"{first_line}\n负责搭建数据处理流程并保障线上服务稳定运行。"
    command = ImportJobPostingsCommand(
        source_id="src_test_001",
        items=[
            RawJobPostingCommand(
                external_id="job_long_title",
                title=None,
                company=None,
                location=None,
                raw_text=raw_text,
                url=None,
                published_at=None,
            ),
            RawJobPostingCommand(
                external_id="job_short_title",
                title=None,
                company=None,
                location=None,
                raw_text="AI Engineer\nBuild reliable AI systems.",
                url=None,
                published_at=None,
            ),
        ],
    )

    result = asyncio.run(
        ImportService(
            repository, session, JobPostingCleaner()
        ).create_job_postings_import(command)
    )

    assert result.accepted_count == 2
    assert result.rejected_count == 0
    raw_postings = [
        call.args[0][0] for call in repository.add_raw_postings.call_args_list
    ]
    expected_title = JobPostingCleaner().clean(raw_text=raw_text).normalized_title
    assert len(expected_title) > 300
    assert raw_postings[0].title == expected_title[:300].rstrip()
    assert len(raw_postings[0].title) <= 300
    assert raw_postings[1].title == "AI Engineer"
    cleaned_posting = repository.add_cleaned_postings.call_args_list[0].args[0][0]
    # 清洗结果保留完整标题：内容哈希与抽取证据不受列宽影响。
    assert cleaned_posting.cleaning_result["normalized_title"] == expected_title


def test_service_rejects_only_the_item_that_violates_a_column_constraint() -> None:
    session = MagicMock(spec=AsyncSession)
    session.rollback = AsyncMock()
    repository = MagicMock(spec=ImportTaskRepository)
    repository.source_exists = AsyncMock(return_value=True)
    repository.existing_external_ids = AsyncMock(return_value=set())
    repository.canonical_raw_posting_ids_by_content_hashes = AsyncMock(return_value={})
    # 第一条岗位的原文行 flush 触发 22001；其后的 flush（第二条原文、第二条清洗
    # 结果、任务行、明细行）正常。
    repository.flush = AsyncMock(
        side_effect=[_column_constraint_error(), None, None, None, None]
    )
    raw_text = "AI Engineer\nBuild reliable AI systems."
    command = ImportJobPostingsCommand(
        source_id="src_test_001",
        items=[
            RawJobPostingCommand(
                external_id="job_rejected",
                title=None,
                company=None,
                location=None,
                raw_text=raw_text,
                url=None,
                published_at=None,
            ),
            RawJobPostingCommand(
                external_id="job_accepted",
                title=None,
                company=None,
                location=None,
                raw_text=raw_text,
                url=None,
                published_at=None,
            ),
        ],
    )

    result = asyncio.run(
        ImportService(
            repository, session, JobPostingCleaner()
        ).create_job_postings_import(command)
    )

    assert result.accepted_count == 1
    assert result.rejected_count == 1
    assert session.begin_nested.call_count == 2
    session.rollback.assert_not_awaited()
    assert repository.flush.await_count == 5
    task = repository.add_task.call_args.args[0]
    assert (task.accepted_count, task.rejected_count) == (1, 1)
    task_items = {
        item.external_id: item for item in repository.add_task_items.call_args.args[0]
    }
    rejected = task_items["job_rejected"]
    assert rejected.status == ImportItemStatus.REJECTED.value
    assert rejected.raw_posting_id is None
    assert rejected.error_code == "DATA_VALUE_INVALID"
    assert "22001" in rejected.error_message
    assert "character varying(300)" in rejected.error_message
    accepted = task_items["job_accepted"]
    assert accepted.status == ImportItemStatus.ACCEPTED.value
    assert accepted.error_code is None
    # 被拒绝条目不能成为同内容后续条目的 canonical，否则会引用悬空外键。
    cleaned_posting = repository.add_cleaned_postings.call_args.args[0][0]
    assert cleaned_posting.raw_posting_id == accepted.raw_posting_id
    assert cleaned_posting.canonical_raw_posting_id is None
    assert cleaned_posting.dedup_status == "canonical"


def _preparing_discovery_repository() -> tuple[MagicMock, ImportTask, ImportTaskItem]:
    repository = MagicMock(spec=ImportTaskRepository)
    task = make_import_task(
        origin=ImportTaskOrigin.DISCOVERY.value,
        review_status=ImportReviewStatus.PREPARING.value,
        discovery_run_id="crawl_001",
    )
    item = ImportTaskItem(
        task_id=task.task_id,
        candidate_id="candidate_001",
        external_id="source:external:001",
        status=ImportItemStatus.PENDING_REVIEW.value,
    )
    repository.get_discovery_item_for_update = AsyncMock(return_value=(task, item))
    repository.existing_external_ids = AsyncMock(return_value=set())
    repository.lock_content_hashes = AsyncMock()
    repository.canonical_raw_posting_ids_by_content_hashes = AsyncMock(return_value={})
    return repository, task, item


def test_service_reports_column_constraint_error_for_discovery_candidate() -> None:
    session = MagicMock(spec=AsyncSession)
    repository, task, item = _preparing_discovery_repository()
    repository.flush = AsyncMock(side_effect=_column_constraint_error())

    with pytest.raises(DiscoveryImportPreparationError) as caught:
        asyncio.run(
            ImportService(
                repository, session, JobPostingCleaner()
            ).stage_discovered_candidate_in_transaction(
                task_id=task.task_id,
                candidate_id="candidate_001",
                command=RawJobPostingCommand(
                    external_id=item.external_id,
                    title="AI 工程师",
                    company=None,
                    location="上海",
                    raw_text="AI 工程师\n负责构建可靠的人工智能平台和数据处理流程。",
                    url=None,
                    published_at=None,
                ),
            )
        )

    assert caught.value.code == "DATA_VALUE_INVALID"
    assert "22001" in str(caught.value)
    assert item.status == ImportItemStatus.PENDING_REVIEW.value
    assert item.raw_posting_id is None


def test_service_bounds_discovery_candidate_columns_after_normalization() -> None:
    session = MagicMock(spec=AsyncSession)
    repository, task, item = _preparing_discovery_repository()
    repository.flush = AsyncMock()
    # NFKC 会把 ㎞ 展开成 km：300 个字符的标题规范化后变成 600 个字符。
    raw_posting_id = asyncio.run(
        ImportService(
            repository, session, JobPostingCleaner()
        ).stage_discovered_candidate_in_transaction(
            task_id=task.task_id,
            candidate_id="candidate_001",
            command=RawJobPostingCommand(
                external_id=item.external_id,
                title="㎞" * 300,
                company="示" * 301,
                location="沪" * 250,
                raw_text="AI 工程师\n负责构建可靠的人工智能平台和数据处理流程。",
                url=None,
                published_at=None,
            ),
        )
    )

    assert item.raw_posting_id == raw_posting_id
    raw_posting = repository.add_raw_postings.call_args.args[0][0]
    assert raw_posting.title == "km" * 150
    assert raw_posting.company == "示" * 300
    assert raw_posting.location == "沪" * 200
    cleaned_posting = repository.add_cleaned_postings.call_args.args[0][0]
    assert cleaned_posting.cleaning_result["normalized_title"] == "km" * 300


def test_repository_batches_content_hash_advisory_locks() -> None:
    session = MagicMock(spec=AsyncSession)
    session.execute = AsyncMock()

    asyncio.run(
        ImportTaskRepository(session).lock_content_hashes(
            ["b" * 64, "a" * 64, "b" * 64]
        )
    )

    assert session.execute.await_count == 1
    statement = session.execute.await_args.args[0]
    compiled = " ".join(str(statement).split())
    assert "ORDER BY content_hash_locks.lock_name" in compiled


def test_service_batches_content_hash_checks_for_many_postings() -> None:
    session = MagicMock(spec=AsyncSession)
    repository = MagicMock(spec=ImportTaskRepository)
    repository.source_exists = AsyncMock(return_value=True)
    repository.existing_external_ids = AsyncMock(return_value=set())
    repository.lock_content_hashes = AsyncMock()
    repository.canonical_raw_posting_ids_by_content_hashes = AsyncMock(return_value={})
    repository.flush = AsyncMock()
    command = ImportJobPostingsCommand(
        source_id="src_test_001",
        items=[
            RawJobPostingCommand(
                external_id=f"job_{index:02d}",
                title=f"Engineer {index:02d}",
                company=None,
                location=None,
                raw_text=f"Engineer {index:02d}\nBuild service {index:02d}.",
                url=None,
                published_at=None,
            )
            for index in range(20)
        ],
    )

    result = asyncio.run(
        ImportService(
            repository, session, JobPostingCleaner()
        ).create_job_postings_import(command)
    )

    assert result.accepted_count == 20
    repository.lock_content_hashes.assert_awaited_once()
    locked_hashes = repository.lock_content_hashes.await_args.args[0]
    assert len(set(locked_hashes)) == 20
    repository.canonical_raw_posting_ids_by_content_hashes.assert_awaited_once_with(
        locked_hashes
    )


def test_repository_lists_filtered_import_tasks() -> None:
    session = MagicMock(spec=AsyncSession)
    session.scalar = AsyncMock(return_value=3)
    scalar_result = MagicMock()
    scalar_result.all.return_value = [make_import_task()]
    session.scalars = AsyncMock(return_value=scalar_result)

    tasks, total = asyncio.run(
        ImportTaskRepository(session).list(
            page=2,
            page_size=1,
            status="pending",
            source_id="src_test_001",
        )
    )

    assert tasks[0].task_id == "task_import_001"
    assert total == 3
    count_query = session.scalar.await_args.args[0]
    page_query = session.scalars.await_args.args[0]
    assert "import_tasks.status" in str(count_query)
    assert "import_tasks.source_id" in str(count_query)
    assert "import_tasks.deleted_at IS NULL" in str(count_query)
    assert "import_tasks.deleted_at IS NULL" in str(page_query)
    assert page_query._offset_clause.value == 1
    assert page_query._limit_clause.value == 1


def test_repository_counts_items_waiting_to_start() -> None:
    session = MagicMock(spec=AsyncSession)
    result = MagicMock()
    result.all.return_value = [
        ("task_import_001", 3),
        ("task_import_002", 1),
    ]
    session.execute = AsyncMock(return_value=result)

    counts = asyncio.run(
        ImportTaskRepository(session).pending_item_counts(
            ["task_import_001", "task_import_002"]
        )
    )

    assert counts == {"task_import_001": 3, "task_import_002": 1}
    query = session.execute.await_args.args[0]
    assert "import_task_items.status" in str(query)
    assert "GROUP BY import_task_items.task_id" in str(query)


def test_repository_soft_deletes_only_visible_import_tasks() -> None:
    deleted_at = datetime(2026, 8, 24, 9, 30, tzinfo=UTC)
    session = MagicMock(spec=AsyncSession)
    result = MagicMock(rowcount=4)
    session.execute = AsyncMock(return_value=result)

    deleted_count = asyncio.run(
        ImportTaskRepository(session).soft_delete_all(deleted_at=deleted_at)
    )

    assert deleted_count == 4
    statement = session.execute.await_args.args[0]
    compiled = str(statement.compile(compile_kwargs={"literal_binds": True}))
    assert "UPDATE import_tasks" in compiled
    assert "import_tasks.deleted_at IS NULL" in compiled
    assert "deleted_at='2026-08-24 09:30:00+00:00'" in compiled


def test_repository_lists_review_pending_import_tasks_before_fifo_history() -> None:
    session = MagicMock(spec=AsyncSession)
    session.scalar = AsyncMock(return_value=0)
    scalar_result = MagicMock()
    scalar_result.all.return_value = []
    session.scalars = AsyncMock(return_value=scalar_result)

    asyncio.run(
        ImportTaskRepository(session).list(
            page=1,
            page_size=20,
            status=None,
            source_id=None,
        )
    )

    statement = session.scalars.await_args.args[0]
    query = str(statement.compile(compile_kwargs={"literal_binds": True}))
    assert (
        "CASE WHEN (import_tasks.review_status = 'pending') THEN 0 ELSE 1 END ASC"
        in query
    )
    assert "import_tasks.created_at ASC" in query
    assert "import_tasks.task_id ASC" in query


def test_repository_cancels_active_tasks_and_pending_items() -> None:
    now = datetime(2026, 8, 24, 9, 30, tzinfo=UTC)
    task = make_import_task(
        status=TaskStatus.RUNNING.value,
        origin=ImportTaskOrigin.MANUAL.value,
        review_status=ImportReviewStatus.NOT_REQUIRED.value,
        locked_by="worker-1",
        locked_until=now,
    )
    pending_item = ImportTaskItem(
        item_id=31,
        task_id=task.task_id,
        raw_posting_id="raw_job_31",
        external_id="job_pending",
        status=ImportItemStatus.ACCEPTED.value,
        locked_by="worker-1",
        locked_until=now,
    )
    session = MagicMock(spec=AsyncSession)
    task_rows = MagicMock()
    task_rows.all.return_value = [task]
    item_rows = MagicMock()
    item_rows.all.return_value = [pending_item]
    session.scalars = AsyncMock(side_effect=[task_rows, item_rows])

    cancelled = asyncio.run(
        ImportTaskRepository(session).cancel_tasks([task.task_id], now=now)
    )

    assert cancelled == [task.task_id]
    assert task.status == TaskStatus.CANCELLED.value
    assert task.progress == Decimal("1")
    assert task.message == "导入任务已取消，未处理的岗位不会继续导入"
    assert task.locked_by is None
    assert task.locked_until is None
    assert pending_item.status == ImportItemStatus.REJECTED.value
    assert pending_item.error_code == "IMPORT_TASK_CANCELLED"
    assert pending_item.finished_at == now
    cancellation_query = session.scalars.await_args_list[0].args[0]
    cancellation_sql = str(
        cancellation_query.compile(compile_kwargs={"literal_binds": True})
    )
    assert "import_tasks.review_status IN ('preparing', 'approved')" in cancellation_sql
    raw_posting_update = session.execute.await_args_list[0].args[0]
    candidate_update = session.execute.await_args_list[1].args[0]
    assert "UPDATE raw_job_postings" in str(raw_posting_update)
    assert TaskStatus.CANCELLED.value in raw_posting_update.compile().params.values()
    assert "UPDATE job_candidates" in str(candidate_update)
    assert "import_task_id" in str(candidate_update)


def test_repository_skips_terminal_or_review_pending_tasks_when_cancelling() -> None:
    session = MagicMock(spec=AsyncSession)
    task_rows = MagicMock()
    task_rows.all.return_value = []
    session.scalars = AsyncMock(return_value=task_rows)

    cancelled = asyncio.run(
        ImportTaskRepository(session).cancel_tasks(
            ["task_import_terminal", "task_import_review"],
            now=datetime.now(UTC),
        )
    )

    assert cancelled == []
    assert session.scalars.await_count == 1


def test_repository_lists_rerunnable_items_with_cleaning_data() -> None:
    session = MagicMock(spec=AsyncSession)
    query_result = MagicMock()
    query_result.all.return_value = [
        MagicMock(raw_posting_id="raw_job_001", external_id="job_001"),
        MagicMock(raw_posting_id="raw_job_002", external_id="job_002"),
    ]
    session.execute = AsyncMock(return_value=query_result)

    items = asyncio.run(
        ImportTaskRepository(session).list_rerunnable_items("task_import_001")
    )

    assert items == [
        ImportRerunItem("raw_job_001", "job_001"),
        ImportRerunItem("raw_job_002", "job_002"),
    ]
    query = str(session.execute.await_args.args[0])
    assert "JOIN raw_job_postings" in query
    assert "JOIN cleaned_job_postings" in query
    assert "import_task_items.task_id" in query


def test_import_worker_claim_excludes_tasks_waiting_for_review() -> None:
    session = MagicMock(spec=AsyncSession)
    session.scalar = AsyncMock(return_value=None)

    claim = asyncio.run(
        ImportTaskRepository(session).claim_next_task(
            worker_id="import-worker-1",
            now=datetime.now(UTC),
            locked_until=datetime.now(UTC),
        )
    )

    assert claim is None
    statement = session.scalar.await_args.args[0]
    sql = str(statement.compile(compile_kwargs={"literal_binds": True}))
    assert "import_tasks.origin = 'manual'" in sql
    assert "import_tasks.review_status = 'not_required'" in sql
    assert "import_tasks.origin = 'discovery'" in sql
    assert "import_tasks.review_status = 'approved'" in sql
    assert (
        "CASE WHEN (import_tasks.origin = 'discovery' AND "
        "import_tasks.review_status = 'approved') THEN 0 ELSE 1 END ASC"
        in sql
    )


def test_repository_lists_failed_import_items_with_error_details() -> None:
    now = datetime.now(UTC)
    session = MagicMock(spec=AsyncSession)
    session.scalar = AsyncMock(return_value=1)
    query_result = MagicMock()
    query_result.all.return_value = [
        MagicMock(
            item_id=31,
            raw_posting_id="raw_job_031",
            candidate_id=None,
            external_id="job_031",
            title="PDK 经理",
            location=None,
            source_url=None,
            published_at=None,
            status=ImportItemStatus.FAILED.value,
            error_code="LLM_EXTRACTION_FAILED",
            error_message="模型输出超过最大重试次数",
            created_at=now,
            updated_at=now,
            evaluation_id=None,
        )
    ]
    session.execute = AsyncMock(return_value=query_result)

    items, total = asyncio.run(
        ImportTaskRepository(session).list_items(
            "task_import_001",
            page=2,
            page_size=1,
            status=ImportItemStatus.FAILED.value,
        )
    )

    assert total == 1
    assert items == [
        ImportTaskItemRecord(
            item_id=31,
            raw_posting_id="raw_job_031",
            external_id="job_031",
            title="PDK 经理",
            status="failed",
            error_code="LLM_EXTRACTION_FAILED",
            error_message="模型输出超过最大重试次数",
            created_at=now,
            updated_at=now,
        )
    ]
    count_query = session.scalar.await_args.args[0]
    page_query = session.execute.await_args.args[0]
    assert "import_task_items.status" in str(count_query)
    assert "LEFT OUTER JOIN raw_job_postings" in str(page_query)
    assert "LATERAL" in str(page_query)
    assert ImportItemStatus.FAILED.value in page_query.compile().params.values()
    assert page_query._offset_clause.value == 1
    assert page_query._limit_clause.value == 1


def test_service_lists_import_task_page() -> None:
    session = MagicMock(spec=AsyncSession)
    repository = MagicMock(spec=ImportTaskRepository)
    repository.list = AsyncMock(return_value=([make_import_task()], 3))
    repository.pending_item_counts = AsyncMock(return_value={"task_import_001": 1})

    result = asyncio.run(
        ImportService(repository, session, JobPostingCleaner()).list_tasks(
            page=1,
            page_size=2,
            status=TaskStatus.PENDING,
            source_id="src_test_001",
        )
    )

    assert result.total == 3
    assert result.has_next is True
    assert result.items[0].source_id == "src_test_001"
    assert result.items[0].accepted_count == 1
    assert result.items[0].pending_count == 1
    repository.list.assert_awaited_once_with(
        page=1,
        page_size=2,
        status="pending",
        source_id="src_test_001",
    )
    repository.pending_item_counts.assert_awaited_once_with(["task_import_001"])


def test_service_soft_deletes_import_task_history() -> None:
    session = MagicMock(spec=AsyncSession)
    repository = MagicMock(spec=ImportTaskRepository)
    repository.soft_delete_all = AsyncMock(return_value=5)

    result = asyncio.run(
        ImportService(repository, session, JobPostingCleaner()).clear_task_history()
    )

    assert result.deleted_count == 5
    assert result.deleted_at.tzinfo is UTC
    repository.soft_delete_all.assert_awaited_once_with(
        deleted_at=result.deleted_at,
    )


def test_service_cancels_one_active_import_task() -> None:
    session = MagicMock(spec=AsyncSession)
    repository = MagicMock(spec=ImportTaskRepository)
    repository.get = AsyncMock(return_value=make_import_task())
    repository.cancel_tasks = AsyncMock(return_value=["task_import_001"])

    result = asyncio.run(
        ImportService(repository, session, JobPostingCleaner()).cancel_task(
            "task_import_001"
        )
    )

    assert result == ImportTaskCancelResult(
        task_id="task_import_001",
        status=TaskStatus.CANCELLED.value,
    )
    repository.cancel_tasks.assert_awaited_once()


def test_service_rejects_cancelling_terminal_import_task() -> None:
    session = MagicMock(spec=AsyncSession)
    repository = MagicMock(spec=ImportTaskRepository)
    repository.get = AsyncMock(
        return_value=make_import_task(status=TaskStatus.SUCCEEDED.value)
    )
    repository.cancel_tasks = AsyncMock(return_value=[])

    with pytest.raises(ImportTaskNotCancellableError):
        asyncio.run(
            ImportService(repository, session, JobPostingCleaner()).cancel_task(
                "task_import_001"
            )
        )


def test_service_reports_batch_cancellation_and_skips_other_tasks() -> None:
    session = MagicMock(spec=AsyncSession)
    repository = MagicMock(spec=ImportTaskRepository)
    repository.cancel_tasks = AsyncMock(return_value=["task_import_001"])

    result = asyncio.run(
        ImportService(repository, session, JobPostingCleaner()).cancel_tasks(
            ["task_import_001", "task_import_002", "task_import_001"]
        )
    )

    assert result == ImportTaskBatchCancelResult(
        requested_count=2,
        cancelled_count=1,
        skipped_count=1,
        cancelled_task_ids=["task_import_001"],
        skipped_task_ids=["task_import_002"],
    )
    repository.cancel_tasks.assert_awaited_once()
    args, kwargs = repository.cancel_tasks.await_args
    assert args == (["task_import_001", "task_import_002"],)
    assert kwargs["now"].tzinfo is UTC


def test_service_reruns_terminal_task_without_modifying_source() -> None:
    source_task = make_import_task(
        status=TaskStatus.FAILED.value,
        accepted_count=2,
        rejected_count=1,
        processed_count=2,
        failed_count=2,
        progress=Decimal("1"),
        message="岗位数据 LLM 抽取全部失败",
    )
    source_values = {
        "task_id": source_task.task_id,
        "status": source_task.status,
        "processed_count": source_task.processed_count,
        "failed_count": source_task.failed_count,
        "message": source_task.message,
    }
    session = MagicMock(spec=AsyncSession)
    repository = MagicMock(spec=ImportTaskRepository)
    repository.get = AsyncMock(return_value=source_task)
    repository.list_rerunnable_items = AsyncMock(
        return_value=[
            ImportRerunItem("raw_job_001", "job_001"),
            ImportRerunItem("raw_job_002", "job_002"),
        ]
    )
    repository.flush = AsyncMock()

    result = asyncio.run(
        ImportService(repository, session, JobPostingCleaner()).rerun_task(
            source_task.task_id
        )
    )

    assert result.task_id.startswith("task_import_")
    assert result.task_id != source_task.task_id
    assert result.status == TaskStatus.PENDING.value
    assert result.accepted_count == 2
    assert result.rejected_count == 0
    assert {
        "task_id": source_task.task_id,
        "status": source_task.status,
        "processed_count": source_task.processed_count,
        "failed_count": source_task.failed_count,
        "message": source_task.message,
    } == source_values

    new_task = repository.add_task.call_args.args[0]
    assert new_task.task_id == result.task_id
    assert new_task.source_id == source_task.source_id
    assert new_task.progress == 0
    assert source_task.task_id not in new_task.message
    assert "历史运行" in new_task.message
    new_items = repository.add_task_items.call_args.args[0]
    assert {item.task_id for item in new_items} == {result.task_id}
    assert {item.raw_posting_id for item in new_items} == {
        "raw_job_001",
        "raw_job_002",
    }
    assert {item.status for item in new_items} == {"accepted"}
    assert repository.flush.await_count == 2
    repository.list_rerunnable_items.assert_awaited_once_with(
        source_task.task_id,
        status=None,
    )


def test_service_retries_only_failed_items_without_modifying_source() -> None:
    source_task = make_import_task(
        status=TaskStatus.SUCCEEDED.value,
        accepted_count=2,
        processed_count=2,
        failed_count=1,
        progress=Decimal("1"),
    )
    session = MagicMock(spec=AsyncSession)
    repository = MagicMock(spec=ImportTaskRepository)
    repository.get = AsyncMock(return_value=source_task)
    repository.list_rerunnable_items = AsyncMock(
        return_value=[ImportRerunItem("raw_job_failed", "job_failed")]
    )
    repository.flush = AsyncMock()

    result = asyncio.run(
        ImportService(repository, session, JobPostingCleaner()).retry_failed_task(
            source_task.task_id
        )
    )

    assert result.status == TaskStatus.PENDING.value
    assert result.accepted_count == 1
    assert result.rejected_count == 0
    repository.list_rerunnable_items.assert_awaited_once_with(
        source_task.task_id,
        status=ImportItemStatus.FAILED.value,
    )
    new_task = repository.add_task.call_args.args[0]
    assert source_task.task_id not in new_task.message
    assert "历史运行" in new_task.message
    assert "仅重试失败条目" in new_task.message
    new_items = repository.add_task_items.call_args.args[0]
    assert [(item.raw_posting_id, item.status) for item in new_items] == [
        ("raw_job_failed", ImportItemStatus.ACCEPTED.value)
    ]


def test_service_lists_failed_task_items() -> None:
    now = datetime.now(UTC)
    session = MagicMock(spec=AsyncSession)
    repository = MagicMock(spec=ImportTaskRepository)
    repository.get = AsyncMock(return_value=make_import_task())
    repository.list_items = AsyncMock(
        return_value=(
            [
                ImportTaskItemRecord(
                    item_id=31,
                    raw_posting_id="raw_job_031",
                    external_id="job_031",
                    title="PDK 经理",
                    status="failed",
                    error_code="LLM_EXTRACTION_FAILED",
                    error_message="模型输出超过最大重试次数",
                    created_at=now,
                    updated_at=now,
                )
            ],
            3,
        )
    )

    result = asyncio.run(
        ImportService(repository, session, JobPostingCleaner()).list_task_items(
            "task_import_001",
            page=1,
            page_size=2,
            status=ImportItemStatus.FAILED,
        )
    )

    assert result.total == 3
    assert result.has_next is True
    assert result.items[0].error_code == "LLM_EXTRACTION_FAILED"
    repository.list_items.assert_awaited_once_with(
        "task_import_001",
        page=1,
        page_size=2,
        status="failed",
    )


@pytest.mark.parametrize("task_status", [TaskStatus.PENDING, TaskStatus.RUNNING])
def test_service_rejects_rerun_for_non_terminal_task(
    task_status: TaskStatus,
) -> None:
    session = MagicMock(spec=AsyncSession)
    repository = MagicMock(spec=ImportTaskRepository)
    repository.get = AsyncMock(return_value=make_import_task(status=task_status.value))
    repository.list_rerunnable_items = AsyncMock()

    with pytest.raises(ImportTaskNotRerunnableError):
        asyncio.run(
            ImportService(repository, session, JobPostingCleaner()).rerun_task(
                "task_import_001"
            )
        )

    repository.list_rerunnable_items.assert_not_awaited()
    repository.add_task.assert_not_called()


def test_service_rejects_rerun_when_source_task_has_no_processable_items() -> None:
    session = MagicMock(spec=AsyncSession)
    repository = MagicMock(spec=ImportTaskRepository)
    repository.get = AsyncMock(
        return_value=make_import_task(status=TaskStatus.FAILED.value)
    )
    repository.list_rerunnable_items = AsyncMock(return_value=[])

    with pytest.raises(ImportTaskNotRerunnableError):
        asyncio.run(
            ImportService(repository, session, JobPostingCleaner()).rerun_task(
                "task_import_001"
            )
        )

    repository.add_task.assert_not_called()


def test_service_rejects_retry_when_source_task_has_no_retryable_failures() -> None:
    session = MagicMock(spec=AsyncSession)
    repository = MagicMock(spec=ImportTaskRepository)
    repository.get = AsyncMock(
        return_value=make_import_task(status=TaskStatus.SUCCEEDED.value)
    )
    repository.list_rerunnable_items = AsyncMock(return_value=[])

    with pytest.raises(
        ImportTaskNotRerunnableError,
        match="没有可重试的失败岗位数据",
    ):
        asyncio.run(
            ImportService(repository, session, JobPostingCleaner()).retry_failed_task(
                "task_import_001"
            )
        )

    repository.list_rerunnable_items.assert_awaited_once_with(
        "task_import_001",
        status=ImportItemStatus.FAILED.value,
    )
    repository.add_task.assert_not_called()


def test_service_rejects_rerun_when_source_task_is_missing() -> None:
    session = MagicMock(spec=AsyncSession)
    repository = MagicMock(spec=ImportTaskRepository)
    repository.get = AsyncMock(return_value=None)

    with pytest.raises(ImportTaskNotFoundError):
        asyncio.run(
            ImportService(repository, session, JobPostingCleaner()).rerun_task(
                "task_missing"
            )
        )

    repository.add_task.assert_not_called()


def test_service_rolls_back_when_rerun_task_conflicts() -> None:
    source_task = make_import_task(status=TaskStatus.FAILED.value)
    session = MagicMock(spec=AsyncSession)
    session.rollback = AsyncMock()
    repository = MagicMock(spec=ImportTaskRepository)
    repository.get = AsyncMock(return_value=source_task)
    repository.list_rerunnable_items = AsyncMock(
        return_value=[ImportRerunItem("raw_job_001", "job_001")]
    )
    repository.flush = AsyncMock(
        side_effect=IntegrityError("INSERT", {}, Exception("conflict"))
    )

    with pytest.raises(ImportConflictError):
        asyncio.run(
            ImportService(repository, session, JobPostingCleaner()).rerun_task(
                source_task.task_id
            )
        )

    session.rollback.assert_awaited_once_with()


def test_import_endpoint_returns_accepted_task() -> None:
    service = MagicMock(spec=ImportService)
    service.create_job_postings_import = AsyncMock(
        return_value=ImportAcceptedResult(
            task_id="task_import_001",
            status="pending",
            accepted_count=1,
            rejected_count=2,
        )
    )

    result = asyncio.run(import_job_postings(import_payload(), service))

    assert result["success"] is True
    assert result["data"] == {
        "task_id": "task_import_001",
        "status": "pending",
        "accepted_count": 1,
        "rejected_count": 2,
    }
    command = service.create_job_postings_import.await_args.args[0]
    assert command.items[0].raw_text == "AI Engineer\nBuild reliable AI systems."
    assert command.items[0].title is None
    assert command.items[0].company == "Example Inc."
    assert not hasattr(command.items[0], "job_number")


def test_list_import_tasks_endpoint_returns_pagination() -> None:
    task = make_import_task()
    service = MagicMock(spec=ImportService)
    service.list_tasks = AsyncMock(
        return_value=ImportTaskPageResult(
            items=[
                ImportTaskSummaryResult(
                    task_id=task.task_id,
                    source_id=task.source_id,
                    task_type="import_job_postings",
                    status=task.status,
                    progress=float(task.progress),
                    accepted_count=task.accepted_count,
                    pending_count=1,
                    rejected_count=task.rejected_count,
                    processed_count=task.processed_count,
                    failed_count=task.failed_count,
                    message=task.message,
                    created_at=task.created_at,
                    updated_at=task.updated_at,
                )
            ],
            page=1,
            page_size=20,
            total=1,
            has_next=False,
        )
    )

    result = asyncio.run(
        list_import_tasks(
            service=service,
            page=1,
            page_size=20,
            task_status=TaskStatus.PENDING,
            source_id="src_test_001",
        )
    )

    assert result["success"] is True
    assert result["data"]["total"] == 1
    assert result["data"]["items"][0]["task_id"] == "task_import_001"
    assert result["data"]["items"][0]["source_id"] == "src_test_001"
    assert result["data"]["items"][0]["pending_count"] == 1


def test_clear_import_tasks_endpoint_returns_soft_delete_summary() -> None:
    deleted_at = datetime(2026, 8, 24, 9, 30, tzinfo=UTC)
    service = MagicMock(spec=ImportService)
    service.clear_task_history = AsyncMock(
        return_value=ImportTaskClearResult(
            deleted_count=3,
            deleted_at=deleted_at,
        )
    )

    result = asyncio.run(clear_import_tasks(service))

    assert result["success"] is True
    assert result["data"] == {
        "deleted_count": 3,
        "deleted_at": "2026-08-24T09:30:00Z",
    }
    service.clear_task_history.assert_awaited_once_with()


def test_cancel_import_task_endpoint_returns_cancelled_task() -> None:
    service = MagicMock(spec=ImportService)
    service.cancel_task = AsyncMock(
        return_value=ImportTaskCancelResult(
            task_id="task_import_001",
            status=TaskStatus.CANCELLED.value,
        )
    )

    result = asyncio.run(cancel_import_task("task_import_001", service))

    assert result["success"] is True
    assert result["data"] == {
        "task_id": "task_import_001",
        "status": "cancelled",
    }
    service.cancel_task.assert_awaited_once_with("task_import_001")


def test_cancel_import_task_endpoint_returns_409_for_non_cancellable_task() -> None:
    service = MagicMock(spec=ImportService)
    service.cancel_task = AsyncMock(
        side_effect=ImportTaskNotCancellableError(
            "只有等待处理或处理中的实际导入任务可以取消"
        )
    )

    result = asyncio.run(cancel_import_task("task_import_001", service))

    assert isinstance(result, JSONResponse)
    assert result.status_code == 409
    assert json.loads(result.body)["error"]["code"] == "IMPORT_TASK_NOT_CANCELLABLE"


def test_cancel_import_tasks_endpoint_returns_batch_summary() -> None:
    service = MagicMock(spec=ImportService)
    service.cancel_tasks = AsyncMock(
        return_value=ImportTaskBatchCancelResult(
            requested_count=2,
            cancelled_count=1,
            skipped_count=1,
            cancelled_task_ids=["task_import_001"],
            skipped_task_ids=["task_import_002"],
        )
    )

    result = asyncio.run(
        cancel_import_tasks(
            CancelImportTasksRequest(
                task_ids=["task_import_001", "task_import_002"]
            ),
            service,
        )
    )

    assert result["success"] is True
    assert result["data"]["cancelled_count"] == 1
    assert result["data"]["skipped_task_ids"] == ["task_import_002"]
    service.cancel_tasks.assert_awaited_once_with(
        ["task_import_001", "task_import_002"]
    )


def test_list_import_task_items_endpoint_returns_failure_details() -> None:
    now = datetime.now(UTC)
    service = MagicMock(spec=ImportService)
    service.list_task_items = AsyncMock(
        return_value=ImportTaskItemPageResult(
            items=[
                ImportTaskItemResult(
                    item_id=31,
                    raw_posting_id="raw_job_031",
                    external_id="job_031",
                    title="PDK 经理",
                    status="failed",
                    error_code="LLM_EXTRACTION_FAILED",
                    error_message="模型输出超过最大重试次数",
                    created_at=now,
                    updated_at=now,
                )
            ],
            page=1,
            page_size=20,
            total=1,
            has_next=False,
        )
    )

    result = asyncio.run(
        list_import_task_items(
            "task_import_001",
            service,
            page=1,
            page_size=20,
            item_status=ImportItemStatus.FAILED,
        )
    )

    assert result["success"] is True
    assert result["data"]["items"][0] == {
        "item_id": 31,
        "raw_posting_id": "raw_job_031",
        "candidate_id": None,
        "external_id": "job_031",
        "title": "PDK 经理",
        "location": None,
        "source_url": None,
        "published_at": None,
        "status": "failed",
        "error_code": "LLM_EXTRACTION_FAILED",
        "error_message": "模型输出超过最大重试次数",
        "created_at": now.isoformat().replace("+00:00", "Z"),
        "updated_at": now.isoformat().replace("+00:00", "Z"),
        "quality_scores": None,
    }
    service.list_task_items.assert_awaited_once_with(
        "task_import_001",
        page=1,
        page_size=20,
        status=ImportItemStatus.FAILED,
    )


def test_list_import_task_items_endpoint_returns_404_when_task_is_missing() -> None:
    service = MagicMock(spec=ImportService)
    service.list_task_items = AsyncMock(
        side_effect=ImportTaskNotFoundError("task_missing")
    )

    result = asyncio.run(
        list_import_task_items(
            "task_missing",
            service,
            page=1,
            page_size=20,
            item_status=ImportItemStatus.FAILED,
        )
    )

    assert isinstance(result, JSONResponse)
    assert result.status_code == 404
    assert json.loads(result.body)["error"]["code"] == "IMPORT_TASK_NOT_FOUND"


def test_review_discovery_import_endpoint_forwards_selected_items_and_actor() -> None:
    now = datetime.now(UTC)
    service = MagicMock(spec=SourceDiscoveryService)
    service.review_import_task = AsyncMock(
        return_value=DiscoveryImportReviewOutcome(
            task_id="task_discovery_1",
            import_task_id="task_import_selected_1",
            status=TaskStatus.PENDING.value,
            review_status=ImportReviewStatus.PENDING.value,
            selected_count=2,
            rejected_count=0,
            pending_count=1,
            reviewed_at=now,
            reviewed_by_actor_id="actor_admin",
        )
    )
    request = MagicMock()
    request.state.principal.actor_id = "actor_admin"
    payload = ReviewDiscoveryImportTaskRequest(
        decision="approve",
        selected_item_ids=[2, 3],
    )

    result = asyncio.run(
        review_discovery_import_task(
            "task_discovery_1",
            payload,
            request,
            service,
        )
    )

    assert result["success"] is True
    assert result["data"]["selected_count"] == 2
    assert result["data"]["rejected_count"] == 0
    assert result["data"]["pending_count"] == 1
    assert result["data"]["import_task_id"] == "task_import_selected_1"
    command = service.review_import_task.await_args.args[0]
    assert command.task_id == "task_discovery_1"
    assert command.selection_mode == "selected"
    assert command.selected_item_ids == (2, 3)
    assert command.actor_id == "actor_admin"


def test_import_endpoint_returns_404_for_unknown_source() -> None:
    service = MagicMock(spec=ImportService)
    service.create_job_postings_import = AsyncMock(
        side_effect=SourceNotFoundError("src_missing")
    )

    result = asyncio.run(import_job_postings(import_payload(), service))

    assert isinstance(result, JSONResponse)
    assert result.status_code == 404
    assert json.loads(result.body)["error"]["code"] == "DATA_SOURCE_NOT_FOUND"


def test_rerun_import_endpoint_returns_new_accepted_task() -> None:
    service = MagicMock(spec=ImportService)
    service.rerun_task = AsyncMock(
        return_value=ImportAcceptedResult(
            task_id="task_import_new",
            status=TaskStatus.PENDING.value,
            accepted_count=2,
            rejected_count=0,
        )
    )

    result = asyncio.run(rerun_import_task("task_import_old", service))

    assert result["success"] is True
    assert result["data"] == {
        "task_id": "task_import_new",
        "status": "pending",
        "accepted_count": 2,
        "rejected_count": 0,
    }
    service.rerun_task.assert_awaited_once_with("task_import_old")


def test_retry_failed_import_endpoint_returns_new_accepted_task() -> None:
    service = MagicMock(spec=ImportService)
    service.retry_failed_task = AsyncMock(
        return_value=ImportAcceptedResult(
            task_id="task_import_retry",
            status=TaskStatus.PENDING.value,
            accepted_count=1,
            rejected_count=0,
        )
    )

    result = asyncio.run(retry_failed_import_task("task_import_old", service))

    assert result["success"] is True
    assert result["data"] == {
        "task_id": "task_import_retry",
        "status": "pending",
        "accepted_count": 1,
        "rejected_count": 0,
    }
    service.retry_failed_task.assert_awaited_once_with("task_import_old")


def test_retry_failed_import_endpoint_returns_409_without_failed_items() -> None:
    service = MagicMock(spec=ImportService)
    service.retry_failed_task = AsyncMock(
        side_effect=ImportTaskNotRerunnableError("导入任务没有可重试的失败岗位数据")
    )

    result = asyncio.run(retry_failed_import_task("task_import_old", service))

    assert isinstance(result, JSONResponse)
    assert result.status_code == 409
    assert json.loads(result.body)["error"] == {
        "code": "IMPORT_TASK_NOT_RERUNNABLE",
        "message": "导入任务没有可重试的失败岗位数据",
    }


def test_rerun_import_endpoint_returns_404_when_task_is_missing() -> None:
    service = MagicMock(spec=ImportService)
    service.rerun_task = AsyncMock(side_effect=ImportTaskNotFoundError("task_missing"))

    result = asyncio.run(rerun_import_task("task_missing", service))

    assert isinstance(result, JSONResponse)
    assert result.status_code == 404
    assert json.loads(result.body)["error"]["code"] == "IMPORT_TASK_NOT_FOUND"


def test_rerun_import_endpoint_returns_409_when_task_is_not_rerunnable() -> None:
    service = MagicMock(spec=ImportService)
    service.rerun_task = AsyncMock(
        side_effect=ImportTaskNotRerunnableError("导入任务尚未结束，不能重新运行")
    )

    result = asyncio.run(rerun_import_task("task_import_running", service))

    assert isinstance(result, JSONResponse)
    assert result.status_code == 409
    body = json.loads(result.body)
    assert body["error"] == {
        "code": "IMPORT_TASK_NOT_RERUNNABLE",
        "message": "导入任务尚未结束，不能重新运行",
    }


def test_get_import_task_returns_contract_task() -> None:
    task = make_import_task()
    service = MagicMock(spec=ImportService)
    service.get_task = AsyncMock(
        return_value=ImportTaskResult(
            task_id=task.task_id,
            task_type="import_job_postings",
            status=task.status,
            progress=float(task.progress),
            message=task.message,
            result={
                "accepted_count": 1,
                "rejected_count": 2,
                "processed_count": 0,
                "failed_count": 0,
            },
            created_at=task.created_at,
            updated_at=task.updated_at,
        )
    )

    result = asyncio.run(get_import_task("task_import_001", service))

    assert result["success"] is True
    assert result["data"]["task_id"] == "task_import_001"
    assert result["data"]["task_type"] == "import_job_postings"
    assert result["data"]["progress"] == 0.0
    assert result["data"]["discovery_run_count"] == 0
    assert result["data"]["result"] == {
        "accepted_count": 1,
        "rejected_count": 2,
        "processed_count": 0,
        "failed_count": 0,
    }


def test_get_import_task_returns_404_when_missing() -> None:
    service = MagicMock(spec=ImportService)
    service.get_task = AsyncMock(return_value=None)

    result = asyncio.run(get_import_task("task_missing", service))

    assert isinstance(result, JSONResponse)
    assert result.status_code == 404
    assert json.loads(result.body)["error"]["code"] == "IMPORT_TASK_NOT_FOUND"


def test_unauthenticated_import_is_rejected_before_validation() -> None:
    client = TestClient(create_app())

    response = client.post(
        "/api/v1/imports/job-postings",
        json={"source_id": "src_test_001", "items": []},
    )

    assert response.status_code == 401
    assert response.json()["error"]["code"] == "HTTP_401"


def test_unauthenticated_import_list_is_rejected_before_validation() -> None:
    client = TestClient(create_app())

    response = client.get("/api/v1/imports?page=0&page_size=101")

    assert response.status_code == 401
    assert response.json()["error"]["code"] == "HTTP_401"


def test_unauthenticated_import_items_are_rejected_before_validation() -> None:
    client = TestClient(create_app())

    response = client.get("/api/v1/imports/task_import_001/items?page=0&status=unknown")

    assert response.status_code == 401
    assert response.json()["error"]["code"] == "HTTP_401"


def test_import_openapi_matches_contract_response_models() -> None:
    schema = create_app().openapi()
    list_operation = schema["paths"]["/api/v1/imports"]["get"]
    clear_operation = schema["paths"]["/api/v1/imports"]["delete"]
    batch_cancel_operation = schema["paths"]["/api/v1/imports/cancel"]["post"]
    create_operation = schema["paths"]["/api/v1/imports/job-postings"]["post"]
    get_operation = schema["paths"]["/api/v1/imports/{task_id}"]["get"]
    cancel_operation = schema["paths"]["/api/v1/imports/{task_id}/cancel"]["post"]
    items_operation = schema["paths"]["/api/v1/imports/{task_id}/items"]["get"]
    rerun_operation = schema["paths"]["/api/v1/imports/{task_id}/rerun"]["post"]
    retry_failed_operation = schema["paths"]["/api/v1/imports/{task_id}/retry-failed"][
        "post"
    ]

    assert create_operation["responses"]["202"]["content"]["application/json"][
        "schema"
    ] == {"$ref": "#/components/schemas/ImportTaskAcceptedResponse"}
    assert get_operation["responses"]["200"]["content"]["application/json"][
        "schema"
    ] == {"$ref": "#/components/schemas/TaskResponse"}
    assert list_operation["responses"]["200"]["content"]["application/json"][
        "schema"
    ] == {"$ref": "#/components/schemas/ImportTaskListResponse"}
    assert clear_operation["responses"]["200"]["content"]["application/json"][
        "schema"
    ] == {"$ref": "#/components/schemas/ImportTaskClearResponse"}
    assert batch_cancel_operation["responses"]["200"]["content"][
        "application/json"
    ]["schema"] == {"$ref": "#/components/schemas/ImportTaskBatchCancelResponse"}
    assert cancel_operation["responses"]["200"]["content"]["application/json"][
        "schema"
    ] == {"$ref": "#/components/schemas/ImportTaskCancelResponse"}
    assert rerun_operation["responses"]["202"]["content"]["application/json"][
        "schema"
    ] == {"$ref": "#/components/schemas/ImportTaskAcceptedResponse"}
    assert items_operation["responses"]["200"]["content"]["application/json"][
        "schema"
    ] == {"$ref": "#/components/schemas/ImportTaskItemListResponse"}
    assert retry_failed_operation["responses"]["202"]["content"]["application/json"][
        "schema"
    ] == {"$ref": "#/components/schemas/ImportTaskAcceptedResponse"}
    assert "422" not in list_operation["responses"]
    assert "422" not in clear_operation["responses"]
    assert "422" not in batch_cancel_operation["responses"]
    assert "422" not in create_operation["responses"]
    assert "422" not in get_operation["responses"]
    assert "422" not in cancel_operation["responses"]
    assert "422" not in rerun_operation["responses"]
    assert "422" not in items_operation["responses"]
    assert "422" not in retry_failed_operation["responses"]
    expected_item_statuses = [item_status.value for item_status in ImportItemStatus]
    assert schema["components"]["schemas"]["ImportItemStatus"]["enum"] == (
        expected_item_statuses
    )
    runtime_schemas = schema["components"]["schemas"]
    runtime_summary = runtime_schemas["ImportTaskSummary"]
    runtime_task = runtime_schemas["Task"]
    runtime_review_request = runtime_schemas["ReviewDiscoveryImportTaskRequest"]
    runtime_review_result = runtime_schemas["ImportTaskReviewResult"]
    runtime_cancel_request = runtime_schemas["CancelImportTasksRequest"]
    assert "pending_count" in runtime_summary["required"]
    assert runtime_cancel_request["properties"]["task_ids"]["maxItems"] == 100
    assert "pending_count" in runtime_summary["properties"]
    assert "discovery_run_count" in runtime_summary["required"]
    assert "discovery_run_count" in runtime_task["required"]
    assert runtime_review_request["properties"]["selection_mode"]["enum"] == [
        "selected",
        "all",
    ]
    assert "maxItems" not in runtime_review_request["properties"]["selected_item_ids"]
    assert {"import_task_id", "pending_count"}.issubset(
        runtime_review_result["required"]
    )
    assert "maximum" not in runtime_review_result["properties"]["selected_count"]
    assert "maximum" not in runtime_review_result["properties"]["rejected_count"]

    static_schema = yaml.safe_load(
        (ROOT / "contracts/api/openapi.yaml").read_text(encoding="utf-8")
    )
    static_schemas = static_schema["components"]["schemas"]
    static_summary = static_schemas["ImportTaskSummary"]
    static_task = static_schemas["Task"]
    static_review_request = static_schemas["ReviewDiscoveryImportTaskRequest"]
    static_review_result = static_schemas["ImportTaskReviewResult"]
    static_cancel_request = static_schemas["CancelImportTasksRequest"]
    assert "pending_count" in static_summary["required"]
    assert static_cancel_request["properties"]["task_ids"]["maxItems"] == 100
    assert "pending_count" in static_summary["properties"]
    assert "discovery_run_count" in static_summary["required"]
    assert "discovery_run_count" in static_task["required"]
    assert static_review_request["properties"]["selection_mode"]["enum"] == [
        "selected",
        "all",
    ]
    review_validator = Draft202012Validator(static_review_request)
    assert not list(
        review_validator.iter_errors(
            {"decision": "approve", "selection_mode": "all"}
        )
    )
    assert list(
        review_validator.iter_errors(
            {
                "decision": "approve",
                "selection_mode": "all",
                "selected_item_ids": [1],
            }
        )
    )
    assert "maxItems" not in static_review_request["properties"]["selected_item_ids"]
    assert {"import_task_id", "pending_count"}.issubset(
        static_review_result["required"]
    )
    assert "maximum" not in static_review_result["properties"]["selected_count"]
    assert "maximum" not in static_review_result["properties"]["rejected_count"]
    static_clear = static_schema["paths"]["/imports"]["delete"]
    static_batch_cancel = static_schema["paths"]["/imports/cancel"]["post"]
    static_cancel = static_schema["paths"]["/imports/{task_id}/cancel"]["post"]
    assert static_clear["operationId"] == "clearImportTasks"
    assert set(static_clear["responses"]) == {"200"}
    assert static_batch_cancel["operationId"] == "cancelImportTasks"
    assert static_batch_cancel["responses"]["200"]["content"]["application/json"][
        "schema"
    ] == {"$ref": "#/components/schemas/ImportTaskBatchCancelResponse"}
    assert static_cancel["operationId"] == "cancelImportTask"
    assert set(static_cancel["responses"]) == {"200", "404", "409"}
    assert static_cancel["responses"]["200"]["content"]["application/json"][
        "schema"
    ] == {"$ref": "#/components/schemas/ImportTaskCancelResponse"}
    assert static_clear["responses"]["200"]["content"]["application/json"][
        "schema"
    ] == {"$ref": "#/components/schemas/ImportTaskClearResponse"}
    static_rerun = static_schema["paths"]["/imports/{task_id}/rerun"]["post"]
    assert static_rerun["operationId"] == "rerunImportTask"
    assert set(static_rerun["responses"]) == {"202", "404", "409"}
    assert static_rerun["responses"]["202"]["content"]["application/json"][
        "schema"
    ] == {"$ref": "#/components/schemas/ImportTaskAcceptedResponse"}
    static_items = static_schema["paths"]["/imports/{task_id}/items"]["get"]
    assert static_items["operationId"] == "listImportTaskItems"
    assert set(static_items["responses"]) == {"200", "400", "404"}
    static_retry_failed = static_schema["paths"]["/imports/{task_id}/retry-failed"][
        "post"
    ]
    assert static_retry_failed["operationId"] == "retryFailedImportTask"
    assert set(static_retry_failed["responses"]) == {"202", "404", "409"}
    assert (
        static_schema["components"]["schemas"]["ImportItemStatus"]["enum"]
        == expected_item_statuses
    )
