"""Role-capability evolution API.

Approval publishes an immutable capability profile.  It does not apply a new
JobVersion and therefore cannot contaminate raw Skill extraction.
"""

from __future__ import annotations

from dataclasses import asdict
from typing import Annotated

from dishka.integrations.fastapi import FromDishka
from fastapi import APIRouter, Header, status
from fastapi.responses import JSONResponse

from artifex.api.access import AccessControlledRoute, require_workspace
from artifex.api.responses import api_error, api_success
from artifex.api.schemas.data_source import ErrorResponse
from artifex.api.schemas.evolution import (
    AnalyzeEvolutionRequest,
    ApproveEvolutionData,
    ApproveEvolutionRequest,
    ApproveEvolutionResponse,
    CapabilityCandidate,
    CapabilityProfileData,
    CapabilityProfileItem,
    CapabilityProfileResponse,
    CapabilitySupplementData,
    CapabilitySupplementResponse,
    CapabilityWebRetrievalData,
    EvolutionData,
    EvolutionEventData,
    EvolutionResponse,
    JobOptimizationData,
    JobOptimizationResponse,
    OptimizeJobRequest,
    TaskAcceptedData,
    TaskAcceptedResponse,
    TimeWindow,
)
from artifex.evolution.errors import (
    JobEvolutionApprovalConflictError,
    JobEvolutionAnalysisConflictError,
    JobEvolutionJobNotFoundError,
    JobEvolutionNotReadyError,
    JobEvolutionRunNotFoundError,
    JobEvolutionSemanticReviewUnavailableError,
    JobOptimizationLLMUnavailableError,
    JobOptimizationNoRelevantTrendsError,
    JobOptimizationNotFoundError,
)
from artifex.evolution.job_optimizer import JobOptimizationService
from artifex.evolution.service import JobEvolutionService
from artifex.evolution.service_types import (
    CapabilityProfileRecord,
    CapabilityRunRecord,
    CapabilitySupplementRecord,
)
from artifex.identity.permissions import Permission
from artifex.core.middleware import request_id_var
from artifex.ontology.extraction_revision import (
    ExtractionRevisionConflictError,
    ExtractionRevisionIdempotencyConflictError,
    ExtractionSourceChangedError,
    ExtractionValidationError,
)


router = APIRouter(
    prefix="/jobs/{job_id}/evolution",
    tags=["evolution"],
    route_class=AccessControlledRoute,
)


def _task_response(task_id: str, task_status: str) -> dict[str, object]:
    data = TaskAcceptedData(task_id=task_id, status=task_status)
    return api_success(data.model_dump(mode="json"))


@router.post(
    "/optimize",
    operation_id="optimizeAndPublishJob",
    response_model=JobOptimizationResponse,
    responses={
        status.HTTP_400_BAD_REQUEST: {"model": ErrorResponse},
        status.HTTP_404_NOT_FOUND: {"model": ErrorResponse},
        status.HTTP_409_CONFLICT: {"model": ErrorResponse},
        status.HTTP_503_SERVICE_UNAVAILABLE: {"model": ErrorResponse},
    },
)
@require_workspace(Permission.CATALOG_EDIT)
async def optimize_job(
    job_id: str,
    body: OptimizeJobRequest,
    service: FromDishka[JobOptimizationService],
    idempotency_key: Annotated[
        str,
        Header(alias="Idempotency-Key", min_length=1, max_length=200),
    ],
) -> dict[str, object] | JSONResponse:
    """Use the configured LLM and directly publish one immutable JobVersion."""

    try:
        result = await service.optimize_and_publish(
            job_id=job_id,
            idempotency_key=idempotency_key,
            request_id=request_id_var.get() or None,
        )
    except JobOptimizationNotFoundError:
        return JSONResponse(
            status_code=status.HTTP_404_NOT_FOUND,
            content=api_error("JOB_NOT_FOUND", "岗位不存在"),
        )
    except JobOptimizationLLMUnavailableError as error:
        return JSONResponse(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            content=api_error("JOB_OPTIMIZATION_LLM_UNAVAILABLE", str(error)),
        )
    except (
        ExtractionRevisionConflictError,
        ExtractionRevisionIdempotencyConflictError,
        ExtractionSourceChangedError,
    ) as error:
        return JSONResponse(
            status_code=status.HTTP_409_CONFLICT,
            content=api_error("JOB_OPTIMIZATION_CONFLICT", str(error)),
        )
    except (ExtractionValidationError, JobOptimizationNoRelevantTrendsError) as error:
        return JSONResponse(
            status_code=status.HTTP_400_BAD_REQUEST,
            content=api_error("JOB_OPTIMIZATION_INVALID", str(error)),
        )
    data = JobOptimizationData.model_validate(
        {
            **asdict(result),
            "status": "published" if result.changed else "unchanged",
            "human_review_required": False,
        }
    )
    return api_success(data.model_dump(mode="json"))


