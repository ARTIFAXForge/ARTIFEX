from typing import Any

from dishka.integrations.fastapi import FromDishka
from fastapi import APIRouter, Query, Request, status
from fastapi.responses import JSONResponse

from artifex.api.access import AccessControlledRoute, require_workspace
from artifex.api.responses import api_error, api_success
from artifex.api.schemas.data_source import (
    CancelImportTasksRequest,
    ErrorResponse,
    ImportJobPostingsRequest,
    ImportTaskAccepted,
    ImportTaskAcceptedResponse,
    ImportTaskBatchCancelResponse,
    ImportTaskBatchCancelResult,
    ImportTaskCancelResponse,
    ImportTaskCancelResult,
    ImportTaskClearResponse,
    ImportTaskClearResult,
    ImportTaskItemDetail,
    ImportTaskItemListResponse,
    ImportTaskItemPage,
    ImportTaskListResponse,
    ImportTaskPage,
    ImportTaskReviewResponse,
    ImportTaskReviewResult,
    ImportTaskSummary,
    ReviewDiscoveryImportTaskRequest,
    Task,
    TaskResponse,
)
from artifex.ingestion.import_service import (
    ImportConflictError,
    ImportJobPostingsCommand,
    ImportService,
    ImportTaskNotFoundError,
    ImportTaskNotCancellableError,
    ImportTaskNotRerunnableError,
    RawJobPostingCommand,
    SourceNotFoundError,
)
from artifex.models.import_task import ImportItemStatus, TaskStatus
from artifex.identity.permissions import Permission
from artifex.ingestion.source_discovery.service import (
    DiscoveryImportSelectionInvalidError,
    DiscoveryImportTaskNotFoundError,
    DiscoveryImportTaskNotReviewableError,
    ReviewDiscoveryImportCommand,
    SourceDiscoveryService,
)


router = APIRouter(
    prefix="/imports",
    tags=["data-sources"],
    route_class=AccessControlledRoute,
)

error_responses = {
    status.HTTP_400_BAD_REQUEST: {
        "model": ErrorResponse,
        "description": "请求参数不合法",
    },
    status.HTTP_404_NOT_FOUND: {
        "model": ErrorResponse,
        "description": "资源不存在",
    },
}


@router.get(
    "",
    operation_id="listImportTasks",
    response_model=ImportTaskListResponse,
    responses={status.HTTP_400_BAD_REQUEST: error_responses[status.HTTP_400_BAD_REQUEST]},
)
@require_workspace(Permission.DATA_READ)
async def list_import_tasks(
    service: FromDishka[ImportService],
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=20, ge=1, le=100),
    task_status: TaskStatus | None = Query(default=None, alias="status"),
    source_id: str | None = Query(default=None, min_length=1),
) -> dict[str, object]:
    """Return import task history with optional status and source filters."""
    result = await service.list_tasks(
        page=page,
        page_size=page_size,
        status=task_status,
        source_id=source_id,
    )
    data = ImportTaskPage(
        items=[
            ImportTaskSummary.model_validate(item, from_attributes=True)
            for item in result.items
        ],
        page=result.page,
        page_size=result.page_size,
        total=result.total,
        has_next=result.has_next,
    )
    return api_success(data.model_dump(mode="json"))


@router.delete(
    "",
    operation_id="clearImportTasks",
    response_model=ImportTaskClearResponse,
)
@require_workspace(Permission.DATA_MANAGE)
async def clear_import_tasks(
    service: FromDishka[ImportService],
) -> dict[str, object]:
    """Soft-delete visible import history without cancelling active work."""
    result = await service.clear_task_history()
    data = ImportTaskClearResult.model_validate(result, from_attributes=True)
    return api_success(data.model_dump(mode="json"))


@router.post(
    "/cancel",
    operation_id="cancelImportTasks",
    response_model=ImportTaskBatchCancelResponse,
    responses={
        status.HTTP_400_BAD_REQUEST: {
            "model": ErrorResponse,
            "description": "请求参数不合法",
        },
    },
)
@require_workspace(Permission.DATA_MANAGE)
async def cancel_import_tasks(
    payload: CancelImportTasksRequest,
    service: FromDishka[ImportService],
) -> dict[str, object]:
    """Cancel all cancellable tasks in one workspace-scoped operation."""
    result = await service.cancel_tasks(payload.task_ids)
    data = ImportTaskBatchCancelResult.model_validate(result, from_attributes=True)
    return api_success(data.model_dump(mode="json"))


