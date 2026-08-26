from typing import Any

from dishka.integrations.fastapi import FromDishka
from fastapi import APIRouter, Request, status
from fastapi.responses import JSONResponse

from artifex.api.access import AccessControlledRoute, require_workspace
from artifex.api.responses import api_error, api_success
from artifex.api.schemas.data_source import ErrorResponse
from artifex.api.schemas.matching import (
    CreateLearningPathRequest,
    CreateLearningPathProgressEventRequest,
    CreateRecommendationRequest,
    LearningPath,
    LearningPathProgress,
    LearningPathProgressEvent,
    LearningPathProgressEventResponse,
    LearningPathProgressResponse,
    LearningPathScoreObservation,
    LearningPathResponse,
    LearningPathStep,
    LearningPathStepProgress,
    GrowthIdentifier,
    Recommendation,
    RecommendationItem,
    RecommendationResponse,
)
from artifex.identity.permissions import Permission
from artifex.matching import MatchNotFoundError
from artifex.recommendation import (
    AssessmentMatchInvalidError,
    CreateLearningPathCommand,
    CreateLearningPathProgressEventCommand,
    CreateRecommendationCommand,
    GetLatestLearningPathQuery,
    GetLatestRecommendationQuery,
    GetLearningPathQuery,
    GetLearningPathProgressQuery,
    GetRecommendationQuery,
    LearningPathResult,
    LearningPathNotFoundError,
    LearningPathProgressEventResult,
    LearningPathProgressResult,
    LearningPathProgressValidationError,
    LearningPathStepNotFoundError,
    RecommendationResult,
    RecommendationService,
    RecommendationValidationError,
    TargetJobMismatchError,
)

router = APIRouter(tags=["recommendations"], route_class=AccessControlledRoute)


validation_error_response = {
    status.HTTP_400_BAD_REQUEST: {
        "model": ErrorResponse,
        "description": "请求参数不合法",
    }
}


def _to_recommendation(result: RecommendationResult) -> Recommendation:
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
                dimension=item.dimension,
                current_state=item.current_state,
                target_state=item.target_state,
                success_criteria=item.success_criteria,
                estimated_hours=item.estimated_hours,
                related_requirement_ids=item.related_requirement_ids,
            )
            for item in result.items
        ],
        created_at=result.created_at,
        target_job_title=result.target_job_title,
        positioning_summary=result.positioning_summary,
        strengths=result.strengths,
        risk_flags=result.risk_flags,
        interview_focus=result.interview_focus,
        generator=result.generator,
        model_name=result.model_name,
        generation_warning=result.generation_warning,
    )


def _to_learning_path(result: LearningPathResult) -> LearningPath:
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
                phase_type=step.phase_type,
                objective=step.objective,
                learning_tasks=step.learning_tasks,
                practice_tasks=step.practice_tasks,
                checkpoints=step.checkpoints,
                evidence_to_collect=step.evidence_to_collect,
                related_requirement_ids=step.related_requirement_ids,
                start_week=step.start_week,
                end_week=step.end_week,
            )
            for step in result.steps
        ],
        created_at=result.created_at,
        target_job_title=result.target_job_title,
        summary=result.summary,
        starting_point=result.starting_point,
        target_outcome=result.target_outcome,
        strengths_to_leverage=result.strengths_to_leverage,
        risk_flags=result.risk_flags,
        generator=result.generator,
        model_name=result.model_name,
        generation_warning=result.generation_warning,
    )


def _to_progress_event(
    result: LearningPathProgressEventResult,
) -> LearningPathProgressEvent:
    return LearningPathProgressEvent(
        event_id=result.event_id,
        learning_path_id=result.learning_path_id,
        step_order=result.step_order,
        status=result.status,
        evidence_refs=sorted(result.evidence_refs),
        note=result.note,
        assessment_match_id=result.assessment_match_id,
        assessment_score=result.assessment_score,
        score_kind=result.score_kind,
        observed_at=result.observed_at,
        created_at=result.created_at,
    )