def _evolution_data(run: CapabilityRunRecord) -> EvolutionData:
    return EvolutionData(
        evolution_id=run.evolution_id,
        job_id=run.job_id,
        job_name=run.job_name,
        baseline_window=TimeWindow(start=run.baseline_start, end=run.baseline_end),
        current_window=TimeWindow(start=run.current_start, end=run.current_end),
        analysis_version=run.analysis_version,
        profile_hash=run.profile_hash,
        ready=run.ready,
        diagnostics=run.diagnostics,
        events=[EvolutionEventData.model_validate(item) for item in run.events],
        candidates=[
            CapabilityCandidate(
                candidate_id=item.candidate_id,
                item_type=item.item_type,  # type: ignore[arg-type]
                item_id=item.item_id,
                name=item.name,
                requirement_level=item.requirement_level,  # type: ignore[arg-type]
                trend_state=item.trend_state,  # type: ignore[arg-type]
                scope=item.scope,  # type: ignore[arg-type]
                confidence=item.confidence,
                publishable=item.publishable,
                decision=item.decision,  # type: ignore[arg-type]
                details=item.payload,
            )
            for item in run.candidates
        ],
        applied_profile_version_id=run.applied_profile_version_id,
        status=run.status,
    )


def _profile_data(
    *, job_id: str, profile: CapabilityProfileRecord | None
) -> CapabilityProfileData:
    if profile is None:
        return CapabilityProfileData(job_id=job_id)
    return CapabilityProfileData(
        job_id=profile.job_id,
        profile_version_id=profile.profile_version_id,
        version=profile.version,
        profile_hash=profile.profile_hash,
        algorithm_version=profile.algorithm_version,
        source_evolution_id=profile.source_evolution_id,
        previous_profile_version_id=profile.previous_profile_version_id,
        published_by=profile.published_by,
        publish_note=profile.publish_note,
        published_at=profile.published_at,
        items=[
            CapabilityProfileItem(
                item_type=item.item_type,  # type: ignore[arg-type]
                item_id=item.item_id,
                name=item.name,
                requirement_level=item.requirement_level,  # type: ignore[arg-type]
                trend_state=item.trend_state,  # type: ignore[arg-type]
                scope=item.scope,  # type: ignore[arg-type]
                confidence=item.confidence,
                details=item.payload,
            )
            for item in profile.items
        ],
    )


def _supplement_data(
    supplement: CapabilitySupplementRecord,
) -> CapabilitySupplementData:
    return CapabilitySupplementData(
        supplement_run_id=supplement.supplement_run_id,
        source_evolution_id=supplement.source_evolution_id,
        result_evolution_id=supplement.result_evolution_id,
        job_id=supplement.job_id,
        job_name=supplement.job_name,
        role_field=supplement.role_field,
        role_level=supplement.role_level,
        baseline_window=TimeWindow(
            start=supplement.baseline_start,
            end=supplement.baseline_end,
        ),
        current_window=TimeWindow(
            start=supplement.current_start,
            end=supplement.current_end,
        ),
        min_confidence=supplement.min_confidence,
        target_cohort=supplement.target_cohort,
        status=supplement.status,
        trigger_reason_codes=list(supplement.trigger_reason_codes),
        trigger_diagnostics=supplement.trigger_diagnostics,
        search_log=list(supplement.search_log),
        result_ready=supplement.result_ready,
        error_code=supplement.error_code,
        error_message=supplement.error_message,
        attempt_count=supplement.attempt_count,
        failure_count=supplement.failure_count,
        started_at=supplement.started_at,
        finished_at=supplement.finished_at,
        created_at=supplement.created_at,
        updated_at=supplement.updated_at,
        retrievals=[
            CapabilityWebRetrievalData.model_validate(item, from_attributes=True)
            for item in supplement.retrievals
        ],
    )


