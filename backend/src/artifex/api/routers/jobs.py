from typing import Any

from dishka.integrations.fastapi import FromDishka
from fastapi import APIRouter, Query, status
from fastapi.responses import JSONResponse

from artifex.api.access import AccessControlledRoute, require_workspace
from artifex.api.responses import api_error, api_success
from artifex.api.schemas.archive import (
    ArchiveData,
    ArchiveResponse,
    UnarchiveData,
    UnarchiveResponse,
)
from artifex.api.schemas.data_source import ErrorResponse
from artifex.api.schemas.field import FieldCode
from artifex.api.schemas.job import (
    CreateJobRequest,
    JobDetail,
    JobDetailResponse,
    JobListResponse,
    JobMutationResponse,
    JobMutationResult,
    JobPage,
    JobSkill,
    JobSummary,
    UpdateJobRequest,
)
from artifex.models.enums import JobLevel, ReviewStatus
from artifex.identity.permissions import Permission
from artifex.ontology.job_service import (
    EvidenceNotFoundError,
    JobConflictError,
    JobNotFoundError,
    JobService,
    JobTransitionError,
    SkillConflictError,
    SkillNotFoundError,
)


router = APIRouter(
    prefix="/jobs",
    tags=["jobs"],
    route_class=AccessControlledRoute,
)


validation_error_response = {
    status.HTTP_400_BAD_REQUEST: {
        "model": ErrorResponse,
        "description": "请求参数不合法",
    }
}