def _to_learning_path_progress(
    result: LearningPathProgressResult,
) -> LearningPathProgress:
    return LearningPathProgress(
        learning_path_id=result.learning_path_id,
        baseline_match_id=result.baseline_match_id,
        baseline_score=result.baseline_score,
        completion_rate=result.completion_rate,
        completed_steps=result.completed_steps,
        total_steps=result.total_steps,
        steps=[
            LearningPathStepProgress(
                step_order=step.step_order,
                status=step.status,
                latest_event_id=step.latest_event_id,
                observed_at=step.observed_at,
                evidence_refs=sorted(step.evidence_refs),
            )
            for step in result.steps
        ],
        score_timeline=[
            LearningPathScoreObservation(
                match_id=item.match_id,
                score=item.score,
                score_kind=item.score_kind,
                observed_at=item.observed_at,
            )
            for item in result.score_timeline
        ],
        simulated_score=result.simulated_score,
        simulated_score_status=result.simulated_score_status,
        updated_at=result.updated_at,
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
    except RecommendationValidationError as error:
        return JSONResponse(
            status_code=status.HTTP_400_BAD_REQUEST,
            content=api_error("INVALID_RECOMMENDATION_INPUT", str(error)),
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
    recommendation_id: GrowthIdentifier,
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

    return api_success(_to_recommendation(result).model_dump(mode="json"))


@router.get(
    "/matches/{match_id}/recommendation",
    operation_id="getLatestMatchRecommendation",
    response_model=RecommendationResponse,
    responses={
        **validation_error_response,
        status.HTTP_404_NOT_FOUND: {
            "model": ErrorResponse,
            "description": "当前匹配尚未生成改进建议",
        },
    },
)
@require_workspace(Permission.ANALYSIS_RUN)
async def get_latest_match_recommendation(
    request: Request,
    match_id: GrowthIdentifier,
    service: FromDishka[RecommendationService],
) -> Any:
    result = await service.get_latest_recommendation(
        GetLatestRecommendationQuery(
            workspace=request.state.workspace_context,
            match_id=match_id,
        )
    )
    if result is None:
        return JSONResponse(
            status_code=status.HTTP_404_NOT_FOUND,
            content=api_error("RECOMMENDATION_NOT_FOUND", "当前匹配尚未生成改进建议"),
        )
    return api_success(_to_recommendation(result).model_dump(mode="json"))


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
    except RecommendationValidationError as error:
        return JSONResponse(
            status_code=status.HTTP_400_BAD_REQUEST,
            content=api_error("INVALID_LEARNING_PATH_INPUT", str(error)),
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
    learning_path_id: GrowthIdentifier,
    service: FromDishka[RecommendationService],
) -> Any:
    workspace = request.state.workspace_context
    query = GetLearningPathQuery(workspace=workspace, learning_path_id=learning_path_id)
    result = await service.get_learning_path(query)
    if result is None:
        return JSONResponse(
            status_code=status.HTTP_404_NOT_FOUND,
            content=api_error("LEARNING_PATH_NOT_FOUND", "学习路径不存在"),
        )

    return api_success(_to_learning_path(result).model_dump(mode="json"))


@router.get(
    "/matches/{match_id}/learning-path",
    operation_id="getLatestMatchLearningPath",
    response_model=LearningPathResponse,
    responses={
        **validation_error_response,
        status.HTTP_404_NOT_FOUND: {
            "model": ErrorResponse,
            "description": "当前匹配尚未生成学习路径",
        },
    },
)
@require_workspace(Permission.ANALYSIS_RUN)
async def get_latest_match_learning_path(
    request: Request,
    match_id: GrowthIdentifier,
    service: FromDishka[RecommendationService],
) -> Any:
    result = await service.get_latest_learning_path(
        GetLatestLearningPathQuery(
            workspace=request.state.workspace_context,
            match_id=match_id,
        )
    )
    if result is None:
        return JSONResponse(
            status_code=status.HTTP_404_NOT_FOUND,
            content=api_error("LEARNING_PATH_NOT_FOUND", "当前匹配尚未生成学习路径"),
        )
    return api_success(_to_learning_path(result).model_dump(mode="json"))


@router.get(
    "/learning-paths/{learning_path_id}/progress",
    operation_id="getLearningPathProgress",
    response_model=LearningPathProgressResponse,
    responses={
        **validation_error_response,
        status.HTTP_404_NOT_FOUND: {
            "model": ErrorResponse,
            "description": "学习路径不存在",
        },
    },
)
@require_workspace(Permission.ANALYSIS_RUN)
async def get_learning_path_progress(
    request: Request,
    learning_path_id: GrowthIdentifier,
    service: FromDishka[RecommendationService],
) -> Any:
    try:
        result = await service.get_learning_path_progress(
            GetLearningPathProgressQuery(
                workspace=request.state.workspace_context,
                learning_path_id=learning_path_id,
            )
        )
    except LearningPathNotFoundError:
        return JSONResponse(
            status_code=status.HTTP_404_NOT_FOUND,
            content=api_error("LEARNING_PATH_NOT_FOUND", "学习路径不存在"),
        )
    return api_success(_to_learning_path_progress(result).model_dump(mode="json"))


@router.post(
    "/learning-paths/{learning_path_id}/progress-events",
    operation_id="createLearningPathProgressEvent",
    status_code=status.HTTP_201_CREATED,
    response_model=LearningPathProgressEventResponse,
    responses={
        **validation_error_response,
        status.HTTP_404_NOT_FOUND: {
            "model": ErrorResponse,
            "description": "学习路径或步骤不存在",
        },
        status.HTTP_409_CONFLICT: {
            "model": ErrorResponse,
            "description": "复评 Match 与学习路径不一致",
        },
    },
)
@require_workspace(Permission.ANALYSIS_RUN)
async def create_learning_path_progress_event(
    request: Request,
    learning_path_id: GrowthIdentifier,
    payload: CreateLearningPathProgressEventRequest,
    service: FromDishka[RecommendationService],
) -> Any:
    try:
        result = await service.create_learning_path_progress_event(
            CreateLearningPathProgressEventCommand(
                workspace=request.state.workspace_context,
                learning_path_id=learning_path_id,
                step_order=payload.step_order,
                status=payload.status.value,
                evidence_refs=tuple(sorted(payload.evidence_refs)),
                note=payload.note,
                assessment_match_id=payload.assessment_match_id,
                observed_at=payload.observed_at,
            )
        )
    except LearningPathNotFoundError:
        return JSONResponse(
            status_code=status.HTTP_404_NOT_FOUND,
            content=api_error("LEARNING_PATH_NOT_FOUND", "学习路径不存在"),
        )
    except LearningPathStepNotFoundError:
        return JSONResponse(
            status_code=status.HTTP_404_NOT_FOUND,
            content=api_error("LEARNING_PATH_STEP_NOT_FOUND", "学习路径步骤不存在"),
        )
    except LearningPathProgressValidationError as exc:
        return JSONResponse(
            status_code=status.HTTP_400_BAD_REQUEST,
            content=api_error("INVALID_LEARNING_PATH_PROGRESS", str(exc)),
        )
    except AssessmentMatchInvalidError as exc:
        return JSONResponse(
            status_code=status.HTTP_409_CONFLICT,
            content=api_error("ASSESSMENT_MATCH_INVALID", str(exc)),
        )
    return api_success(_to_progress_event(result).model_dump(mode="json"))


__all__ = [
    "create_learning_path",
    "create_learning_path_progress_event",
    "create_recommendation",
    "get_learning_path",
    "get_learning_path_progress",
    "get_latest_match_learning_path",
    "get_latest_match_recommendation",
    "get_recommendation",
    "router",
]
