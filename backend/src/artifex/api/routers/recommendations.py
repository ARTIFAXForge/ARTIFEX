from typing import Any

from dishka.integrations.fastapi import FromDishka
from fastapi import APIRouter, Request, status
from fastapi.responses import JSONResponse

from artifex.api.access import AccessControlledRoute, require_workspace
from artifex.api.responses import api_error, api_success
from artifex.api.schemas.data_source import ErrorResponse
from artifex.api.schemas.matching import (
    CreateLearningPathRequest,
    CreateRecommendationRequest,
    LearningPath,
    LearningPathResponse,
    LearningPathStep,
    Recommendation,
    RecommendationItem,
    RecommendationResponse,
)
from artifex.identity.permissions import Permission
from artifex.matching import MatchNotFoundError
from artifex.recommendation import (
    CreateLearningPathCommand,
    CreateRecommendationCommand,
    GetLearningPathQuery,
    GetRecommendationQuery,
    RecommendationService,
    TargetJobMismatchError,
)

router = APIRouter(tags=["recommendations"], route_class=AccessControlledRoute)


validation_error_response = {
    status.HTTP_400_BAD_REQUEST: {
        "model": ErrorResponse,
        "description": "请求参数不合法",
    }
}


def _to_recommendation(result: object) -> Recommendation:
    return Recommendation(
        recommendation_id=result.recommendation_id,
        match_id=result.match_id,
        target_job_id=result.target_job_id,
        overall_score=result.overall_score,
        summary=result.summary,
        items=[
            RecommendationItem(
                item_id=item.item_id,
                skill_id=item.skill_id,
                title=item.title,
                priority=item.priority,
                reason=item.reason,
                evidence_ids=item.evidence_ids,
                suggested_actions=item.suggested_actions,
            )
            for item in result.items
        ],
        created_at=result.created_at,
    )


def _to_learning_path(result: object) -> LearningPath:
    return LearningPath(
        learning_path_id=result.learning_path_id,
        match_id=result.match_id,
        target_job_id=result.target_job_id,
        requested_time_budget_weeks=result.requested_time_budget_weeks,
        weekly_hours=result.weekly_hours,
        total_weeks=result.total_weeks,
        total_hours=result.total_hours,
        expected_duration=result.expected_duration,
        steps=[
            LearningPathStep(
                order=step.order,
                title=step.title,
                target_skills=step.target_skills,
                estimated_weeks=step.estimated_weeks,
                weekly_hours=step.weekly_hours,
                deliverable=step.deliverable,
                resources=step.resources,
            )
            for step in result.steps
        ],
        created_at=result.created_at,
    )


@router.post(
    "/recommendations",
    operation_id="createRecommendation",
    status_code=status.HTTP_201_CREATED,
    response_model=RecommendationResponse,
    responses={
        **validation_error_response,
        status.HTTP_404_NOT_FOUND: {
            "model": ErrorResponse,
            "description": "匹配记录不存在",
        },
        status.HTTP_409_CONFLICT: {
            "model": ErrorResponse,
            "description": "目标岗位与匹配记录不一致",
        },
    },
)
@require_workspace(Permission.ANALYSIS_RUN)
async def create_recommendation(
    request: Request,
    payload: CreateRecommendationRequest,
    service: FromDishka[RecommendationService],
) -> Any:
    workspace = request.state.workspace_context
    try:
        command = CreateRecommendationCommand(
            workspace=workspace,
            match_id=payload.match_id,
            target_job_id=payload.target_job_id,
            max_items=payload.max_items,
        )
        result = await service.create_recommendations(command)
    except MatchNotFoundError:
        return JSONResponse(
            status_code=status.HTTP_404_NOT_FOUND,
            content=api_error("MATCH_NOT_FOUND", "匹配记录不存在或未完成"),
        )
    except TargetJobMismatchError:
        return JSONResponse(
            status_code=status.HTTP_409_CONFLICT,
            content=api_error("TARGET_JOB_MISMATCH", "目标岗位与匹配记录不一致"),
        )

    return api_success(_to_recommendation(result).model_dump(mode="json"))


