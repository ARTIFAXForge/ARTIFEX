"""岗位能力动态更新（既有岗位演化分析）API 路由。

三个接口：
- ``POST /jobs/{job_id}/evolution/analyze`` -> 200 同步分析结果
- ``GET  /jobs/{job_id}/evolution/latest``  -> 查询最新演化结果
- ``POST /jobs/{job_id}/evolution/{evolution_id}/approve`` -> 人工确认并应用新版本

工作区隔离由 ``require_workspace`` 鉴权 + 会话级 Workspace 作用域共同保证；处理器
错误使用统一错误 envelope；缺失资源、未就绪和审批冲突不伪装成成功响应。
"""

from __future__ import annotations

from dishka.integrations.fastapi import FromDishka
from fastapi import APIRouter, status
from fastapi.responses import JSONResponse

from artifex.api.access import AccessControlledRoute, require_workspace
from artifex.api.responses import api_error, api_success
from artifex.api.schemas.data_source import ErrorResponse
from artifex.api.schemas.evolution import (
    AnalyzeEvolutionRequest,
    ApproveEvolutionData,
    ApproveEvolutionRequest,
    ApproveEvolutionResponse,
    EvolutionChange,
    EvolutionData,
    EvolutionResponse,
    TimeWindow,
)
from artifex.evolution.errors import (
    JobEvolutionApprovalConflictError,
    JobEvolutionJobNotFoundError,
    JobEvolutionNotReadyError,
    JobEvolutionRunNotFoundError,
)
from artifex.evolution.service import JobEvolutionService
from artifex.identity.permissions import Permission

router = APIRouter(
    prefix="/jobs/{job_id}/evolution",
    tags=["evolution"],
    route_class=AccessControlledRoute,
)


def _evolution_data(
    *,
    run,
) -> EvolutionData:
    job_name = run.job_name
    changes = [
        EvolutionChange(
            change_id=change.change_id,
            change_type=change.change_type,
            skill_id=change.skill_id,
            skill_name=change.skill_name,
            confidence=float(change.confidence),
            summary=change.summary,
            evidence_ids=list(change.evidence_ids),
            source_posting_ids=list(change.source_posting_ids),
            early_count=change.early_count,
            recent_count=change.recent_count,
            early_share=float(change.early_share),
            recent_share=float(change.recent_share),
            z_score=float(change.z_score),
            decision=change.decision,
        )
        for change in run.changes
    ]
    return EvolutionData(
        evolution_id=run.evolution_id,
        job_id=run.job_id,
        job_name=job_name,
        base_job_version=run.base_job_version,
        analysis_version=run.analysis_version,
        baseline_window=TimeWindow(start=run.baseline_start, end=run.baseline_end),
        current_window=TimeWindow(start=run.current_start, end=run.current_end),
        baseline_posting_count=run.baseline_posting_count,
        current_posting_count=run.current_posting_count,
        skills_evaluated=run.skills_evaluated,
        change_count=run.change_count,
        readiness=run.readiness,
        changes=changes,
        status=run.status,
        applied_job_version=run.applied_job_version,
        reviewer=run.reviewer,
        review_note=run.review_note,
        created_at=run.created_at,
        approved_at=run.approved_at,
    )


