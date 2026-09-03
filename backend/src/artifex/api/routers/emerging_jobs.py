"""新兴岗位发现 API 路由。

工作区隔离由 ``require_workspace`` 鉴权 + 会话级 Workspace 作用域共同保证；
服务方法不显式接收 workspace_id。
"""

from __future__ import annotations

from dataclasses import asdict
from typing import Annotated

from dishka.integrations.fastapi import FromDishka
from fastapi import APIRouter, Header, Query, status
from fastapi.responses import JSONResponse

from artifex.api.access import AccessControlledRoute, require_workspace
from artifex.api.responses import api_error, api_success
from artifex.api.schemas.data_source import ErrorResponse
from artifex.api.schemas.emerging_job import (
    EmergingRoleAnalyzeData,
    EmergingRoleAnalyzeRequest,
    EmergingRoleAnalyzeResponse,
    EmergingRoleCandidateDetail,
    EmergingRoleCandidateEditRequest,
    EmergingRoleCandidateEditResponse,
    EmergingRoleCandidateSummary,
    EmergingRoleDetailResponse,
    EmergingRoleGenerateData,
    EmergingRoleGenerateRequest,
    EmergingRoleGenerateResponse,
    EmergingRoleListResponse,
    EmergingRoleMember,
    EmergingRolePage,
    EmergingRoleSkill,
)
from artifex.core.middleware import request_id_var
from artifex.discovery.job_generator import (
    DirectedJobGenerationService,
    JobGenerationConflictError,
    JobGenerationEvidenceInsufficientError,
    JobGenerationLLMUnavailableError,
)
from artifex.discovery.service import CandidateDetailView, EmergingRoleService
from artifex.identity.permissions import Permission
from artifex.ontology.extraction_revision import (
    ExtractionRevisionConflictError,
    ExtractionRevisionIdempotencyConflictError,
    ExtractionValidationError,
)
from artifex.ontology.job_service import (
    EvidenceNotFoundError,
    JobConflictError,
    JobFieldNotFoundError,
    SkillNotFoundError,
)


router = APIRouter(
    prefix="/emerging-jobs",
    tags=["emerging-jobs"],
    route_class=AccessControlledRoute,
)

validation_error_response = {
    status.HTTP_400_BAD_REQUEST: {
        "model": ErrorResponse,
        "description": "请求参数不合法",
    }
}
not_found_error_response = {
    status.HTTP_404_NOT_FOUND: {
        "model": ErrorResponse,
        "description": "新兴岗位候选不存在",
    }
}


@router.post(
    "/generate",
    operation_id="generateAndPublishEmergingRole",
    status_code=status.HTTP_201_CREATED,
    response_model=EmergingRoleGenerateResponse,
    responses={
        **validation_error_response,
        status.HTTP_409_CONFLICT: {
            "model": ErrorResponse,
            "description": "参考岗位证据不足、岗位已存在或生成请求发生冲突",
        },
        status.HTTP_503_SERVICE_UNAVAILABLE: {
            "model": ErrorResponse,
            "description": "LLM 不可用或输出未通过真实技能与证据校验",
        },
    },
)
@require_workspace(Permission.CATALOG_EDIT)
async def generate_emerging_role(
    body: EmergingRoleGenerateRequest,
    service: FromDishka[DirectedJobGenerationService],
    idempotency_key: Annotated[
        str,
        Header(alias="Idempotency-Key", min_length=1, max_length=180),
    ],
) -> dict[str, object] | JSONResponse:
    try:
        result = await service.generate_and_publish(
            direction=body.direction,
            field=body.field,
            level=body.level,
            allow_web_search=body.allow_web_search,
            idempotency_key=idempotency_key,
            request_id=request_id_var.get() or None,
        )
    except JobGenerationEvidenceInsufficientError as error:
        return JSONResponse(
            status_code=status.HTTP_409_CONFLICT,
            content=api_error("JOB_GENERATION_EVIDENCE_INSUFFICIENT", str(error)),
        )
    except JobGenerationLLMUnavailableError as error:
        return JSONResponse(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            content=api_error("JOB_GENERATION_LLM_UNAVAILABLE", str(error)),
        )
    except (
        JobGenerationConflictError,
        JobConflictError,
        ExtractionRevisionConflictError,
        ExtractionRevisionIdempotencyConflictError,
    ) as error:
        return JSONResponse(
            status_code=status.HTTP_409_CONFLICT,
            content=api_error("JOB_GENERATION_CONFLICT", str(error)),
        )
    except (
        JobFieldNotFoundError,
        SkillNotFoundError,
        EvidenceNotFoundError,
        ExtractionValidationError,
    ) as error:
        return JSONResponse(
            status_code=status.HTTP_400_BAD_REQUEST,
            content=api_error("JOB_GENERATION_INVALID_EVIDENCE", str(error)),
        )
    data = EmergingRoleGenerateData.model_validate(asdict(result))
    return api_success(data.model_dump(mode="json"))