@router.get(
    "/recommendations/{recommendation_id}",
    operation_id="getRecommendation",
    response_model=RecommendationResponse,
    responses={
        **validation_error_response,
        status.HTTP_404_NOT_FOUND: {
            "model": ErrorResponse,
            "description": "建议不存在",
        },
    },
)
@require_workspace(Permission.ANALYSIS_RUN)
async def get_recommendation(
    request: Request,
    recommendation_id: str,
    service: FromDishka[RecommendationService],
) -> Any:
    workspace = request.state.workspace_context
    query = GetRecommendationQuery(
        workspace=workspace, recommendation_id=recommendation_id
    )
    result = await service.get_recommendation(query)
    if result is None:
        return JSONResponse(
            status_code=status.HTTP_404_NOT_FOUND,
            content=api_error("RECOMMENDATION_NOT_FOUND", "建议不存在"),
        )

    data = Recommendation(
        recommendation_id=result.recommendation_id,
        match_id=result.match_id,
        target_job_id=result.target_job_id,
        overall_score=result.overall_score,
        summary=result.summary,
        items=[
            RecommendationItem(
                item_id=item.item_id,
                skill_id=item.skill_id,
                title=item.title,
                priority=item.priority,
                reason=item.reason,
                evidence_ids=item.evidence_ids,
                suggested_actions=item.suggested_actions,
            )
            for item in result.items
        ],
        created_at=result.created_at,
    )
    return api_success(data.model_dump(mode="json"))


@router.post(
    "/learning-paths",
    operation_id="createLearningPath",
    status_code=status.HTTP_201_CREATED,
    response_model=LearningPathResponse,
    responses={
        **validation_error_response,
        status.HTTP_404_NOT_FOUND: {
            "model": ErrorResponse,
            "description": "匹配记录不存在",
        },
        status.HTTP_409_CONFLICT: {
            "model": ErrorResponse,
            "description": "目标岗位与匹配记录不一致",
        },
    },
)
@require_workspace(Permission.ANALYSIS_RUN)
async def create_learning_path(
    request: Request,
    payload: CreateLearningPathRequest,
    service: FromDishka[RecommendationService],
) -> Any:
    workspace = request.state.workspace_context
    try:
        command = CreateLearningPathCommand(
            workspace=workspace,
            match_id=payload.match_id,
            target_job_id=payload.target_job_id,
            time_budget_weeks=payload.time_budget_weeks,
            weekly_hours=payload.weekly_hours,
        )
        result = await service.create_learning_path(command)
    except MatchNotFoundError:
        return JSONResponse(
            status_code=status.HTTP_404_NOT_FOUND,
            content=api_error("MATCH_NOT_FOUND", "匹配记录不存在或未完成"),
        )
    except TargetJobMismatchError:
        return JSONResponse(
            status_code=status.HTTP_409_CONFLICT,
            content=api_error("TARGET_JOB_MISMATCH", "目标岗位与匹配记录不一致"),
        )

    return api_success(_to_learning_path(result).model_dump(mode="json"))


@router.get(
    "/learning-paths/{learning_path_id}",
    operation_id="getLearningPath",
    response_model=LearningPathResponse,
    responses={
        **validation_error_response,
        status.HTTP_404_NOT_FOUND: {
            "model": ErrorResponse,
            "description": "学习路径不存在",
        },
    },
)
@require_workspace(Permission.ANALYSIS_RUN)
async def get_learning_path(
    request: Request,
    learning_path_id: str,
    service: FromDishka[RecommendationService],
) -> Any:
    workspace = request.state.workspace_context
    query = GetLearningPathQuery(
        workspace=workspace, learning_path_id=learning_path_id
    )
    result = await service.get_learning_path(query)
    if result is None:
        return JSONResponse(
            status_code=status.HTTP_404_NOT_FOUND,
            content=api_error("LEARNING_PATH_NOT_FOUND", "学习路径不存在"),
        )

    data = LearningPath(
        learning_path_id=result.learning_path_id,
        match_id=result.match_id,
        target_job_id=result.target_job_id,
        requested_time_budget_weeks=result.requested_time_budget_weeks,
        weekly_hours=result.weekly_hours,
        total_weeks=result.total_weeks,
        total_hours=result.total_hours,
        expected_duration=result.expected_duration,
        steps=[
            LearningPathStep(
                order=step.order,
                title=step.title,
                target_skills=step.target_skills,
                estimated_weeks=step.estimated_weeks,
                weekly_hours=step.weekly_hours,
                deliverable=step.deliverable,
                resources=step.resources,
            )
            for step in result.steps
        ],
        created_at=result.created_at,
    )
    return api_success(data.model_dump(mode="json"))


__all__ = [
    "create_learning_path",
    "create_recommendation",
    "get_learning_path",
    "get_recommendation",
    "router",
]
