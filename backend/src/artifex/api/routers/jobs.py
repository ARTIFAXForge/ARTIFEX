from typing import Any

from dishka.integrations.fastapi import DishkaRoute, FromDishka
from fastapi import APIRouter, status
from fastapi.responses import JSONResponse

from artifex.api.responses import api_error, api_success
from artifex.api.schemas.data_source import ErrorResponse
from artifex.api.schemas.job import (
    PublishedJob,
    PublishJobRequest,
    PublishJobResponse,
)
from artifex.ontology.job_publication import (
    JobNotFoundError,
    JobPublicationConflictError,
    JobPublicationService,
    JobVersionNotFoundError,
    PublishJobCommand,
)


router = APIRouter(
    prefix="/jobs",
    tags=["jobs"],
    route_class=DishkaRoute,
)


@router.post(
    "/{job_id}/publish",
    operation_id="publishJob",
    response_model=PublishJobResponse,
    responses={
        status.HTTP_400_BAD_REQUEST: {
            "model": ErrorResponse,
            "description": "请求参数不合法",
        },
        status.HTTP_404_NOT_FOUND: {
            "model": ErrorResponse,
            "description": "岗位或岗位版本不存在",
        },
        status.HTTP_409_CONFLICT: {
            "model": ErrorResponse,
            "description": "岗位版本当前不能发布",
        },
    },
)
async def publish_job(
    job_id: str,
    payload: PublishJobRequest,
    service: FromDishka[JobPublicationService],
) -> Any:
    try:
        result = await service.publish(
            PublishJobCommand(
                job_id=job_id,
                version=payload.version,
                reviewer=payload.reviewer,
                review_note=payload.review_note,
            )
        )
    except (JobNotFoundError, JobVersionNotFoundError):
        return JSONResponse(
            status_code=status.HTTP_404_NOT_FOUND,
            content=api_error(
                "JOB_VERSION_NOT_FOUND",
                "岗位或指定岗位版本不存在",
            ),
        )
    except JobPublicationConflictError as error:
        return JSONResponse(
            status_code=status.HTTP_409_CONFLICT,
            content=api_error("JOB_PUBLICATION_CONFLICT", str(error)),
        )

    data = PublishedJob.model_validate(result, from_attributes=True)
    return api_success(data.model_dump(mode="json"))


__all__ = ["publish_job", "router"]