@router.post(
    "/job-postings",
    operation_id="importJobPostings",
    status_code=status.HTTP_202_ACCEPTED,
    response_model=ImportTaskAcceptedResponse,
    responses={
        **error_responses,
        status.HTTP_409_CONFLICT: {
            "model": ErrorResponse,
            "description": "导入数据发生唯一性冲突",
        },
    },
)
@require_workspace(Permission.DATA_MANAGE)
async def import_job_postings(
    payload: ImportJobPostingsRequest,
    service: FromDishka[ImportService],
) -> Any:
    """Accept raw job postings and create an import task."""
    try:
        task = await service.create_job_postings_import(
            ImportJobPostingsCommand(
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
        )
    except SourceNotFoundError:
        return JSONResponse(
            status_code=status.HTTP_404_NOT_FOUND,
            content=api_error("DATA_SOURCE_NOT_FOUND", "指定的数据源不存在"),
        )
    except ImportConflictError:
        return JSONResponse(
            status_code=status.HTTP_409_CONFLICT,
            content=api_error("IMPORT_CONFLICT", "导入数据发生唯一性冲突，请重试"),
        )

    data = ImportTaskAccepted(
        task_id=task.task_id,
        status=task.status,
        accepted_count=task.accepted_count,
        rejected_count=task.rejected_count,
    )
    return api_success(data.model_dump(mode="json"))


@router.post(
    "/{task_id}/cancel",
    operation_id="cancelImportTask",
    response_model=ImportTaskCancelResponse,
    responses={
        status.HTTP_404_NOT_FOUND: {
            "model": ErrorResponse,
            "description": "导入任务不存在",
        },
        status.HTTP_409_CONFLICT: {
            "model": ErrorResponse,
            "description": "导入任务当前不能取消",
        },
    },
)
@require_workspace(Permission.DATA_MANAGE)
async def cancel_import_task(
    task_id: str,
    service: FromDishka[ImportService],
) -> Any:
    """Cancel one queued or active import task."""
    try:
        result = await service.cancel_task(task_id)
    except ImportTaskNotFoundError:
        return JSONResponse(
            status_code=status.HTTP_404_NOT_FOUND,
            content=api_error("IMPORT_TASK_NOT_FOUND", "导入任务不存在"),
        )
    except ImportTaskNotCancellableError as error:
        return JSONResponse(
            status_code=status.HTTP_409_CONFLICT,
            content=api_error("IMPORT_TASK_NOT_CANCELLABLE", str(error)),
        )

    data = ImportTaskCancelResult.model_validate(result, from_attributes=True)
    return api_success(data.model_dump(mode="json"))


@router.get(
    "/{task_id}/items",
    operation_id="listImportTaskItems",
    response_model=ImportTaskItemListResponse,
    responses={
        status.HTTP_400_BAD_REQUEST: error_responses[status.HTTP_400_BAD_REQUEST],
        status.HTTP_404_NOT_FOUND: {
            "model": ErrorResponse,
            "description": "导入任务不存在",
        },
    },
)
@require_workspace(Permission.DATA_READ)
async def list_import_task_items(
    task_id: str,
    service: FromDishka[ImportService],
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=20, ge=1, le=100),
    item_status: ImportItemStatus | None = Query(default=None, alias="status"),
) -> Any:
    """Return paginated import item outcomes, including failure details."""
    try:
        result = await service.list_task_items(
            task_id,
            page=page,
            page_size=page_size,
            status=item_status,
        )
    except ImportTaskNotFoundError:
        return JSONResponse(
            status_code=status.HTTP_404_NOT_FOUND,
            content=api_error("IMPORT_TASK_NOT_FOUND", "导入任务不存在"),
        )

    data = ImportTaskItemPage(
        items=[
            ImportTaskItemDetail.model_validate(item, from_attributes=True)
            for item in result.items
        ],
        page=result.page,
        page_size=result.page_size,
        total=result.total,
        has_next=result.has_next,
    )
    return api_success(data.model_dump(mode="json"))


@router.post(
    "/{task_id}/review",
    operation_id="reviewDiscoveryImportTask",
    response_model=ImportTaskReviewResponse,
    responses={
        status.HTTP_400_BAD_REQUEST: {
            "model": ErrorResponse,
            "description": "选择中包含无效条目",
        },
        status.HTTP_404_NOT_FOUND: {
            "model": ErrorResponse,
            "description": "导入任务不存在",
        },
        status.HTTP_409_CONFLICT: {
            "model": ErrorResponse,
            "description": "任务已不在等待人工确认状态",
        },
    },
)
@require_workspace(Permission.DATA_MANAGE)
async def review_discovery_import_task(
    task_id: str,
    payload: ReviewDiscoveryImportTaskRequest,
    request: Request,
    service: FromDishka[SourceDiscoveryService],
) -> Any:
    """Import selected/all discoveries or reject all remaining candidates."""

    try:
        result = await service.review_import_task(
            ReviewDiscoveryImportCommand(
                task_id=task_id,
                decision=payload.decision,
                selection_mode=payload.selection_mode,
                selected_item_ids=tuple(payload.selected_item_ids),
                actor_id=request.state.principal.actor_id,
            )
        )
    except DiscoveryImportTaskNotFoundError:
        return JSONResponse(
            status_code=status.HTTP_404_NOT_FOUND,
            content=api_error("IMPORT_TASK_NOT_FOUND", "导入任务不存在"),
        )
    except DiscoveryImportSelectionInvalidError as error:
        return JSONResponse(
            status_code=status.HTTP_400_BAD_REQUEST,
            content=api_error("IMPORT_REVIEW_SELECTION_INVALID", str(error)),
        )
    except DiscoveryImportTaskNotReviewableError as error:
        return JSONResponse(
            status_code=status.HTTP_409_CONFLICT,
            content=api_error("IMPORT_TASK_NOT_REVIEWABLE", str(error)),
        )

    data = ImportTaskReviewResult.model_validate(result, from_attributes=True)
    return api_success(data.model_dump(mode="json"))


