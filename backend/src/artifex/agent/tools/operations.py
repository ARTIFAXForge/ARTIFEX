"""Bounded Agent visibility into import, discovery, and evaluation runs."""

from __future__ import annotations

from datetime import datetime
import math

from pydantic import Field
from sqlalchemy.ext.asyncio import AsyncSession

from artifex.agent.contracts import StrictContract
from artifex.agent.tools.read_support import (
    BoundedIdentifier,
    WorkspaceReadHandler,
    bind_read_tool,
    build_read_tool,
)
from artifex.agent.tools.spec import RegisteredTool
from artifex.cleaning import JobPostingCleaner
from artifex.identity.permissions import Permission
from artifex.ingestion.import_service import ImportService
from artifex.ingestion.source_discovery.service import (
    DiscoveryRunNotFoundError,
    SourceDiscoveryService,
)
from artifex.models.import_task import TaskStatus
from artifex.models.source_discovery import CrawlRunStatus, CrawlRunType
from artifex.storage.postgres import AsyncSessionFactory
from artifex.storage.postgres.evaluation import EvaluationRepository
from artifex.storage.postgres.import_tasks import ImportTaskRepository
from artifex.storage.postgres.source_discovery import SourceDiscoveryRepository


class ImportStatusToolInput(StrictContract):
    task_id: BoundedIdentifier | None = Field(
        default=None,
        description="已有岗位导入任务 ID；用户询问某个任务时使用，不得猜测。",
    )
    source_id: BoundedIdentifier | None = Field(
        default=None,
        description="由用户提供或 data_sources.search 返回的数据源 ID。",
    )
    status: TaskStatus | None = Field(
        default=None,
        description="可选任务状态：pending、running、succeeded、failed、cancelled。",
    )
    limit: int = Field(default=10, ge=1, le=20, description="最多返回 20 个导入任务。")


class ImportStatusItem(StrictContract):
    task_id: BoundedIdentifier
    source_id: BoundedIdentifier
    status: TaskStatus
    progress: float = Field(ge=0, le=1)
    accepted_count: int = Field(ge=0)
    pending_count: int = Field(ge=0)
    rejected_count: int = Field(ge=0)
    processed_count: int = Field(ge=0)
    failed_count: int = Field(ge=0)
    updated_at: datetime


class ImportStatusToolOutput(StrictContract):
    items: tuple[ImportStatusItem, ...] = Field(max_length=20)
    total: int = Field(ge=0)
    has_more: bool


class ImportStatusHandler(
    WorkspaceReadHandler[ImportStatusToolInput, ImportStatusToolOutput]
):
    async def read(
        self,
        value: ImportStatusToolInput,
        *,
        session: AsyncSession,
        workspace_id: str,
    ) -> ImportStatusToolOutput:
        repository = ImportTaskRepository(session)
        service = ImportService(repository, session, JobPostingCleaner())
        if value.task_id is not None:
            task = await repository.get(value.task_id)
            matches = task is not None and task.workspace_id == workspace_id
            if matches and value.source_id is not None:
                matches = task.source_id == value.source_id
            if matches and value.status is not None:
                matches = task.status == value.status.value
            if matches:
                pending_counts = await repository.pending_item_counts([task.task_id])
                records = (
                    ImportStatusItem(
                        task_id=task.task_id,
                        source_id=task.source_id,
                        status=task.status,
                        progress=float(task.progress),
                        accepted_count=task.accepted_count,
                        pending_count=pending_counts.get(task.task_id, 0),
                        rejected_count=task.rejected_count,
                        processed_count=task.processed_count,
                        failed_count=task.failed_count,
                        updated_at=task.updated_at,
                    ),
                )
            else:
                records = ()
            return ImportStatusToolOutput(
                items=records,
                total=len(records),
                has_more=False,
            )

        page = await service.list_tasks(
            page=1,
            page_size=value.limit,
            status=value.status,
            source_id=value.source_id,
        )
        return ImportStatusToolOutput(
            items=tuple(
                ImportStatusItem(
                    task_id=item.task_id,
                    source_id=item.source_id,
                    status=item.status,
                    progress=item.progress,
                    accepted_count=item.accepted_count,
                    pending_count=item.pending_count,
                    rejected_count=item.rejected_count,
                    processed_count=item.processed_count,
                    failed_count=item.failed_count,
                    updated_at=item.updated_at,
                )
                for item in page.items
            ),
            total=page.total,
            has_more=page.has_next,
        )