@router.get(
    "",
    operation_id="listJobs",
    response_model=JobListResponse,
    responses=validation_error_response,
)
@require_workspace(Permission.CATALOG_READ)
async def list_jobs(
    service: FromDishka[JobService],
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=20, ge=1, le=100),
    keyword: str | None = Query(default=None),
    field: FieldCode | None = Query(default=None),
    level: JobLevel | None = Query(default=None),
    status_filter: ReviewStatus | None = Query(default=None, alias="status"),
) -> dict[str, object]:
    """查询岗位列表，支持关键词、领域、级别、状态筛选和分页。"""
    result = await service.list(
        page=page,
        page_size=page_size,
        keyword=keyword,
        field=field,
        level=level,
        status=status_filter,
    )
    data = JobPage(
        items=[
            JobSummary(
                job_id=item.job_id,
                job_number=item.job_number,
                note=item.note,
                job_name=item.job_name,
                normalized_name=item.normalized_name,
                field=item.field,
                level=item.level,
                status=item.status,
                confidence=item.confidence,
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
    "",
    operation_id="createJob",
    status_code=status.HTTP_201_CREATED,
    response_model=JobMutationResponse,
    responses={
        **validation_error_response,
        status.HTTP_404_NOT_FOUND: {
            "model": ErrorResponse,
            "description": "请求引用的技能不存在",
        },
        status.HTTP_409_CONFLICT: {
            "model": ErrorResponse,
            "description": "岗位名称冲突或技能冲突",
        },
    },
)
@require_workspace(Permission.CATALOG_EDIT)
async def create_job(
    payload: CreateJobRequest,
    service: FromDishka[JobService],
) -> Any:
    """创建岗位并立即生效。"""
    try:
        result = await service.create_draft(
            job_name=payload.job_name,
            field=payload.field,
            level=payload.level,
            definition=payload.definition,
            note=payload.note,
            required_skills=[s.model_dump() for s in payload.required_skills],
            preferred_skills=[s.model_dump() for s in payload.preferred_skills],
            core_responsibilities=payload.core_responsibilities,
            application_scenarios=payload.application_scenarios,
        )
    except SkillNotFoundError as error:
        return JSONResponse(
            status_code=status.HTTP_404_NOT_FOUND,
            content=api_error("SKILL_NOT_FOUND", str(error)),
        )
    except EvidenceNotFoundError as error:
        return JSONResponse(
            status_code=status.HTTP_404_NOT_FOUND,
            content=api_error("EVIDENCE_NOT_FOUND", str(error)),
        )
    except SkillConflictError as error:
        return JSONResponse(
            status_code=status.HTTP_409_CONFLICT,
            content=api_error("SKILL_CONFLICT", str(error)),
        )
    except JobConflictError as error:
        return JSONResponse(
            status_code=status.HTTP_409_CONFLICT,
            content=api_error("JOB_CONFLICT", str(error)),
        )

    data = JobMutationResult(
        job_id=result.job_id,
        job_number=result.job_number,
        note=result.note,
        status=result.status,
        version=result.version,
        change_log_id=result.change_log_id,
    )
    return api_success(data.model_dump(mode="json"))


@router.post(
    "/{job_id}/archive",
    operation_id="archiveJob",
    response_model=ArchiveResponse,
    responses={status.HTTP_404_NOT_FOUND: {"model": ErrorResponse}},
)
@require_workspace(Permission.CATALOG_EDIT)
async def archive_job(
    job_id: str,
    service: FromDishka[JobService],
) -> Any:
    try:
        result = await service.archive_job(job_id)
    except JobNotFoundError:
        return JSONResponse(
            status_code=status.HTTP_404_NOT_FOUND,
            content=api_error("JOB_NOT_FOUND", "岗位不存在"),
        )
    data = ArchiveData(
        resource_type="job",
        resource_id=result.job_id,
        status="archived",
    )
    return api_success(data.model_dump(mode="json"))


@router.post(
    "/{job_id}/unarchive",
    operation_id="unarchiveJob",
    response_model=UnarchiveResponse,
    responses={
        status.HTTP_404_NOT_FOUND: {"model": ErrorResponse},
        status.HTTP_409_CONFLICT: {"model": ErrorResponse},
    },
)
@require_workspace(Permission.CATALOG_EDIT)
async def unarchive_job(
    job_id: str,
    service: FromDishka[JobService],
) -> Any:
    try:
        result = await service.unarchive_job(job_id)
    except JobNotFoundError:
        return JSONResponse(
            status_code=status.HTTP_404_NOT_FOUND,
            content=api_error("JOB_NOT_FOUND", "岗位不存在"),
        )
    except JobTransitionError as error:
        return JSONResponse(
            status_code=status.HTTP_409_CONFLICT,
            content=api_error("JOB_INVALID_TRANSITION", str(error)),
        )
    data = UnarchiveData(
        resource_type="job",
        resource_id=result.job_id,
        status="published",
    )
    return api_success(data.model_dump(mode="json"))


@router.get(
    "/{job_id}",
    operation_id="getJob",
    response_model=JobDetailResponse,
    responses={
        **validation_error_response,
        status.HTTP_404_NOT_FOUND: {
            "model": ErrorResponse,
            "description": "岗位不存在",
        },
    },
)
@require_workspace(Permission.CATALOG_READ)
async def get_job(
    job_id: str,
    service: FromDishka[JobService],
) -> Any:
    """查询岗位详情。"""
    try:
        result = await service.get_detail(job_id)
    except JobNotFoundError:
        return JSONResponse(
            status_code=status.HTTP_404_NOT_FOUND,
            content=api_error("JOB_NOT_FOUND", "岗位不存在"),
        )

    data = JobDetail(
        job_id=result.job_id,
        job_number=result.job_number,
        note=result.note,
        job_version_id=result.job_version_id,
        job_name=result.job_name,
        normalized_name=result.normalized_name,
        field=result.field,
        level=result.level,
        status=result.status,
        version=result.version,
        definition=result.definition,
        confidence=result.confidence,
        review_status=result.review_status,
        change_reason=result.change_reason,
        core_responsibilities=result.core_responsibilities,
        application_scenarios=result.application_scenarios,
        required_skills=[
            JobSkill(
                skill_id=s.skill_id,
                skill_name=s.skill_name,
                weight=s.weight,
                confidence=s.confidence,
                evidence_ids=s.evidence_ids,
            )
            for s in result.required_skills
        ],
        preferred_skills=[
            JobSkill(
                skill_id=s.skill_id,
                skill_name=s.skill_name,
                weight=s.weight,
                confidence=s.confidence,
                evidence_ids=s.evidence_ids,
            )
            for s in result.preferred_skills
        ],
        created_at=result.created_at,
        updated_at=result.updated_at,
    )
    return api_success(data.model_dump(mode="json"))


@router.patch(
    "/{job_id}",
    operation_id="updateJob",
    response_model=JobMutationResponse,
    responses={
        **validation_error_response,
        status.HTTP_404_NOT_FOUND: {
            "model": ErrorResponse,
            "description": "岗位或技能不存在",
        },
        status.HTTP_409_CONFLICT: {
            "model": ErrorResponse,
            "description": "岗位当前状态不能编辑或技能冲突",
        },
    },
)
@require_workspace(Permission.CATALOG_EDIT)
async def update_job(
    job_id: str,
    payload: UpdateJobRequest,
    service: FromDishka[JobService],
) -> Any:
    """人工优化岗位信息，创建新版本。"""
    try:
        result = await service.update_job(
            job_id=job_id,
            definition=payload.definition,
            note=payload.note,
            note_provided="note" in payload.model_fields_set,
            change_reason=payload.change_reason,
            required_skills=(
                [s.model_dump() for s in payload.required_skills]
                if payload.required_skills is not None
                else None
            ),
            preferred_skills=(
                [s.model_dump() for s in payload.preferred_skills]
                if payload.preferred_skills is not None
                else None
            ),
            core_responsibilities=payload.core_responsibilities,
            application_scenarios=payload.application_scenarios,
        )
    except JobNotFoundError:
        return JSONResponse(
            status_code=status.HTTP_404_NOT_FOUND,
            content=api_error("JOB_NOT_FOUND", "岗位不存在"),
        )
    except SkillNotFoundError as error:
        return JSONResponse(
            status_code=status.HTTP_404_NOT_FOUND,
            content=api_error("SKILL_NOT_FOUND", str(error)),
        )
    except EvidenceNotFoundError as error:
        return JSONResponse(
            status_code=status.HTTP_404_NOT_FOUND,
            content=api_error("EVIDENCE_NOT_FOUND", str(error)),
        )
    except SkillConflictError as error:
        return JSONResponse(
            status_code=status.HTTP_409_CONFLICT,
            content=api_error("SKILL_CONFLICT", str(error)),
        )
    except JobConflictError as error:
        return JSONResponse(
            status_code=status.HTTP_409_CONFLICT,
            content=api_error("JOB_CONFLICT", str(error)),
        )

    data = JobMutationResult(
        job_id=result.job_id,
        job_number=result.job_number,
        note=result.note,
        status=result.status,
        version=result.version,
        change_log_id=result.change_log_id,
    )
    return api_success(data.model_dump(mode="json"))


__all__ = [
    "archive_job",
    "create_job",
    "get_job",
    "list_jobs",
    "router",
    "unarchive_job",
    "update_job",
]
