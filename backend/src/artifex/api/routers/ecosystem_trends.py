"""Read-only audit API for the latest global ecosystem trend snapshot."""

from __future__ import annotations

from typing import Annotated

from dishka.integrations.fastapi import FromDishka
from fastapi import APIRouter, Query, status
from fastapi.responses import JSONResponse

from artifex.api.access import AccessControlledRoute, require_workspace
from artifex.api.responses import api_error, api_success
from artifex.api.schemas.data_source import ErrorResponse
from artifex.api.schemas.ecosystem_trends import (
    EcosystemJobMatchData,
    EcosystemTopicData,
    EcosystemTrendEvidenceData,
    EcosystemTrendEvidenceResponse,
    EcosystemTrendLatestData,
    EcosystemTrendLatestResponse,
)
from artifex.evolution.errors import JobOptimizationNotFoundError
from artifex.evolution.job_optimizer import JobOptimizationService
from artifex.identity.permissions import Permission
from artifex.storage.postgres.ecosystem_trends import EcosystemTrendRepository


router = APIRouter(
    prefix="/ecosystem-trends",
    tags=["ecosystem-trends"],
    route_class=AccessControlledRoute,
)


@router.get(
    "/latest",
    operation_id="getLatestEcosystemTrends",
    response_model=EcosystemTrendLatestResponse,
    responses={status.HTTP_404_NOT_FOUND: {"model": ErrorResponse}},
)
@require_workspace(Permission.CATALOG_READ)
async def get_latest_ecosystem_trends(
    repository: FromDishka[EcosystemTrendRepository],
    optimization: FromDishka[JobOptimizationService],
    job_id: Annotated[
        str | None,
        Query(min_length=1, max_length=200),
    ] = None,
) -> dict[str, object] | JSONResponse:
    run = await repository.latest_scan_run()
    if run is None or run.finished_at is None:
        return JSONResponse(
            status_code=status.HTTP_404_NOT_FOUND,
            content=api_error(
                "ECOSYSTEM_TREND_SNAPSHOT_NOT_FOUND",
                "尚无可用的开发者生态趋势快照",
            ),
        )
    signals = await repository.load_latest_signals()
    job_match: EcosystemJobMatchData | None = None
    if job_id is None:
        topics = [EcosystemTopicData.model_validate(item.to_dict()) for item in signals]
    else:
        try:
            match_result = await optimization.get_relevant_trend_match(
                job_id=job_id,
                signals=signals,
            )
        except JobOptimizationNotFoundError:
            return JSONResponse(
                status_code=status.HTTP_404_NOT_FOUND,
                content=api_error("JOB_NOT_FOUND", "岗位不存在"),
            )
        matches = match_result.trends
        job_match = EcosystemJobMatchData(
            status=match_result.status,
            role_family=match_result.role_family,
            matched_topic_count=len(matches),
        )
        topics = [
            EcosystemTopicData.model_validate(
                {
                    **item.signal.to_dict(),
                    "job_relevance": item.relevance_payload(),
                }
            )
            for item in matches
        ]
    data = EcosystemTrendLatestData(
        scan_run_id=run.scan_run_id,
        status=run.status,  # type: ignore[arg-type]
        previous_scan_run_id=run.previous_scan_run_id,
        taxonomy_version=run.taxonomy_version,
        source_policy_version=run.source_policy_version,
        requested_sources=list(run.requested_sources),
        source_results=list(run.source_results),
        evidence_count=run.evidence_count,
        matched_evidence_count=run.matched_evidence_count,
        novel_evidence_count=getattr(run, "novel_evidence_count", 0),
        ambiguous_evidence_count=getattr(run, "ambiguous_evidence_count", 0),
        noise_evidence_count=getattr(run, "noise_evidence_count", 0),
        discovered_topic_count=getattr(run, "discovered_topic_count", 0),
        topic_count=run.topic_count,
        fetch_request_count=run.fetch_request_count,
        web_request_count=run.web_request_count,
        cache_hit_count=run.cache_hit_count,
        llm_request_count=run.llm_request_count,
        llm_tokens=run.llm_tokens,
        topic_modeling_error=(
            getattr(run, "error_message", None)
            if str(getattr(run, "error_code", "") or "").startswith(
                "ECOSYSTEM_TOPIC_MODELING_"
            )
            else None
        ),
        duration_ms=run.duration_ms,
        stage_timings_ms=dict(run.stage_timings_ms),
        started_at=run.started_at,
        finished_at=run.finished_at,
        topics=topics,
        job_match=job_match,
    )
    return api_success(data.model_dump(mode="json"))


@router.get(
    "/evidence/{evidence_id}",
    operation_id="getEcosystemTrendEvidence",
    response_model=EcosystemTrendEvidenceResponse,
    responses={status.HTTP_404_NOT_FOUND: {"model": ErrorResponse}},
)
@require_workspace(Permission.CATALOG_READ)
async def get_ecosystem_trend_evidence(
    evidence_id: str,
    repository: FromDishka[EcosystemTrendRepository],
) -> dict[str, object] | JSONResponse:
    evidence = await repository.get_evidence(evidence_id)
    if evidence is None:
        return JSONResponse(
            status_code=status.HTTP_404_NOT_FOUND,
            content=api_error(
                "ECOSYSTEM_TREND_EVIDENCE_NOT_FOUND",
                "生态趋势证据不存在",
            ),
        )
    semantic_loader = getattr(repository, "get_evidence_semantic", None)
    understanding = (
        await semantic_loader(evidence_id) if semantic_loader is not None else None
    )
    data = EcosystemTrendEvidenceData.model_validate(
        {
            **evidence.to_dict(),
            "semantic_analysis": (
                understanding.to_dict() if understanding is not None else None
            ),
        }
    )
    return api_success(data.model_dump(mode="json"))


__all__ = ["router"]