@router.post(
    "/analyze",
    operation_id="analyzeEmergingRoles",
    response_model=EmergingRoleAnalyzeResponse,
    responses=validation_error_response,
)
@require_workspace(Permission.CATALOG_EDIT)
async def analyze_emerging_roles(
    service: FromDishka[EmergingRoleService],
    body: EmergingRoleAnalyzeRequest,
) -> dict[str, object]:
    """对当前工作区已发布岗位执行一轮新兴岗位发现分析。"""
    run = await service.analyze(
        novelty_threshold=body.novelty_threshold,
        min_cluster_members=body.min_cluster_members,
    )
    data = EmergingRoleAnalyzeData(
        discovery_run_id=run.discovery_run_id,
        analysis_version=run.analysis_version,
        novelty_threshold=run.novelty_threshold,
        min_cluster_members=run.min_cluster_members,
        listed_count=run.listed_count,
        novel_count=run.novel_count,
        cluster_count=run.cluster_count,
        candidate_count=run.candidate_count,
    )
    return api_success(data.model_dump(mode="json"))


@router.get(
    "/candidates",
    operation_id="listEmergingRoleCandidates",
    response_model=EmergingRoleListResponse,
    responses=validation_error_response,
)
@require_workspace(Permission.CATALOG_READ)
async def list_emerging_role_candidates(
    service: FromDishka[EmergingRoleService],
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=20, ge=1, le=100),
) -> dict[str, object]:
    """分页查询本工作区的新兴岗位候选。"""
    result = await service.list_candidates(
        page=page,
        page_size=page_size,
    )
    data = EmergingRolePage(
        items=[
            EmergingRoleCandidateSummary(
                candidate_id=item.candidate_id,
                discovery_run_id=item.discovery_run_id,
                name=item.name,
                field_hint=item.field_hint,
                summary=item.summary,
                novelty=item.novelty,
                coherence=item.coherence,
                member_count=item.member_count,
                status=item.status,
                growing_share=item.growing_share,
                dynamic_evaluated_skills=item.dynamic_evaluated_skills,
                dynamic_sample_available=item.dynamic_sample_available,
            )
            for item in result.items
        ],
        page=result.page,
        page_size=result.page_size,
        total=result.total,
        has_next=result.has_next,
    )
    return api_success(data.model_dump(mode="json"))


@router.get(
    "/candidates/{candidate_id}",
    operation_id="getEmergingRoleCandidate",
    response_model=EmergingRoleDetailResponse,
    responses={
        **validation_error_response,
        **not_found_error_response,
    },
)
@require_workspace(Permission.CATALOG_READ)
async def get_emerging_role_candidate(
    candidate_id: str,
    service: FromDishka[EmergingRoleService],
) -> dict[str, object] | JSONResponse:
    """查询单个新兴岗位候选的完整信息（成员与技能画像）。"""
    item: CandidateDetailView | None = await service.get_candidate(candidate_id)
    if item is None:
        return JSONResponse(
            status_code=status.HTTP_404_NOT_FOUND,
            content=api_error(
                "EMERGING_ROLE_NOT_FOUND",
                "新兴岗位候选不存在",
            ),
        )
    return api_success(_candidate_detail_schema(item).model_dump(mode="json"))


@router.patch(
    "/candidates/{candidate_id}",
    operation_id="updateEmergingRoleCandidate",
    response_model=EmergingRoleCandidateEditResponse,
    responses={
        **validation_error_response,
        **not_found_error_response,
    },
)
@require_workspace(Permission.CATALOG_EDIT)
async def update_emerging_role_candidate(
    candidate_id: str,
    body: EmergingRoleCandidateEditRequest,
    service: FromDishka[EmergingRoleService],
) -> dict[str, object] | JSONResponse:
    """编辑既有新兴岗位候选的名称、摘要或状态（部分更新）。"""
    item: CandidateDetailView | None = await service.update_candidate(
        candidate_id,
        name=body.name,
        summary=body.summary,
        status=body.status,
    )
    if item is None:
        return JSONResponse(
            status_code=status.HTTP_404_NOT_FOUND,
            content=api_error(
                "EMERGING_ROLE_NOT_FOUND",
                "新兴岗位候选不存在",
            ),
        )
    return api_success(_candidate_detail_schema(item).model_dump(mode="json"))


def _candidate_detail_schema(item: CandidateDetailView) -> EmergingRoleCandidateDetail:
    """把服务层候选明细映射为响应模型（供 GET 与 PATCH 复用）。"""
    return EmergingRoleCandidateDetail(
        candidate_id=item.candidate_id,
        discovery_run_id=item.discovery_run_id,
        name=item.name,
        field_hint=item.field_hint,
        summary=item.summary,
        novelty=item.novelty,
        coherence=item.coherence,
        member_count=item.member_count,
        status=item.status,
        growing_share=item.growing_share,
        dynamic_evaluated_skills=item.dynamic_evaluated_skills,
        dynamic_sample_available=item.dynamic_sample_available,
        core_responsibilities=list(item.core_responsibilities),
        application_scenarios=list(item.application_scenarios),
        members=[
            EmergingRoleMember(
                job_id=member.job_id,
                name=member.name,
                field=member.field,
                novelty=member.novelty,
                weight=member.weight,
            )
            for member in item.members
        ],
        skills=[
            EmergingRoleSkill(
                skill_id=skill.skill_id,
                name=skill.name,
                requirement_type=skill.requirement_type,
                weight=skill.weight,
                member_count=skill.member_count,
            )
            for skill in item.skills
        ],
    )


__all__ = ["router"]
