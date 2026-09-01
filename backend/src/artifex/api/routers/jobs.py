from dataclasses import asdict
from typing import Any

from dishka.integrations.fastapi import FromDishka
from fastapi import APIRouter, Query, Request, status
from fastapi.responses import JSONResponse

from artifex.api.access import AccessControlledRoute, require_workspace
from artifex.api.responses import api_error, api_success
from artifex.api.schemas.common import BoundedQueryText
from artifex.api.schemas.archive import (
    ArchiveData,
    ArchiveResponse,
    UnarchiveData,
    UnarchiveResponse,
)
from artifex.api.schemas.data_source import ErrorResponse, ImportTaskItemQualityScores
from artifex.api.schemas.field import FieldCode
from artifex.api.schemas.evidence_quality import (
    EvidenceQualityReport,
    EvidenceQualityResponse,
)
from artifex.api.schemas.job import (
    CreateJobRequest,
    JobDetail,
    JobDetailResponse,
    GeneratedJobQualityScores,
    JobListResponse,
    JobMutationResponse,
    JobMutationResult,
    JobNoteMutationResponse,
    JobNoteMutationResult,
    JobPage,
    JobSkill,
    JobSource,
    JobSummary,
    UpdateJobRequest,
)
from artifex.api.schemas.job_quality import (
    JobQualityDimensionKey,
    JobQualityReasons,
    JobQualityReasonsResponse,
)
from artifex.models.enums import JobLevel, ReviewStatus
from artifex.identity.permissions import Permission
from artifex.ontology.extraction_revision import (
    ExtractionNotFoundError,
    ExtractionRevisionConflictError,
    ExtractionRevisionIdempotencyConflictError,
    ExtractionRevisionService,
    ExtractionValidationError,
)
from artifex.ontology.job_service import (
    EvidenceNotFoundError,
    JobConflictError,
    JobFieldNotFoundError,
    JobNotFoundError,
    JobService,
    JobTransitionError,
    JobValidationError,
    SkillConflictError,
    SkillNotFoundError,
)
from artifex.ontology.evidence_quality import build_server_evidence_quality_report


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
    keyword: BoundedQueryText | None = Query(default=None),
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
                published_at=item.published_at,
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
            "description": "请求引用的职业领域、技能或证据不存在或不可用",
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
    extraction_service: FromDishka[ExtractionRevisionService],
    request: Request,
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
            confidence=(
                payload.extraction.overall_confidence
                if payload.extraction is not None
                else None
            ),
        )
    except SkillNotFoundError as error:
        return JSONResponse(
            status_code=status.HTTP_404_NOT_FOUND,
            content=api_error("SKILL_NOT_FOUND", str(error)),
        )
    except JobFieldNotFoundError as error:
        return JSONResponse(
            status_code=status.HTTP_404_NOT_FOUND,
            content=api_error("FIELD_NOT_FOUND", str(error)),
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
    except JobValidationError as error:
        return JSONResponse(
            status_code=status.HTTP_400_BAD_REQUEST,
            content=api_error("JOB_VALIDATION_FAILED", str(error)),
        )

    version = result.version
    if payload.extraction is not None:
        if extraction_service is None or request is None:
            raise RuntimeError("创建岗位所需的结构化版本服务不可用")
        try:
            detail = await service.get_detail(result.job_id)
            await extraction_service.create_human_revision(
                job_id=result.job_id,
                payload=payload.extraction.model_dump(mode="json"),
                expected_revision_no=0,
                idempotency_key=(
                    request.headers.get("Idempotency-Key")
                    or f"job-create:{result.job_id}"
                ),
                change_reason="初始岗位信息",
                actor_id=request.state.principal.actor_id,
                job_version_id=detail.job_version_id,
            )
            version = detail.version
        except ExtractionNotFoundError as error:
            return JSONResponse(
                status_code=status.HTTP_404_NOT_FOUND,
                content=api_error("EXTRACTION_NOT_FOUND", str(error)),
            )
        except ExtractionValidationError as error:
            return JSONResponse(
                status_code=status.HTTP_400_BAD_REQUEST,
                content=api_error("EXTRACTION_VALIDATION_FAILED", str(error)),
            )
        except (
            ExtractionRevisionConflictError,
            ExtractionRevisionIdempotencyConflictError,
        ) as error:
            return JSONResponse(
                status_code=status.HTTP_409_CONFLICT,
                content=api_error("EXTRACTION_REVISION_CONFLICT", str(error)),
            )

    data = JobMutationResult(
        job_id=result.job_id,
        job_number=result.job_number,
        note=result.note,
        status=result.status,
        version=version,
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
        field_name=result.field_name,
        level=result.level,
        status=result.status,
        version=result.version,
        definition=result.definition,
        confidence=result.confidence,
        review_status=result.review_status,
        change_reason=result.change_reason,
        core_responsibilities=result.core_responsibilities,
        application_scenarios=result.application_scenarios,
        sources=[JobSource.model_validate(source) for source in result.sources],
        required_skills=[
            JobSkill(
                skill_id=s.skill_id,
                skill_name=s.skill_name,
                category=s.category,
                category_name=s.category_name,
                weight=s.weight,
                confidence=s.confidence,
                evidence_ids=s.evidence_ids,
                ecosystem_evidence_ids=s.ecosystem_evidence_ids,
                ecosystem_skill_candidate_ids=s.ecosystem_skill_candidate_ids,
            )
            for s in result.required_skills
        ],
        preferred_skills=[
            JobSkill(
                skill_id=s.skill_id,
                skill_name=s.skill_name,
                category=s.category,
                category_name=s.category_name,
                weight=s.weight,
                confidence=s.confidence,
                evidence_ids=s.evidence_ids,
                ecosystem_evidence_ids=s.ecosystem_evidence_ids,
                ecosystem_skill_candidate_ids=s.ecosystem_skill_candidate_ids,
            )
            for s in result.preferred_skills
        ],
        created_at=result.created_at,
        published_at=result.published_at,
        updated_at=result.updated_at,
        quality_scores=(
            ImportTaskItemQualityScores.model_validate(
                result.quality_scores,
                from_attributes=True,
            )
            if result.quality_scores is not None
            else None
        ),
        generated_quality=(
            GeneratedJobQualityScores.model_validate(
                result.generated_quality,
                from_attributes=True,
            )
            if result.generated_quality is not None
            else None
        ),
    )
    return api_success(data.model_dump(mode="json"))


@router.get(
    "/{job_id}/evidence-quality",
    operation_id="getJobEvidenceQuality",
    response_model=EvidenceQualityResponse,
    responses={
        status.HTTP_404_NOT_FOUND: {
            "model": ErrorResponse,
            "description": "岗位不存在",
        },
    },
)
@require_workspace(Permission.CATALOG_READ)
async def get_job_evidence_quality(
    job_id: str,
    service: FromDishka[JobService],
    extraction_service: FromDishka[ExtractionRevisionService],
) -> Any:
    """返回服务端持有的岗位抽取证据审计，不把缺失台账解释成低风险。"""

    try:
        job = await service.get_detail(job_id)
    except JobNotFoundError:
        return JSONResponse(
            status_code=status.HTTP_404_NOT_FOUND,
            content=api_error("JOB_NOT_FOUND", "岗位不存在"),
        )

    try:
        claims = await extraction_service.get_current_evidence_claims(job_id)
    except ExtractionNotFoundError:
        claims = []

    data = EvidenceQualityReport.model_validate(
        build_server_evidence_quality_report(job, claims),
        from_attributes=True,
    )
    return api_success(data.model_dump(mode="json"))


@router.get(
    "/{job_id}/quality-reasons",
    operation_id="getJobQualityReasons",
    response_model=JobQualityReasonsResponse,
    responses={
        **validation_error_response,
        status.HTTP_404_NOT_FOUND: {
            "model": ErrorResponse,
            "description": "岗位不存在",
        },
    },
)
@require_workspace(Permission.CATALOG_READ)
async def get_job_quality_reasons(
    job_id: str,
    service: FromDishka[JobService],
    dimension: JobQualityDimensionKey | None = Query(default=None),
    limit: int = Query(default=10, ge=1, le=20),
    offset: int = Query(default=0, ge=0, le=1000),
    include_evidence: bool = Query(default=False),
) -> Any:
    """按需读取 JD 质量评分原因；证据原文只在显式请求时返回。"""
    try:
        result = await service.get_quality_reasons(
            job_id,
            dimension=dimension,
            limit=limit,
            offset=offset,
            include_evidence=include_evidence,
        )
    except JobNotFoundError:
        return JSONResponse(
            status_code=status.HTTP_404_NOT_FOUND,
            content=api_error("JOB_NOT_FOUND", "岗位不存在"),
        )
    except ValueError as error:
        return JSONResponse(
            status_code=status.HTTP_400_BAD_REQUEST,
            content=api_error("QUALITY_REASON_INVALID", str(error)),
        )

    data = JobQualityReasons.model_validate(asdict(result))
    return api_success(data.model_dump(mode="json"))


@router.patch(
    "/{job_id}",
    operation_id="updateJob",
    response_model=JobNoteMutationResponse,
    responses={
        **validation_error_response,
        status.HTTP_404_NOT_FOUND: {
            "model": ErrorResponse,
            "description": "岗位不存在",
        },
        status.HTTP_409_CONFLICT: {
            "model": ErrorResponse,
            "description": "岗位当前状态不能编辑",
        },
    },
)
@require_workspace(Permission.CATALOG_EDIT)
async def update_job(
    job_id: str,
    payload: UpdateJobRequest,
    service: FromDishka[JobService],
) -> Any:
    """更新岗位备注；岗位结构化内容由 extraction API 负责。"""
    try:
        result = await service.update_note(
            job_id=job_id,
            note=payload.note,
        )
    except JobNotFoundError:
        return JSONResponse(
            status_code=status.HTTP_404_NOT_FOUND,
            content=api_error("JOB_NOT_FOUND", "岗位不存在"),
        )
    except JobConflictError as error:
        return JSONResponse(
            status_code=status.HTTP_409_CONFLICT,
            content=api_error("JOB_CONFLICT", str(error)),
        )
    except JobValidationError as error:
        return JSONResponse(
            status_code=status.HTTP_400_BAD_REQUEST,
            content=api_error("JOB_VALIDATION_FAILED", str(error)),
        )

    data = JobNoteMutationResult(
        job_id=result.job_id,
        job_number=result.job_number,
        note=result.note,
    )
    return api_success(data.model_dump(mode="json"))


__all__ = [
    "archive_job",
    "create_job",
    "get_job",
    "get_job_evidence_quality",
    "get_job_quality_reasons",
    "list_jobs",
    "router",
    "unarchive_job",
    "update_job",
]
