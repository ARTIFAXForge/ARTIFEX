from typing import Any

from dishka.integrations.fastapi import FromDishka
from fastapi import APIRouter, File, Query, UploadFile, status
from fastapi.responses import JSONResponse, Response

from artifex.api.access import AccessControlledRoute, require_workspace
from artifex.api.responses import api_error, api_success
from artifex.api.schemas.common import BoundedQueryText
from artifex.api.schemas.archive import (
    ArchiveData,
    ArchiveResponse,
    UnarchiveData,
    UnarchiveResponse,
)
from artifex.api.schemas.data_source import ErrorResponse
from artifex.api.schemas.resume import (
    ResumeAccepted,
    ResumeListResponse,
    ResumeParseAcceptedResponse,
    ResumeDetail,
    ResumePage,
    ResumeParseResponse,
    ResumeSummary,
)
from artifex.ingestion.resume_service import (
    InvalidResumeFileError,
    ResumeConflictError,
    ResumeFileTooLargeError,
    ResumeNotFoundError,
    ResumeService,
    UnsupportedResumeTypeError,
)
from artifex.identity.permissions import Permission
from artifex.models.resume import ResumeParseStatus


router = APIRouter(
    prefix="/resumes", tags=["resumes"], route_class=AccessControlledRoute
)


@router.get(
    "",
    operation_id="listResumes",
    response_model=ResumeListResponse,
    responses={
        status.HTTP_400_BAD_REQUEST: {
            "model": ErrorResponse,
            "description": "请求参数不合法",
        }
    },
)
@require_workspace(Permission.DATA_MANAGE)
async def list_resumes(
    service: FromDishka[ResumeService],
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=20, ge=1, le=100),
    keyword: BoundedQueryText | None = Query(default=None),
    status_filter: ResumeParseStatus | None = Query(default=None, alias="status"),
) -> dict[str, object]:
    """查询未归档简历，支持 ID/文件名关键词、解析状态筛选和分页。"""
    result = await service.list(
        page=page,
        page_size=page_size,
        keyword=keyword,
        status=status_filter,
    )
    data = ResumePage(
        items=[
            ResumeSummary(
                resume_id=item.resume_id,
                file_name=item.file_name,
                parse_status=item.parse_status,
                created_at=item.created_at,
                updated_at=item.updated_at,
            )
            for item in result.items
        ],
        page=result.page,
        page_size=result.page_size,
        total=result.total,
        has_next=result.has_next,
    )
    return api_success(data.model_dump(mode="json"))


@router.post(
    "/parse",
    operation_id="parseResume",
    status_code=status.HTTP_202_ACCEPTED,
    response_model=ResumeParseAcceptedResponse,
    responses={
        status.HTTP_400_BAD_REQUEST: {"model": ErrorResponse},
        status.HTTP_409_CONFLICT: {"model": ErrorResponse},
        status.HTTP_413_CONTENT_TOO_LARGE: {"model": ErrorResponse},
        status.HTTP_415_UNSUPPORTED_MEDIA_TYPE: {"model": ErrorResponse},
    },
)
@require_workspace(Permission.DATA_MANAGE)
async def parse_resume(
    service: FromDishka[ResumeService],
    file: UploadFile = File(...),
) -> Any:
    content = await file.read(service.max_file_size_bytes + 1)
    try:
        result = await service.create(
            file_name=file.filename,
            declared_content_type=file.content_type,
            content=content,
        )
    except ResumeFileTooLargeError:
        return JSONResponse(
            status_code=status.HTTP_413_CONTENT_TOO_LARGE,
            content=api_error("FILE_TOO_LARGE", "简历文件超过大小限制"),
        )
    except UnsupportedResumeTypeError as error:
        return JSONResponse(
            status_code=status.HTTP_415_UNSUPPORTED_MEDIA_TYPE,
            content=api_error("UNSUPPORTED_FILE_TYPE", str(error)),
        )
    except InvalidResumeFileError as error:
        return JSONResponse(
            status_code=status.HTTP_400_BAD_REQUEST,
            content=api_error("INVALID_RESUME_FILE", str(error)),
        )
    except ResumeConflictError:
        return JSONResponse(
            status_code=status.HTTP_409_CONFLICT,
            content=api_error("RESUME_CONFLICT", "简历解析任务创建冲突，请重试"),
        )

    data = ResumeAccepted(
        resume_id=result.resume_id,
        file_name=result.file_name,
        parse_status="pending",
    )
    return api_success(data.model_dump(mode="json"))


@router.get(
    "/{resume_id}",
    operation_id="getResume",
    response_model=ResumeParseResponse,
    responses={status.HTTP_404_NOT_FOUND: {"model": ErrorResponse}},
)
@require_workspace(Permission.DATA_MANAGE)
async def get_resume(resume_id: str, service: FromDishka[ResumeService]) -> Any:
    try:
        result = await service.get(resume_id)
    except ResumeNotFoundError:
        return JSONResponse(
            status_code=status.HTTP_404_NOT_FOUND,
            content=api_error("RESUME_NOT_FOUND", "简历不存在"),
        )
    data = ResumeDetail(
        resume_id=result.resume_id,
        file_name=result.file_name,
        parse_status=result.parse_status,
        candidate_profile=result.candidate_profile,
        warnings=result.warnings,
        failure=result.failure,
    )
    return api_success(data.model_dump(mode="json"))


@router.post(
    "/{resume_id}/archive",
    operation_id="archiveResume",
    response_model=ArchiveResponse,
    responses={status.HTTP_404_NOT_FOUND: {"model": ErrorResponse}},
)
@require_workspace(Permission.DATA_MANAGE)
async def archive_resume(
    resume_id: str,
    service: FromDishka[ResumeService],
) -> Any:
    try:
        result = await service.archive(resume_id)
    except ResumeNotFoundError:
        return JSONResponse(
            status_code=status.HTTP_404_NOT_FOUND,
            content=api_error("RESUME_NOT_FOUND", "简历不存在"),
        )
    data = ArchiveData(
        resource_type="resume",
        resource_id=result.resume_id,
        status="archived",
    )
    return api_success(data.model_dump(mode="json"))


@router.post(
    "/{resume_id}/unarchive",
    operation_id="unarchiveResume",
    response_model=UnarchiveResponse,
    responses={status.HTTP_404_NOT_FOUND: {"model": ErrorResponse}},
)
@require_workspace(Permission.DATA_MANAGE)
async def unarchive_resume(
    resume_id: str,
    service: FromDishka[ResumeService],
) -> Any:
    try:
        result = await service.unarchive(resume_id)
    except ResumeNotFoundError:
        return JSONResponse(
            status_code=status.HTTP_404_NOT_FOUND,
            content=api_error("RESUME_NOT_FOUND", "简历不存在"),
        )
    data = UnarchiveData(
        resource_type="resume",
        resource_id=result.resume_id,
        status="active",
    )
    return api_success(data.model_dump(mode="json"))


@router.delete(
    "/{resume_id}",
    operation_id="deleteResume",
    status_code=status.HTTP_204_NO_CONTENT,
    responses={status.HTTP_404_NOT_FOUND: {"model": ErrorResponse}},
)
@require_workspace(Permission.DATA_MANAGE)
async def delete_resume(resume_id: str, service: FromDishka[ResumeService]) -> Response:
    try:
        await service.delete(resume_id)
    except ResumeNotFoundError:
        return JSONResponse(
            status_code=status.HTTP_404_NOT_FOUND,
            content=api_error("RESUME_NOT_FOUND", "简历不存在"),
        )
    return Response(status_code=status.HTTP_204_NO_CONTENT)


__all__ = ["router"]