class SourceDiscoveryRunsToolInput(StrictContract):
    run_id: BoundedIdentifier | None = Field(
        default=None,
        description="已有数据源探测或岗位发现任务 ID；不知道时省略。",
    )
    source_id: BoundedIdentifier | None = Field(
        default=None,
        description="用户提供或 data_sources.search 返回的数据源 ID。",
    )
    status: CrawlRunStatus | None = Field(
        default=None,
        description="用户明确指定的发现任务状态；未指定时省略。",
    )
    run_type: CrawlRunType | None = Field(
        default=None,
        description="用户明确指定的探测或发现类型；未知时省略。",
    )
    limit: int = Field(default=10, ge=1, le=20, description="最多返回 20 个任务。")


class SourceDiscoveryRunItem(StrictContract):
    run_id: BoundedIdentifier
    source_id: BoundedIdentifier
    run_type: CrawlRunType
    status: CrawlRunStatus
    pages_fetched: int = Field(ge=0)
    items_discovered: int = Field(ge=0)
    new_candidates: int = Field(ge=0)
    new_jobs_created: int = Field(ge=0)
    failed_items: int = Field(ge=0)
    candidate_processing_complete: bool
    updated_at: datetime


class SourceDiscoveryRunsToolOutput(StrictContract):
    items: tuple[SourceDiscoveryRunItem, ...] = Field(max_length=20)
    total: int = Field(ge=0)
    has_more: bool


class SourceDiscoveryRunsHandler(
    WorkspaceReadHandler[SourceDiscoveryRunsToolInput, SourceDiscoveryRunsToolOutput]
):
    async def read(
        self,
        value: SourceDiscoveryRunsToolInput,
        *,
        session: AsyncSession,
        workspace_id: str,
    ) -> SourceDiscoveryRunsToolOutput:
        del workspace_id
        service = SourceDiscoveryService(SourceDiscoveryRepository(session))
        if value.run_id is not None:
            try:
                record = await service.get_run(value.run_id)
            except DiscoveryRunNotFoundError:
                rows = ()
            else:
                matches = value.source_id is None or record.source_id == value.source_id
                if matches and value.status is not None:
                    matches = record.status == value.status.value
                if matches and value.run_type is not None:
                    matches = record.run_type == value.run_type.value
                rows = (record,) if matches else ()
            total = len(rows)
            has_more = False
        else:
            page = await service.list_runs(
                page=1,
                page_size=value.limit,
                source_id=value.source_id,
                status=value.status,
                run_type=value.run_type,
                trigger_type=None,
                created_from=None,
                created_to=None,
            )
            rows = page.items
            total = page.total
            has_more = page.has_next
        return SourceDiscoveryRunsToolOutput(
            items=tuple(
                SourceDiscoveryRunItem(
                    run_id=item.run_id,
                    source_id=item.source_id,
                    run_type=item.run_type,
                    status=item.status,
                    pages_fetched=item.pages_fetched,
                    items_discovered=item.items_discovered,
                    new_candidates=item.new_candidates,
                    new_jobs_created=item.new_jobs_created,
                    failed_items=item.failed_items,
                    candidate_processing_complete=item.candidate_processing_complete,
                    updated_at=item.updated_at,
                )
                for item in rows
            ),
            total=total,
            has_more=has_more,
        )


class GetEvaluationToolInput(StrictContract):
    run_id: BoundedIdentifier = Field(
        description="用户提供或先前业务结果返回的真实评测运行 ID，不得编造。"
    )


class GetEvaluationToolOutput(StrictContract):
    found: bool
    run_id: BoundedIdentifier | None = None
    dataset_id: BoundedIdentifier | None = None
    evaluation_type: str | None = Field(default=None, max_length=40)
    status: str | None = Field(default=None, max_length=20)
    primary_metric: str | None = Field(default=None, max_length=100)
    metrics: dict[str, float] = Field(default_factory=dict, max_length=20)
    sample_count: int = Field(default=0, ge=0)
    passed: bool | None = None
    finished_at: datetime | None = None