@router.post(
    "/analyze",
    operation_id="analyzeJobEvolution",
    response_model=EvolutionResponse,
    responses={
        status.HTTP_400_BAD_REQUEST: {"model": ErrorResponse},
        status.HTTP_404_NOT_FOUND: {"model": ErrorResponse},
        status.HTTP_409_CONFLICT: {"model": ErrorResponse},
    },
)
@require_workspace(Permission.CATALOG_EDIT)
async def analyze_job_evolution(
    job_id: str,
    body: AnalyzeEvolutionRequest,
    service: FromDishka[JobEvolutionService],
) -> dict[str, object] | JSONResponse:
    """同步执行演化分析；统计输入不足时返回带诊断的 409。"""
    try:
        run = await service.analyze(
            job_id=job_id,
            baseline_window=body.baseline_window,
            current_window=body.current_window,
            source_ids=body.source_ids,
            min_confidence=body.min_confidence,
        )
    except JobEvolutionJobNotFoundError:
        return JSONResponse(
            status_code=status.HTTP_404_NOT_FOUND,
            content=api_error("JOB_NOT_FOUND", "岗位不存在"),
        )
    except JobEvolutionNotReadyError as error:
        return JSONResponse(
            status_code=status.HTTP_409_CONFLICT,
            content=api_error(
                "EVOLUTION_NOT_READY",
                "岗位演化数据尚未达到分析条件",
                [{"readiness": error.readiness.to_dict()}],
            ),
        )
    return api_success(_evolution_data(run=run).model_dump(mode="json"))


@router.get(
    "/latest",
    operation_id="getLatestJobEvolution",
    response_model=EvolutionResponse,
    responses={
        status.HTTP_400_BAD_REQUEST: {"model": ErrorResponse},
        status.HTTP_404_NOT_FOUND: {"model": ErrorResponse},
    },
)
@require_workspace(Permission.CATALOG_READ)
async def get_latest_job_evolution(
    job_id: str,
    service: FromDishka[JobEvolutionService],
) -> dict[str, object] | JSONResponse:
    """查询最新结果；岗位或运行不存在均返回可区分的 404。"""
    try:
        run = await service.get_latest(job_id=job_id)
    except JobEvolutionJobNotFoundError:
        return JSONResponse(
            status_code=status.HTTP_404_NOT_FOUND,
            content=api_error("JOB_NOT_FOUND", "岗位不存在"),
        )
    except JobEvolutionRunNotFoundError:
        return JSONResponse(
            status_code=status.HTTP_404_NOT_FOUND,
            content=api_error("EVOLUTION_NOT_FOUND", "岗位尚无演化分析结果"),
        )
    return api_success(_evolution_data(run=run).model_dump(mode="json"))


@router.post(
    "/{evolution_id}/approve",
    operation_id="approveJobEvolution",
    response_model=ApproveEvolutionResponse,
    responses={
        status.HTTP_400_BAD_REQUEST: {"model": ErrorResponse},
        status.HTTP_404_NOT_FOUND: {"model": ErrorResponse},
        status.HTTP_409_CONFLICT: {"model": ErrorResponse},
    },
)
@require_workspace(Permission.CATALOG_EDIT)
async def approve_job_evolution(
    job_id: str,
    evolution_id: str,
    body: ApproveEvolutionRequest,
    service: FromDishka[JobEvolutionService],
) -> dict[str, object] | JSONResponse:
    """人工确认演化结果：更新通过/拒绝的变化并应用新岗位版本（200）。"""
    try:
        result = await service.approve(
            job_id=job_id,
            evolution_id=evolution_id,
            reviewer=body.reviewer,
            approved_change_ids=body.approved_change_ids,
            rejected_change_ids=body.rejected_change_ids,
            review_note=body.review_note,
        )
    except (JobEvolutionJobNotFoundError, JobEvolutionRunNotFoundError):
        return JSONResponse(
            status_code=status.HTTP_404_NOT_FOUND,
            content=api_error("EVOLUTION_NOT_FOUND", "岗位演化运行不存在"),
        )
    except JobEvolutionApprovalConflictError as error:
        return JSONResponse(
            status_code=status.HTTP_409_CONFLICT,
            content=api_error("EVOLUTION_APPROVAL_CONFLICT", str(error)),
        )
    data = ApproveEvolutionData(
        evolution_id=evolution_id,
        status=result.status,
        applied_job_version=result.applied_job_version,
        idempotent_replay=result.idempotent_replay,
    )
    return api_success(data.model_dump(mode="json"))


__all__ = ["router"]
