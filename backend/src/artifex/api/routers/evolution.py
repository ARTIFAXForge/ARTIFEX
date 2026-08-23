"""Role-capability evolution API.

Approval publishes an immutable capability profile.  It does not apply a new
JobVersion and therefore cannot contaminate raw Skill extraction.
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
    CapabilityCandidate,
    CapabilityProfileData,
    CapabilityProfileItem,
    CapabilityProfileResponse,
    EvolutionData,
    EvolutionEventData,
    EvolutionResponse,
    TaskAcceptedData,
    TaskAcceptedResponse,
    TimeWindow,
)
from artifex.evolution.service import JobEvolutionService
from artifex.evolution.service_types import (
    CapabilityProfileRecord,
    CapabilityRunRecord,
)
from artifex.identity.permissions import Permission


router = APIRouter(
    prefix="/jobs/{job_id}/evolution",
    tags=["evolution"],
    route_class=AccessControlledRoute,
)


def _task_response(task_id: str, task_status: str) -> dict[str, object]:
    data = TaskAcceptedData(task_id=task_id, status=task_status)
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
    task = await service.analyze(
        job_id=job_id,
        baseline_window=body.baseline_window,
        current_window=body.current_window,
        source_ids=body.source_ids,
        min_confidence=body.min_confidence,
    )
    if task is None:
        return _task_response(f"evol_missing_{job_id}", "failed")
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
    run = await service.get_latest(job_id=job_id)
    data = (
        EvolutionData(job_id=job_id, job_name=job_id)
        if run is None
        else _evolution_data(run)
    )
    return api_success(data.model_dump(mode="json"))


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
)
@require_workspace(Permission.CATALOG_EDIT)
async def approve_job_evolution(
    job_id: str,
    evolution_id: str,
    body: ApproveEvolutionRequest,
    service: FromDishka[JobEvolutionService],
) -> dict[str, object]:
    profile = await service.approve(
        job_id=job_id,
        evolution_id=evolution_id,
        reviewer=body.reviewer,
        approved_candidate_ids=body.approved_candidate_ids,
        rejected_candidate_ids=body.rejected_candidate_ids,
        review_note=body.review_note,
    )
    data = ApproveEvolutionData(
        evolution_id=evolution_id,
        status="approved" if profile is not None else "rejected",
        profile_version_id=(
            profile.profile_version_id if profile is not None else None
        ),
        profile_version=profile.version if profile is not None else None,
        profile_hash=profile.profile_hash if profile is not None else None,
    )
    return api_success(data.model_dump(mode="json"))


__all__ = ["router"]
