"""岗位能力动态更新（既有岗位演化分析）API 路由。

与静态契约严格对齐的三个接口：
- ``POST /jobs/{job_id}/evolution/analyze`` -> 202 任务已接受
- ``GET  /jobs/{job_id}/evolution/latest``  -> 查询最新演化结果
- ``POST /jobs/{job_id}/evolution/{evolution_id}/approve`` -> 人工确认并应用新版本

工作区隔离由 ``require_workspace`` 鉴权 + 会话级 Workspace 作用域共同保证；处理器
按契约只返回成功状态码，缺失状态通过 payload 中的字段表达。
"""

from __future__ import annotations

from dishka.integrations.fastapi import FromDishka
from fastapi import APIRouter, status

from artifex.api.access import AccessControlledRoute, require_workspace
from artifex.api.responses import api_success
from artifex.api.schemas.evolution import (
    AnalyzeEvolutionRequest,
    ApproveEvolutionData,
    ApproveEvolutionRequest,
    ApproveEvolutionResponse,
    EvolutionChange,
    EvolutionData,
    EvolutionResponse,
    TaskAcceptedData,
    TaskAcceptedResponse,
    TimeWindow,
)
from artifex.evolution.service import JobEvolutionService
from artifex.identity.permissions import Permission

router = APIRouter(
    prefix="/jobs/{job_id}/evolution",
    tags=["evolution"],
    route_class=AccessControlledRoute,
)


def _task_response(task_id: str, task_status: str) -> dict[str, object]:
    data = TaskAcceptedData(task_id=task_id, status=task_status)
    return api_success(data.model_dump(mode="json"))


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
        )
        for change in run.changes
    ]
    return EvolutionData(
        evolution_id=run.evolution_id,
        job_id=run.job_id,
        job_name=job_name,
        baseline_window=TimeWindow(start=run.baseline_start, end=run.baseline_end),
        current_window=TimeWindow(start=run.current_start, end=run.current_end),
        changes=changes,
        status=run.status,
    )


@router.post(
    "/analyze",
    operation_id="analyzeJobEvolution",
    status_code=status.HTTP_202_ACCEPTED,
    response_model=TaskAcceptedResponse,
)
@require_workspace(Permission.CATALOG_EDIT)
async def analyze_job_evolution(
    job_id: str,
    body: AnalyzeEvolutionRequest,
    service: FromDishka[JobEvolutionService],
) -> dict[str, object]:
    """触发一轮既有岗位能力演化分析，返回一个异步任务 id（202）。"""
    task = await service.analyze(
        job_id=job_id,
        baseline_window=body.baseline_window,
        current_window=body.current_window,
        source_ids=body.source_ids,
        min_confidence=body.min_confidence,
    )
    if task is None:
        return _task_response(f"evol_pending_{job_id}", "failed")
    return _task_response(task.evolution_id, "succeeded")


@router.get(
    "/latest",
    operation_id="getLatestJobEvolution",
    response_model=EvolutionResponse,
)
@require_workspace(Permission.CATALOG_READ)
async def get_latest_job_evolution(
    job_id: str,
    service: FromDishka[JobEvolutionService],
) -> dict[str, object]:
    """查询该岗位最新一版演化结果；尚未分析时返回一个空结果（200）。"""
    run = await service.get_latest(job_id=job_id)
    if run is None:
        data = EvolutionData(job_id=job_id, job_name=job_id)
    else:
        data = _evolution_data(run=run)
    return api_success(data.model_dump(mode="json"))


@router.post(
    "/{evolution_id}/approve",
    operation_id="approveJobEvolution",
    response_model=ApproveEvolutionResponse,
)
@require_workspace(Permission.CATALOG_EDIT)
async def approve_job_evolution(
    job_id: str,
    evolution_id: str,
    body: ApproveEvolutionRequest,
    service: FromDishka[JobEvolutionService],
) -> dict[str, object]:
    """人工确认演化结果：更新通过/拒绝的变化并应用新岗位版本（200）。"""
    version = await service.approve(
        job_id=job_id,
        evolution_id=evolution_id,
        reviewer=body.reviewer,
        approved_change_ids=body.approved_change_ids,
        rejected_change_ids=body.rejected_change_ids,
        review_note=body.review_note,
    )
    data = ApproveEvolutionData(
        evolution_id=evolution_id,
        status="approved" if version is not None else "rejected",
        applied_job_version=version or 0,
    )
    return api_success(data.model_dump(mode="json"))


__all__ = ["router"]