class EvaluationGetHandler(
    WorkspaceReadHandler[GetEvaluationToolInput, GetEvaluationToolOutput]
):
    async def read(
        self,
        value: GetEvaluationToolInput,
        *,
        session: AsyncSession,
        workspace_id: str,
    ) -> GetEvaluationToolOutput:
        run = await EvaluationRepository(session).get_run(
            workspace_id=workspace_id,
            run_id=value.run_id,
        )
        if run is None:
            return GetEvaluationToolOutput(found=False)
        metrics = {
            str(key)[:100]: float(item)
            for key, item in list((run.metrics or {}).items())[:20]
            if isinstance(item, (int, float))
            and not isinstance(item, bool)
            and math.isfinite(float(item))
        }
        return GetEvaluationToolOutput(
            found=True,
            run_id=run.run_id,
            dataset_id=run.dataset_id,
            evaluation_type=run.evaluation_type,
            status=run.status,
            primary_metric=run.primary_metric,
            metrics=metrics,
            sample_count=run.sample_count,
            passed=run.passed,
            finished_at=run.finished_at,
        )


IMPORT_STATUS_TOOL = build_read_tool(
    name="imports.status",
    description=(
        "只读查看当前 Workspace 的岗位导入任务、真实执行进度、成功及失败数量。"
        "用户询问刚才的导入有没有完成、失败了多少、某个数据源有哪些任务时使用。"
        "queued/pending/running 都不代表导入已完成；不返回原始 JD、内部异常或联系方式。"
    ),
    input_model=ImportStatusToolInput,
    output_model=ImportStatusToolOutput,
    permission=Permission.DATA_READ,
    impact_class="job_import_task_read",
)

SOURCE_DISCOVERY_RUNS_TOOL = build_read_tool(
    name="source_discovery.runs",
    description=(
        "只读查看当前 Workspace 已有的数据源探测和岗位发现任务、采集数量与失败数量。"
        "用于解释数据源当前运行状态；不会启动采集、访问外网或返回原始网页内容。"
    ),
    input_model=SourceDiscoveryRunsToolInput,
    output_model=SourceDiscoveryRunsToolOutput,
    permission=Permission.DATA_READ,
    impact_class="source_discovery_run_read",
)

EVALUATION_GET_TOOL = build_read_tool(
    name="evaluations.get",
    description=(
        "只读查看当前 Workspace 中指定评测任务的真实状态、样本量、指标和通过结果。"
        "不运行新评测，不返回评测样本原文、内部备注或候选人隐私。"
    ),
    input_model=GetEvaluationToolInput,
    output_model=GetEvaluationToolOutput,
    permission=Permission.CATALOG_READ,
    impact_class="evaluation_run_read",
)


def bind_import_status_tool(
    session_factory: AsyncSessionFactory,
) -> RegisteredTool[ImportStatusToolInput, ImportStatusToolOutput]:
    return bind_read_tool(IMPORT_STATUS_TOOL, ImportStatusHandler(session_factory))


def bind_source_discovery_runs_tool(
    session_factory: AsyncSessionFactory,
) -> RegisteredTool[SourceDiscoveryRunsToolInput, SourceDiscoveryRunsToolOutput]:
    return bind_read_tool(
        SOURCE_DISCOVERY_RUNS_TOOL,
        SourceDiscoveryRunsHandler(session_factory),
    )


def bind_evaluation_get_tool(
    session_factory: AsyncSessionFactory,
) -> RegisteredTool[GetEvaluationToolInput, GetEvaluationToolOutput]:
    return bind_read_tool(EVALUATION_GET_TOOL, EvaluationGetHandler(session_factory))


__all__ = [
    "EVALUATION_GET_TOOL",
    "IMPORT_STATUS_TOOL",
    "SOURCE_DISCOVERY_RUNS_TOOL",
    "EvaluationGetHandler",
    "GetEvaluationToolInput",
    "GetEvaluationToolOutput",
    "ImportStatusHandler",
    "ImportStatusItem",
    "ImportStatusToolInput",
    "ImportStatusToolOutput",
    "SourceDiscoveryRunItem",
    "SourceDiscoveryRunsHandler",
    "SourceDiscoveryRunsToolInput",
    "SourceDiscoveryRunsToolOutput",
    "bind_evaluation_get_tool",
    "bind_import_status_tool",
    "bind_source_discovery_runs_tool",
]