@router.post(
    "/{task_id}/rerun",
    operation_id="rerunImportTask",
    status_code=status.HTTP_202_ACCEPTED,
    response_model=ImportTaskAcceptedResponse,
    responses={
        status.HTTP_404_NOT_FOUND: {
            "model": ErrorResponse,
            "description": "导入任务不存在",
        },
        status.HTTP_409_CONFLICT: {
            "model": ErrorResponse,
            "description": "导入任务当前不能重新运行",
        },
    },
)
@require_workspace(Permission.DATA_MANAGE)
async def rerun_import_task(
    task_id: str,
    service: FromDishka[ImportService],
) -> Any:
    """Clone a completed import task into a new pending task."""
    try:
        task = await service.rerun_task(task_id)
    except ImportTaskNotFoundError:
        return JSONResponse(
            status_code=status.HTTP_404_NOT_FOUND,
            content=api_error("IMPORT_TASK_NOT_FOUND", "导入任务不存在"),
        )
    except ImportTaskNotRerunnableError as error:
        return JSONResponse(
            status_code=status.HTTP_409_CONFLICT,
            content=api_error("IMPORT_TASK_NOT_RERUNNABLE", str(error)),
        )
    except ImportConflictError:
        return JSONResponse(
            status_code=status.HTTP_409_CONFLICT,
            content=api_error("IMPORT_CONFLICT", "重新运行任务创建失败，请重试"),
        )

    data = ImportTaskAccepted(
        task_id=task.task_id,
        status=task.status,
        accepted_count=task.accepted_count,
        rejected_count=task.rejected_count,
    )
    return api_success(data.model_dump(mode="json"))


@router.post(
    "/{task_id}/retry-failed",
    operation_id="retryFailedImportTask",
    status_code=status.HTTP_202_ACCEPTED,
    response_model=ImportTaskAcceptedResponse,
    responses={
        status.HTTP_404_NOT_FOUND: {
            "model": ErrorResponse,
            "description": "导入任务不存在",
        },
        status.HTTP_409_CONFLICT: {
            "model": ErrorResponse,
            "description": "导入任务当前没有可重试的失败条目",
        },
    },
)
@require_workspace(Permission.DATA_MANAGE)
async def retry_failed_import_task(
    task_id: str,
    service: FromDishka[ImportService],
) -> Any:
    """Create a pending task containing only retryable failed items."""
    try:
        task = await service.retry_failed_task(task_id)
    except ImportTaskNotFoundError:
        return JSONResponse(
            status_code=status.HTTP_404_NOT_FOUND,
            content=api_error("IMPORT_TASK_NOT_FOUND", "导入任务不存在"),
        )
    except ImportTaskNotRerunnableError as error:
        return JSONResponse(
            status_code=status.HTTP_409_CONFLICT,
            content=api_error("IMPORT_TASK_NOT_RERUNNABLE", str(error)),
        )
    except ImportConflictError:
        return JSONResponse(
            status_code=status.HTTP_409_CONFLICT,
            content=api_error("IMPORT_CONFLICT", "失败条目重试任务创建失败，请重试"),
        )

    data = ImportTaskAccepted(
        task_id=task.task_id,
        status=task.status,
        accepted_count=task.accepted_count,
        rejected_count=task.rejected_count,
    )
    return api_success(data.model_dump(mode="json"))


@router.get(
    "/{task_id}",
    operation_id="getImportTask",
    response_model=TaskResponse,
    responses={
        status.HTTP_404_NOT_FOUND: {
            "model": ErrorResponse,
            "description": "导入任务不存在",
        }
    },
)
@require_workspace(Permission.DATA_READ)
async def get_import_task(
    task_id: str,
    service: FromDishka[ImportService],
) -> Any:
    """Return the current state of an import task."""
    task = await service.get_task(task_id)
    if task is None:
        return JSONResponse(
            status_code=status.HTTP_404_NOT_FOUND,
            content=api_error("IMPORT_TASK_NOT_FOUND", "导入任务不存在"),
        )

    data = Task(
        task_id=task.task_id,
        task_type="import_job_postings",
        status=task.status,
        progress=task.progress,
        message=task.message,
        result=task.result,
        created_at=task.created_at,
        updated_at=task.updated_at,
        origin=task.origin,
        review_status=task.review_status,
        discovery_run_id=task.discovery_run_id,
        discovery_run_count=task.discovery_run_count,
        reviewed_by_actor_id=task.reviewed_by_actor_id,
        reviewed_at=task.reviewed_at,
    )
    return api_success(data.model_dump(mode="json", exclude_none=True))