@router.post(
    "/analyze",
    operation_id="analyzeJobEvolution",
    status_code=status.HTTP_202_ACCEPTED,
    response_model=TaskAcceptedResponse,
    responses={
        status.HTTP_400_BAD_REQUEST: {"model": ErrorResponse},
        status.HTTP_404_NOT_FOUND: {"model": ErrorResponse},
        status.HTTP_409_CONFLICT: {"model": ErrorResponse},
        status.HTTP_503_SERVICE_UNAVAILABLE: {"model": ErrorResponse},
    },
)
@require_workspace(Permission.CATALOG_EDIT)
async def analyze_job_evolution(
    job_id: str,
    body: AnalyzeEvolutionRequest,
    service: FromDishka[JobEvolutionService],
) -> dict[str, object] | JSONResponse:
    try:
        task = await service.analyze(
            job_id=job_id,
            baseline_window=body.baseline_window,
            current_window=body.current_window,
            source_ids=body.source_ids,
            min_confidence=body.min_confidence,
        )
    except ValueError as error:
        return JSONResponse(
            status_code=status.HTTP_400_BAD_REQUEST,
            content=api_error("EVOLUTION_INVALID_REQUEST", str(error)),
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
    except JobEvolutionAnalysisConflictError as error:
        return JSONResponse(
            status_code=status.HTTP_409_CONFLICT,
            content=api_error("EVOLUTION_INPUT_CHANGED", str(error)),
        )
    except JobEvolutionSemanticReviewUnavailableError as error:
        return JSONResponse(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            content=api_error("EVOLUTION_SEMANTIC_REVIEW_UNAVAILABLE", str(error)),
        )
    if task is None:
        return JSONResponse(
            status_code=status.HTTP_404_NOT_FOUND,
            content=api_error("JOB_NOT_FOUND", "岗位不存在"),
        )
    return _task_response(task.task_id, task.status)


@router.get(
    "/supplements/{supplement_run_id}",
    operation_id="getJobEvolutionSupplement",
    response_model=CapabilitySupplementResponse,
    responses={status.HTTP_404_NOT_FOUND: {"model": ErrorResponse}},
)
@require_workspace(Permission.CATALOG_READ)
async def get_job_evolution_supplement(
    job_id: str,
    supplement_run_id: str,
    service: FromDishka[JobEvolutionService],
) -> dict[str, object] | JSONResponse:
    supplement = await service.get_supplement(
        job_id=job_id,
        supplement_run_id=supplement_run_id,
    )
    if supplement is None:
        return JSONResponse(
            status_code=status.HTTP_404_NOT_FOUND,
            content=api_error(
                "CAPABILITY_SUPPLEMENT_NOT_FOUND",
                "岗位能力 WebSearch 补齐任务不存在",
            ),
        )
    return api_success(_supplement_data(supplement).model_dump(mode="json"))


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
    if run is None:
        return JSONResponse(
            status_code=status.HTTP_404_NOT_FOUND,
            content=api_error("EVOLUTION_NOT_FOUND", "岗位尚无演化分析结果"),
        )
    return api_success(_evolution_data(run).model_dump(mode="json"))


@router.get(
    "/profile",
    operation_id="getLatestRoleCapabilityProfile",
    response_model=CapabilityProfileResponse,
)
@require_workspace(Permission.CATALOG_READ)
async def get_latest_role_capability_profile(
    job_id: str,
    service: FromDishka[JobEvolutionService],
) -> dict[str, object]:
    profile = await service.get_latest_profile(job_id=job_id)
    return api_success(
        _profile_data(job_id=job_id, profile=profile).model_dump(mode="json")
    )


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
    try:
        profile = await service.approve(
            job_id=job_id,
            evolution_id=evolution_id,
            reviewer=body.reviewer,
            approved_candidate_ids=body.approved_candidate_ids,
            rejected_candidate_ids=body.rejected_candidate_ids,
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
    if profile is None:
        return JSONResponse(
            status_code=status.HTTP_409_CONFLICT,
            content=api_error(
                "EVOLUTION_APPROVAL_CONFLICT",
                "演化运行未就绪、已审批失配或候选集未完整覆盖",
            ),
        )
    data = ApproveEvolutionData(
        evolution_id=evolution_id,
        status="approved",
        profile_version_id=profile.profile_version_id,
        profile_version=profile.version,
        profile_hash=profile.profile_hash,
    )
    return api_success(data.model_dump(mode="json"))


__all__ = ["router"]
