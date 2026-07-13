from typing import Any

from dishka.integrations.fastapi import DishkaRoute, FromDishka
from fastapi import APIRouter, status
from fastapi.responses import JSONResponse

from artifex.api.responses import api_error, api_success
from artifex.api.schemas.data_source import (
    ErrorResponse,
    ImportJobPostingsRequest,
    ImportTaskAccepted,
    ImportTaskAcceptedResponse,
    Task,
    TaskResponse,
)
from artifex.ingestion.import_service import (
    ImportConflictError,
    ImportJobPostingsCommand,
    ImportService,
    RawJobPostingCommand,
    SourceNotFoundError,
)


router = APIRouter(
    prefix="/imports",
    tags=["data-sources"],
    route_class=DishkaRoute,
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


@router.post(
    "/job-postings",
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
                        title=item.title,
                        company=item.company,
                        location=item.location,
                        raw_text=item.raw_text,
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


@router.get(
    "/{task_id}",
    response_model=TaskResponse,
    responses={
        status.HTTP_404_NOT_FOUND: {
            "model": ErrorResponse,
            "description": "导入任务不存在",
        }
    },
)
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
    )
    return api_success(data.model_dump(mode="json", exclude_none=True))
