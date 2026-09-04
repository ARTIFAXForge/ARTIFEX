from dataclasses import asdict
from typing import Annotated, Any

from dishka.integrations.fastapi import FromDishka
from fastapi import (
    APIRouter,
    File,
    Form,
    Path,
    Query,
    Request,
    UploadFile,
    status,
)
from fastapi.responses import JSONResponse, Response
from pydantic import ValidationError

from artifex.api.access import AccessControlledRoute, require_workspace
from artifex.cleaning.layout import MAX_LAYOUT_PAGES as RESUME_MAX_PREVIEW_PAGES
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
    ResumeConfirmResponse,
    ResumeConfirmResult as ResumeConfirmData,
    ResumeEditRequest,
    ResumeListResponse,
    ResumeParseAcceptedResponse,
    ResumeDetail,
    ResumeEvidenceBox,
    ResumePage,
    ResumeParseResponse,
    ResumePreviewPage,
    ResumeParseSettings,
    ResumeProgressResponse,
    ResumeProfileItemCreateRequest,
    ResumeRestoreRequest,
    ResumeReviewMutation,
    ResumeReviewMutationResponse,
    ResumeReviewPatchRequest,
    ResumeRunState,
    ResumeSkillCreateRequest,
    ResumeSummary,
    ResumeVersion,
    ResumeVersionsData,
    ResumeVersionsResponse,
    ResumeVersionMutation,
    ResumeVersionMutationResponse,
    ResumeWorkflowResponse,
    ResumeWorkflowResult as ResumeWorkflowData,
)
from artifex.ingestion.resume_service import (
    InvalidResumeFileError,
    ResumeConflictError,
    ResumeFileTooLargeError,
    ResumeInvalidStateError,
    ResumeNotFoundError,
    ResumeReviewConflictError,
    ResumeReviewPendingError,
    ResumeReviewTargetNotFoundError,
    ResumeService,
    UnsupportedResumeTypeError,
)
from artifex.identity.permissions import Permission
from artifex.models.resume import ResumeParseStatus, ResumeWorkflowDisposition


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
    archived: Annotated[
        bool,
        Query(
            description=(
                "是否只看已归档简历。归档走软删除，默认列表只返回未归档的；"
                "解析记录的档案视图传 true 才能看到归档后的记录。"
            )
        ),
    ] = False,
) -> dict[str, object]:
    """查询简历，支持 ID/文件名关键词、解析状态、归档与否筛选和分页。"""
    result = await service.list(
        page=page,
        page_size=page_size,
        keyword=keyword,
        status=status_filter,
        archived=archived,
    )
    data = ResumePage(
        items=[
            ResumeSummary(
                resume_id=item.resume_id,
                file_name=item.file_name,
                parse_status=item.parse_status,
                created_at=item.created_at,
                updated_at=item.updated_at,
                candidate_name=item.candidate_name,
                overall_confidence=item.overall_confidence,
                skill_count=item.skill_count,
                pending_count=item.pending_count,
                archived_at=item.archived_at,
                latest_run=(
                    ResumeRunState(**asdict(item.latest_run))
                    if item.latest_run is not None
                    else None
                ),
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
    file: Annotated[UploadFile | None, File()] = None,
    files: Annotated[list[UploadFile] | None, File()] = None,
    settings: Annotated[str | None, Form()] = None,
    normalize_skills: Annotated[bool, Form()] = True,
    hallucination_guard: Annotated[bool, Form()] = True,
) -> Any:
    if settings is not None:
        try:
            parsed_settings = ResumeParseSettings.model_validate_json(settings)
        except ValidationError:
            return JSONResponse(
                status_code=status.HTTP_400_BAD_REQUEST,
                content=api_error("VALIDATION_ERROR", "settings 必须是合法解析设置"),
            )
        normalize_skills = parsed_settings.normalize_skills
        hallucination_guard = parsed_settings.hallucination_guard

    uploads = list(files or [])
    batch_mode = bool(uploads)
    if file is not None:
        uploads.append(file)
    if not uploads:
        return JSONResponse(
            status_code=status.HTTP_400_BAD_REQUEST,
            content=api_error("VALIDATION_ERROR", "至少上传一份简历文件"),
        )
    if len(uploads) > 50:
        return JSONResponse(
            status_code=status.HTTP_400_BAD_REQUEST,
            content=api_error("TOO_MANY_FILES", "单次最多上传 50 份简历"),
        )

    accepted: list[dict[str, Any]] = []
    rejected: list[dict[str, str]] = []
    for upload in uploads:
        content = await upload.read(service.max_file_size_bytes + 1)
        try:
            result = await service.create(
                file_name=upload.filename,
                declared_content_type=upload.content_type,
                content=content,
                normalize_skills=normalize_skills,
                hallucination_guard=hallucination_guard,
                isolated=batch_mode,
            )
        except (
            ResumeFileTooLargeError,
            UnsupportedResumeTypeError,
            InvalidResumeFileError,
            ResumeConflictError,
        ) as error:
            if not batch_mode:
                return _single_upload_error(error)
            rejected.append(
                {
                    "file_name": upload.filename or "未命名文件",
                    "reason": _upload_error_message(error),
                }
            )
            continue
        accepted.append(
            {
                "id": result.resume_id,
                "resume_id": result.resume_id,
                "parse_run_id": result.parse_run_id,
                "file_name": result.file_name,
                "status": "waiting",
                "progress": 0.0,
                "stage": "queued",
                "stage_label": "等待解析",
                "queue_position": None,
            }
        )

    if batch_mode:
        return api_success(
            {
                "accepted": len(accepted),
                "rejected": rejected,
                "items": accepted,
            }
        )
    item = accepted[0]
    data = ResumeAccepted(
        resume_id=item["resume_id"],
        file_name=item["file_name"],
        parse_status="pending",
        parse_run_id=item["parse_run_id"],
        run_no=1,
    )
    return api_success(data.model_dump(mode="json"))


def _upload_error_message(error: Exception) -> str:
    if isinstance(error, ResumeFileTooLargeError):
        return "简历文件超过大小限制"
    if isinstance(error, ResumeConflictError):
        return "简历解析任务创建冲突，请重试"
    return str(error) or "上传失败"


def _single_upload_error(error: Exception) -> JSONResponse:
    if isinstance(error, ResumeFileTooLargeError):
        return JSONResponse(
            status_code=status.HTTP_413_CONTENT_TOO_LARGE,
            content=api_error("FILE_TOO_LARGE", "简历文件超过大小限制"),
        )
    if isinstance(error, UnsupportedResumeTypeError):
        return JSONResponse(
            status_code=status.HTTP_415_UNSUPPORTED_MEDIA_TYPE,
            content=api_error("UNSUPPORTED_FILE_TYPE", str(error)),
        )
    if isinstance(error, InvalidResumeFileError):
        return JSONResponse(
            status_code=status.HTTP_400_BAD_REQUEST,
            content=api_error("INVALID_RESUME_FILE", str(error)),
        )
    return JSONResponse(
        status_code=status.HTTP_409_CONFLICT,
        content=api_error("RESUME_CONFLICT", "简历解析任务创建冲突，请重试"),
    )


@router.get(
    "/{resume_id}/progress",
    operation_id="getResumeParseProgress",
    response_model=ResumeProgressResponse,
    responses={status.HTTP_404_NOT_FOUND: {"model": ErrorResponse}},
)
@require_workspace(Permission.DATA_MANAGE)
async def get_resume_progress(
    resume_id: str, service: FromDishka[ResumeService]
) -> Any:
    try:
        result = await service.progress(resume_id)
    except ResumeNotFoundError:
        return JSONResponse(
            status_code=status.HTTP_404_NOT_FOUND,
            content=api_error("RESUME_NOT_FOUND", "简历不存在"),
        )
    return api_success(ResumeRunState(**asdict(result)).model_dump(mode="json"))


@router.get(
    "/{resume_id}/versions",
    operation_id="listResumeParseVersions",
    response_model=ResumeVersionsResponse,
    responses={status.HTTP_404_NOT_FOUND: {"model": ErrorResponse}},
)
@require_workspace(Permission.DATA_MANAGE)
async def list_resume_versions(
    resume_id: str, service: FromDishka[ResumeService]
) -> Any:
    try:
        versions = await service.versions(resume_id)
    except ResumeNotFoundError:
        return JSONResponse(
            status_code=status.HTTP_404_NOT_FOUND,
            content=api_error("RESUME_NOT_FOUND", "简历不存在"),
        )
    data = ResumeVersionsData(
        items=[ResumeVersion(**asdict(item)) for item in versions],
        total=len(versions),
    )
    return api_success(data.model_dump(mode="json"))


def _resume_detail_data(result: Any) -> ResumeDetail:
    return ResumeDetail(
        resume_id=result.resume_id,
        file_name=result.file_name,
        parse_status=result.parse_status,
        candidate_profile=result.candidate_profile,
        warnings=result.warnings,
        failure=result.failure,
        pending_count=result.pending_count,
        review_status=result.review_status,
        review_revision=result.review_revision,
        confirmation_source=result.confirmation_source,
        latest_run=(
            ResumeRunState(**asdict(result.latest_run))
            if result.latest_run is not None
            else None
        ),
        candidate_name=result.candidate_name,
        basic_fields=result.basic_fields or [],
        experiences=result.experiences or [],
        educations=result.educations or [],
        projects=result.projects or [],
        unreviewed_count=result.unreviewed_count,
        pages=[ResumePreviewPage(**page) for page in result.pages],
        evidence_boxes=[ResumeEvidenceBox(**box) for box in result.evidence_boxes],
        layout_source=result.layout_source,
        archived_at=result.archived_at,
    )


@router.get(
    "/{resume_id}/versions/{run_no}",
    operation_id="getResumeVersion",
    response_model=ResumeParseResponse,
    responses={status.HTTP_404_NOT_FOUND: {"model": ErrorResponse}},
)
@require_workspace(Permission.DATA_MANAGE)
async def get_resume_version(
    resume_id: str,
    service: FromDishka[ResumeService],
    run_no: int = Path(ge=1),
) -> Any:
    try:
        result = await service.version_detail(resume_id, run_no)
    except ResumeNotFoundError:
        return JSONResponse(
            status_code=status.HTTP_404_NOT_FOUND,
            content=api_error("RESUME_VERSION_NOT_FOUND", "简历版本不存在"),
        )
    return api_success(_resume_detail_data(result).model_dump(mode="json"))


@router.post(
    "/{resume_id}/versions",
    operation_id="createResumeEditVersion",
    response_model=ResumeVersionMutationResponse,
    responses={
        status.HTTP_400_BAD_REQUEST: {"model": ErrorResponse},
        status.HTTP_404_NOT_FOUND: {"model": ErrorResponse},
        status.HTTP_409_CONFLICT: {"model": ErrorResponse},
    },
)
@require_workspace(Permission.DATA_MANAGE)
async def create_resume_edit_version(
    resume_id: str,
    payload: ResumeEditRequest,
    request: Request,
    service: FromDishka[ResumeService],
) -> Any:
    try:
        result = await service.edit_version(
            resume_id=resume_id,
            candidate_name=payload.candidate_name,
            work_experience_years=payload.work_experience_years,
            education=[item.model_dump() for item in payload.education],
            work_experiences=[
                item.model_dump() for item in payload.work_experiences
            ],
            project_experiences=[
                item.model_dump() for item in payload.project_experiences
            ],
            skills=[item.model_dump() for item in payload.skills],
            change_reason=payload.change_reason,
            expected_parse_run_id=payload.expected_parse_run_id,
            actor_id=request.state.principal.actor_id,
        )
    except ResumeNotFoundError:
        return JSONResponse(
            status_code=status.HTTP_404_NOT_FOUND,
            content=api_error("RESUME_NOT_FOUND", "简历不存在"),
        )
    except ResumeReviewConflictError as error:
        return JSONResponse(
            status_code=status.HTTP_409_CONFLICT,
            content=api_error(error.code, str(error)),
        )
    except ResumeInvalidStateError as error:
        return JSONResponse(
            status_code=status.HTTP_400_BAD_REQUEST,
            content=api_error(error.code, str(error)),
        )
    return api_success(ResumeVersionMutation(**asdict(result)).model_dump(mode="json"))


@router.post(
    "/{resume_id}/versions/{run_no}/restore",
    operation_id="restoreResumeVersion",
    response_model=ResumeVersionMutationResponse,
    responses={
        status.HTTP_404_NOT_FOUND: {"model": ErrorResponse},
        status.HTTP_409_CONFLICT: {"model": ErrorResponse},
    },
)
@require_workspace(Permission.DATA_MANAGE)
async def restore_resume_version(
    resume_id: str,
    payload: ResumeRestoreRequest,
    request: Request,
    service: FromDishka[ResumeService],
    run_no: int = Path(ge=1),
) -> Any:
    try:
        result = await service.restore_version(
            resume_id=resume_id,
            run_no=run_no,
            change_reason=payload.change_reason,
            actor_id=request.state.principal.actor_id,
        )
    except ResumeNotFoundError:
        return JSONResponse(
            status_code=status.HTTP_404_NOT_FOUND,
            content=api_error("RESUME_VERSION_NOT_FOUND", "简历版本不存在"),
        )
    except (ResumeConflictError, ResumeReviewConflictError) as error:
        return JSONResponse(
            status_code=status.HTTP_409_CONFLICT,
            content=api_error("RESUME_CONFLICT", str(error) or "版本恢复冲突"),
        )
    return api_success(ResumeVersionMutation(**asdict(result)).model_dump(mode="json"))


@router.patch(
    "/{resume_id}/fields",
    operation_id="patchResumeReviewItem",
    response_model=ResumeReviewMutationResponse,
    responses={
        status.HTTP_400_BAD_REQUEST: {"model": ErrorResponse},
        status.HTTP_404_NOT_FOUND: {"model": ErrorResponse},
        status.HTTP_409_CONFLICT: {"model": ErrorResponse},
    },
)
@require_workspace(Permission.DATA_MANAGE)
async def patch_resume_review_item(
    resume_id: str,
    payload: ResumeReviewPatchRequest,
    request: Request,
    service: FromDishka[ResumeService],
) -> Any:
    try:
        result = await service.patch_review(
            resume_id=resume_id,
            target_type=payload.target_type,
            target_id=payload.target_id,
            action=payload.action,
            value=payload.value,
            level=payload.level,
            actor_id=request.state.principal.actor_id,
            expected_revision=payload.expected_revision,
        )
    except ResumeReviewTargetNotFoundError:
        return JSONResponse(
            status_code=status.HTTP_404_NOT_FOUND,
            content=api_error("REVIEW_TARGET_NOT_FOUND", "校对项不存在"),
        )
    except ResumeNotFoundError:
        return JSONResponse(
            status_code=status.HTTP_404_NOT_FOUND,
            content=api_error("RESUME_NOT_FOUND", "简历不存在"),
        )
    except (ResumeReviewConflictError, ResumeInvalidStateError) as error:
        http_status = (
            status.HTTP_400_BAD_REQUEST
            if error.code == "INVALID_REVIEW_VALUE"
            else status.HTTP_409_CONFLICT
        )
        return JSONResponse(
            status_code=http_status,
            content=api_error(error.code, str(error)),
        )
    return api_success(ResumeReviewMutation(**asdict(result)).model_dump(mode="json"))


@router.post(
    "/{resume_id}/skills",
    operation_id="addResumeReviewSkill",
    status_code=status.HTTP_201_CREATED,
    response_model=ResumeReviewMutationResponse,
    responses={
        status.HTTP_400_BAD_REQUEST: {"model": ErrorResponse},
        status.HTTP_404_NOT_FOUND: {"model": ErrorResponse},
        status.HTTP_409_CONFLICT: {"model": ErrorResponse},
    },
)
@require_workspace(Permission.DATA_MANAGE)
async def add_resume_review_skill(
    resume_id: str,
    payload: ResumeSkillCreateRequest,
    request: Request,
    service: FromDishka[ResumeService],
) -> Any:
    try:
        result = await service.add_review_skill(
            resume_id=resume_id,
            name=payload.name,
            level=payload.level,
            evidence_text=payload.evidence_text,
            actor_id=request.state.principal.actor_id,
            expected_revision=payload.expected_revision,
        )
    except ResumeNotFoundError:
        return JSONResponse(
            status_code=status.HTTP_404_NOT_FOUND,
            content=api_error("RESUME_NOT_FOUND", "简历不存在"),
        )
    except (ResumeReviewConflictError, ResumeInvalidStateError) as error:
        http_status = (
            status.HTTP_400_BAD_REQUEST
            if error.code == "INVALID_REVIEW_VALUE"
            else status.HTTP_409_CONFLICT
        )
        return JSONResponse(
            status_code=http_status,
            content=api_error(error.code, str(error)),
        )
    return api_success(ResumeReviewMutation(**asdict(result)).model_dump(mode="json"))


@router.post(
    "/{resume_id}/profile-items",
    operation_id="addResumeReviewProfileItem",
    status_code=status.HTTP_201_CREATED,
    response_model=ResumeReviewMutationResponse,
    responses={
        status.HTTP_400_BAD_REQUEST: {"model": ErrorResponse},
        status.HTTP_404_NOT_FOUND: {"model": ErrorResponse},
        status.HTTP_409_CONFLICT: {"model": ErrorResponse},
    },
)
@require_workspace(Permission.DATA_MANAGE)
async def add_resume_review_profile_item(
    resume_id: str,
    payload: ResumeProfileItemCreateRequest,
    request: Request,
    service: FromDishka[ResumeService],
) -> Any:
    try:
        result = await service.add_review_profile_item(
            resume_id=resume_id,
            target_type=payload.target_type,
            value=payload.value,
            actor_id=request.state.principal.actor_id,
            expected_revision=payload.expected_revision,
        )
    except ResumeReviewTargetNotFoundError:
        return JSONResponse(
            status_code=status.HTTP_404_NOT_FOUND,
            content=api_error("REVIEW_TARGET_NOT_FOUND", "校对项不存在"),
        )
    except ResumeNotFoundError:
        return JSONResponse(
            status_code=status.HTTP_404_NOT_FOUND,
            content=api_error("RESUME_NOT_FOUND", "简历不存在"),
        )
    except (ResumeReviewConflictError, ResumeInvalidStateError) as error:
        http_status = (
            status.HTTP_400_BAD_REQUEST
            if error.code == "INVALID_REVIEW_VALUE"
            else status.HTTP_409_CONFLICT
        )
        return JSONResponse(
            status_code=http_status,
            content=api_error(error.code, str(error)),
        )
    return api_success(ResumeReviewMutation(**asdict(result)).model_dump(mode="json"))


@router.post(
    "/{resume_id}/confirm",
    operation_id="confirmResumeReview",
    response_model=ResumeConfirmResponse,
    responses={
        status.HTTP_404_NOT_FOUND: {"model": ErrorResponse},
        status.HTTP_409_CONFLICT: {"model": ErrorResponse},
    },
)
@require_workspace(Permission.DATA_MANAGE)
async def confirm_resume_review(
    resume_id: str,
    request: Request,
    service: FromDishka[ResumeService],
    expected_revision: int | None = Query(default=None, ge=0),
) -> Any:
    try:
        result = await service.confirm(
            resume_id=resume_id,
            actor_id=request.state.principal.actor_id,
            expected_revision=expected_revision,
        )
    except ResumeNotFoundError:
        return JSONResponse(
            status_code=status.HTTP_404_NOT_FOUND,
            content=api_error("RESUME_NOT_FOUND", "简历不存在"),
        )
    except (
        ResumeReviewPendingError,
        ResumeReviewConflictError,
        ResumeInvalidStateError,
    ) as error:
        return JSONResponse(
            status_code=status.HTTP_409_CONFLICT,
            content=api_error(error.code, str(error)),
        )
    data = ResumeConfirmData(
        status="confirmed",
        talent_id=result.talent_id,
        parse_run_id=result.parse_run_id,
        version=result.version,
        review_revision=result.review_revision,
        confirmed_at=result.confirmed_at,
    )
    return api_success(data.model_dump(mode="json"))


async def _start_followup(
    *, resume_id: str, service: ResumeService, trigger: str
) -> Any:
    try:
        result = (
            await service.retry(resume_id)
            if trigger == "retry"
            else await service.reparse(resume_id)
        )
    except ResumeNotFoundError:
        return JSONResponse(
            status_code=status.HTTP_404_NOT_FOUND,
            content=api_error("RESUME_NOT_FOUND", "简历不存在"),
        )
    except ResumeInvalidStateError as error:
        return JSONResponse(
            status_code=status.HTTP_409_CONFLICT,
            content=api_error(error.code, str(error)),
        )
    except ResumeConflictError:
        return JSONResponse(
            status_code=status.HTTP_409_CONFLICT,
            content=api_error("RESUME_CONFLICT", "解析版本创建冲突，请重试"),
        )
    return api_success(ResumeWorkflowData(**asdict(result)).model_dump(mode="json"))


@router.post(
    "/{resume_id}/retry",
    operation_id="retryResumeParse",
    status_code=status.HTTP_202_ACCEPTED,
    response_model=ResumeWorkflowResponse,
    responses={
        status.HTTP_404_NOT_FOUND: {"model": ErrorResponse},
        status.HTTP_409_CONFLICT: {"model": ErrorResponse},
    },
)
@require_workspace(Permission.DATA_MANAGE)
async def retry_resume_parse(resume_id: str, service: FromDishka[ResumeService]) -> Any:
    return await _start_followup(resume_id=resume_id, service=service, trigger="retry")


@router.post(
    "/{resume_id}/reparse",
    operation_id="reparseResume",
    status_code=status.HTTP_202_ACCEPTED,
    response_model=ResumeWorkflowResponse,
    responses={
        status.HTTP_400_BAD_REQUEST: {"model": ErrorResponse},
        status.HTTP_404_NOT_FOUND: {"model": ErrorResponse},
        status.HTTP_409_CONFLICT: {"model": ErrorResponse},
        status.HTTP_413_CONTENT_TOO_LARGE: {"model": ErrorResponse},
        status.HTTP_415_UNSUPPORTED_MEDIA_TYPE: {"model": ErrorResponse},
    },
)
@require_workspace(Permission.DATA_MANAGE)
async def reparse_resume(
    resume_id: str,
    service: FromDishka[ResumeService],
    file: Annotated[UploadFile | None, File()] = None,
    settings: Annotated[str | None, Form()] = None,
    normalize_skills: Annotated[bool | None, Form()] = None,
    hallucination_guard: Annotated[bool | None, Form()] = None,
) -> Any:
    apply_settings = any(
        value is not None
        for value in (
            normalize_skills,
            hallucination_guard,
        )
    )
    if settings is not None:
        try:
            parsed_settings = ResumeParseSettings.model_validate_json(settings)
        except ValidationError:
            return JSONResponse(
                status_code=status.HTTP_400_BAD_REQUEST,
                content=api_error("VALIDATION_ERROR", "settings 必须是合法解析设置"),
            )
        normalize_skills = parsed_settings.normalize_skills
        hallucination_guard = parsed_settings.hallucination_guard
        apply_settings = True
    content = (
        await file.read(service.max_file_size_bytes + 1) if file is not None else None
    )
    try:
        result = await service.reparse(
            resume_id,
            file_name=file.filename if file is not None else None,
            content=content,
            normalize_skills=normalize_skills,
            hallucination_guard=hallucination_guard,
            apply_settings=apply_settings,
        )
    except ResumeNotFoundError:
        return JSONResponse(
            status_code=status.HTTP_404_NOT_FOUND,
            content=api_error("RESUME_NOT_FOUND", "简历不存在"),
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
    except ResumeInvalidStateError as error:
        return JSONResponse(
            status_code=status.HTTP_409_CONFLICT,
            content=api_error(error.code, str(error)),
        )
    except ResumeConflictError:
        return JSONResponse(
            status_code=status.HTTP_409_CONFLICT,
            content=api_error("RESUME_CONFLICT", "解析版本创建冲突，请重试"),
        )
    return api_success(ResumeWorkflowData(**asdict(result)).model_dump(mode="json"))


@router.post(
    "/{resume_id}/cancel",
    operation_id="cancelResumeParse",
    response_model=ResumeWorkflowResponse,
    responses={
        status.HTTP_404_NOT_FOUND: {"model": ErrorResponse},
        status.HTTP_409_CONFLICT: {"model": ErrorResponse},
    },
)
@require_workspace(Permission.DATA_MANAGE)
async def cancel_resume_parse(
    resume_id: str, service: FromDishka[ResumeService]
) -> Any:
    try:
        result = await service.cancel(resume_id)
    except ResumeNotFoundError:
        return JSONResponse(
            status_code=status.HTTP_404_NOT_FOUND,
            content=api_error("RESUME_NOT_FOUND", "简历不存在"),
        )
    except ResumeInvalidStateError as error:
        return JSONResponse(
            status_code=status.HTTP_409_CONFLICT,
            content=api_error(error.code, str(error)),
        )
    return api_success(ResumeWorkflowData(**asdict(result)).model_dump(mode="json"))


async def _set_resume_disposition(
    *,
    resume_id: str,
    service: ResumeService,
    disposition: ResumeWorkflowDisposition,
) -> Any:
    try:
        result = await service.set_disposition(resume_id, disposition)
    except ResumeNotFoundError:
        return JSONResponse(
            status_code=status.HTTP_404_NOT_FOUND,
            content=api_error("RESUME_NOT_FOUND", "简历不存在"),
        )
    except ResumeInvalidStateError as error:
        return JSONResponse(
            status_code=status.HTTP_409_CONFLICT,
            content=api_error(error.code, str(error)),
        )
    return api_success(ResumeWorkflowData(**asdict(result)).model_dump(mode="json"))


@router.post(
    "/{resume_id}/ignore",
    operation_id="ignoreResumeParse",
    response_model=ResumeWorkflowResponse,
    responses={status.HTTP_404_NOT_FOUND: {"model": ErrorResponse}},
)
@require_workspace(Permission.DATA_MANAGE)
async def ignore_resume_parse(
    resume_id: str, service: FromDishka[ResumeService]
) -> Any:
    return await _set_resume_disposition(
        resume_id=resume_id,
        service=service,
        disposition=ResumeWorkflowDisposition.IGNORED,
    )


@router.post(
    "/{resume_id}/manual-entry",
    operation_id="markResumeForManualEntry",
    response_model=ResumeWorkflowResponse,
    responses={
        status.HTTP_404_NOT_FOUND: {"model": ErrorResponse},
        status.HTTP_409_CONFLICT: {"model": ErrorResponse},
    },
)
@require_workspace(Permission.DATA_MANAGE)
async def mark_resume_for_manual_entry(
    resume_id: str, service: FromDishka[ResumeService]
) -> Any:
    try:
        result = await service.start_manual_entry(resume_id)
    except ResumeNotFoundError:
        return JSONResponse(
            status_code=status.HTTP_404_NOT_FOUND,
            content=api_error("RESUME_NOT_FOUND", "简历不存在"),
        )
    except ResumeInvalidStateError as error:
        return JSONResponse(
            status_code=status.HTTP_409_CONFLICT,
            content=api_error(error.code, str(error)),
        )
    return api_success(ResumeWorkflowData(**asdict(result)).model_dump(mode="json"))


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
    data = _resume_detail_data(result)
    return api_success(data.model_dump(mode="json"))


@router.get(
    "/{resume_id}/pages/{page_no}/image",
    operation_id="getResumePageImage",
    response_class=Response,
    responses={
        status.HTTP_200_OK: {
            "content": {
                "image/webp": {"schema": {"type": "string", "format": "binary"}}
            },
            "description": "该页的预览图（WebP）。",
        },
        status.HTTP_404_NOT_FOUND: {
            "model": ErrorResponse,
            "description": "简历不存在，或该页没有渲染出预览图",
        },
    },
)
@require_workspace(Permission.DATA_MANAGE)
async def get_resume_page_image(
    resume_id: str,
    page_no: Annotated[int, Path(ge=1, le=RESUME_MAX_PREVIEW_PAGES)],
    service: FromDishka[ResumeService],
) -> Any:
    """返回某一页的预览底图，供校对工作台叠加坐标标注。

    图片是解析时渲染的派生产物，跟随简历的工作区隔离与权限；没有渲染成功的页
    直接 404，不返回占位图，以免看起来像「这页是空白的」。
    """

    try:
        image = await service.page_image(resume_id, page_no)
    except ResumeNotFoundError:
        return JSONResponse(
            status_code=status.HTTP_404_NOT_FOUND,
            content=api_error("RESUME_NOT_FOUND", "简历不存在"),
        )
    if image is None:
        return JSONResponse(
            status_code=status.HTTP_404_NOT_FOUND,
            content=api_error("RESUME_PAGE_IMAGE_NOT_FOUND", "该页没有预览图"),
        )
    return Response(
        content=image,
        media_type="image/webp",
        headers={
            # 派生自不可变的 parse run，内容不会再变；私有缓存即可。
            "Cache-Control": "private, max-age=3600",
        },
    )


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
    responses={
        status.HTTP_404_NOT_FOUND: {"model": ErrorResponse},
        status.HTTP_409_CONFLICT: {"model": ErrorResponse},
    },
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
    except ResumeInvalidStateError as error:
        return JSONResponse(
            status_code=status.HTTP_409_CONFLICT,
            content=api_error(error.code, str(error)),
        )
    return Response(status_code=status.HTTP_204_NO_CONTENT)


__all__ = ["router"]
