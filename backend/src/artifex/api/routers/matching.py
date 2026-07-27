from typing import Any

from dishka.integrations.fastapi import DishkaRoute, FromDishka
from fastapi import APIRouter, status
from fastapi.responses import JSONResponse

from artifex.api.responses import api_error, api_success
from artifex.api.schemas.data_source import ErrorResponse
from artifex.api.schemas.matching import (
    AdvantageSkillData,
    CandidateSkillInput,
    CreateLearningPathRequest,
    CreateMatchRequest,
    CreateRecommendationRequest,
    LearningPathData,
    LearningPathResponse,
    LearningPathStepData,
    LearningPathStepResource,
    MatchedSkillData,
    MatchResponse,
    MatchResultData,
    MissingSkillData,
    RecommendationData,
    RecommendationItemData,
    RecommendationResponse,
)
from artifex.matching.matching_service import (
    CandidateSkill,
    CreateMatchCommand,
    MatchService,
    MatchValidationError,
)
from artifex.recommendation.recommendation_service import (
    CreateLearningPathCommand,
    CreateRecommendationCommand,
    RecommendationService,
    RecommendationValidationError,
)


router = APIRouter(
    prefix="/matches",
    tags=["matching"],
    route_class=DishkaRoute,
)

recommendations_router = APIRouter(
    prefix="/recommendations",
    tags=["recommendations"],
    route_class=DishkaRoute,
)

learning_paths_router = APIRouter(
    prefix="/learning-paths",
    tags=["recommendations"],
    route_class=DishkaRoute,
)


@router.post(
    "",
    operation_id="createMatch",
    response_model=MatchResponse,
    responses={
        status.HTTP_400_BAD_REQUEST: {
            "model": ErrorResponse,
            "description": "请求参数不合法",
        },
    },
)
async def create_match(
    payload: CreateMatchRequest,
    service: FromDishka[MatchService],
) -> Any:
    try:
        result = await service.create_match(
            CreateMatchCommand(
                target_job_id=payload.target_job_id,
                resume_id=payload.resume_id,
                candidate_skills=[
                    CandidateSkill(
                        skill_name=cs.skill_name,
                        skill_id=cs.skill_id,
                        level=cs.level,
                        evidence_text=cs.evidence_text,
                    )
                    for cs in payload.candidate_skills
                ],
                include_recommendations=payload.options.include_recommendations,
                include_learning_path=payload.options.include_learning_path,
            )
        )
    except MatchValidationError as error:
        return JSONResponse(
            status_code=status.HTTP_400_BAD_REQUEST,
            content=api_error("VALIDATION_ERROR", str(error)),
        )

    data = MatchResultData(
        match_id=result.match_id,
        target_job_id=result.target_job_id,
        resume_id=result.resume_id,
        overall_score=result.overall_score,
        dimension_scores=result.dimension_scores,
        matched_skills=[
            MatchedSkillData(
                skill_id=ms.skill_id,
                skill_name=ms.skill_name,
                candidate_evidence=ms.candidate_evidence,
                score=ms.score,
                job_evidence_ids=ms.job_evidence_ids,
            )
            for ms in result.matched_skills
        ],
        missing_skills=[
            MissingSkillData(
                skill_id=ms.skill_id,
                skill_name=ms.skill_name,
                importance=ms.importance,
                reason=ms.reason,
            )
            for ms in result.missing_skills
        ],
        advantage_skills=[
            AdvantageSkillData(
                skill_id=as_.skill_id,
                skill_name=as_.skill_name,
                reason=as_.reason,
            )
            for as_ in result.advantage_skills
        ],
        status=result.status,
    )
    return api_success(data.model_dump(mode="json"))


@router.get(
    "/{match_id}",
    operation_id="getMatch",
    response_model=MatchResponse,
    responses={
        status.HTTP_404_NOT_FOUND: {
            "model": ErrorResponse,
            "description": "匹配记录不存在",
        },
    },
)
async def get_match(
    match_id: str,
    service: FromDishka[MatchService],
) -> Any:
    try:
        result = await service.get_match(match_id)
    except MatchValidationError as error:
        return JSONResponse(
            status_code=status.HTTP_404_NOT_FOUND,
            content=api_error("MATCH_NOT_FOUND", str(error)),
        )

    data = MatchResultData(
        match_id=result.match_id,
        target_job_id=result.target_job_id,
        resume_id=result.resume_id,
        overall_score=result.overall_score,
        dimension_scores=result.dimension_scores,
        matched_skills=[
            MatchedSkillData(
                skill_id=ms.skill_id,
                skill_name=ms.skill_name,
                candidate_evidence=ms.candidate_evidence,
                score=ms.score,
                job_evidence_ids=ms.job_evidence_ids,
            )
            for ms in result.matched_skills
        ],
        missing_skills=[
            MissingSkillData(
                skill_id=ms.skill_id,
                skill_name=ms.skill_name,
                importance=ms.importance,
                reason=ms.reason,
            )
            for ms in result.missing_skills
        ],
        advantage_skills=[
            AdvantageSkillData(
                skill_id=as_.skill_id,
                skill_name=as_.skill_name,
                reason=as_.reason,
            )
            for as_ in result.advantage_skills
        ],
        status=result.status,
    )
    return api_success(data.model_dump(mode="json"))


@recommendations_router.post(
    "",
    operation_id="createRecommendation",
    response_model=RecommendationResponse,
    responses={
        status.HTTP_400_BAD_REQUEST: {
            "model": ErrorResponse,
            "description": "请求参数不合法",
        },
    },
)
async def create_recommendation(
    payload: CreateRecommendationRequest,
    service: FromDishka[RecommendationService],
) -> Any:
    try:
        result = await service.create_recommendation(
            CreateRecommendationCommand(
                match_id=payload.match_id,
                target_job_id=payload.target_job_id,
                max_items=payload.max_items,
            )
        )
    except RecommendationValidationError as error:
        return JSONResponse(
            status_code=status.HTTP_400_BAD_REQUEST,
            content=api_error("VALIDATION_ERROR", str(error)),
        )

    data = RecommendationData(
        recommendation_id=result.recommendation_id,
        items=[
            RecommendationItemData(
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
    )
    return api_success(data.model_dump(mode="json"))


@learning_paths_router.post(
    "",
    operation_id="createLearningPath",
    response_model=LearningPathResponse,
    responses={
        status.HTTP_400_BAD_REQUEST: {
            "model": ErrorResponse,
            "description": "请求参数不合法",
        },
    },
)
async def create_learning_path(
    payload: CreateLearningPathRequest,
    service: FromDishka[RecommendationService],
) -> Any:
    try:
        result = await service.create_learning_path(
            CreateLearningPathCommand(
                match_id=payload.match_id,
                target_job_id=payload.target_job_id,
                time_budget_weeks=payload.time_budget_weeks,
                weekly_hours=payload.weekly_hours,
            )
        )
    except RecommendationValidationError as error:
        return JSONResponse(
            status_code=status.HTTP_400_BAD_REQUEST,
            content=api_error("VALIDATION_ERROR", str(error)),
        )

    data = LearningPathData(
        learning_path_id=result.learning_path_id,
        steps=[
            LearningPathStepData(
                order=step.order,
                title=step.title,
                target_skills=step.target_skills,
                estimated_weeks=step.estimated_weeks,
                deliverable=step.deliverable,
                resources=[
                    LearningPathStepResource(**res) for res in step.resources
                ],
            )
            for step in result.steps
        ],
        generated_from=result.generated_from,
        time_budget_weeks=result.time_budget_weeks,
        weekly_hours=result.weekly_hours,
        total_estimated_weeks=result.total_estimated_weeks,
    )
    return api_success(data.model_dump(mode="json"))


__all__ = [
    "create_learning_path",
    "create_match",
    "create_recommendation",
    "get_match",
    "learning_paths_router",
    "recommendations_router",
    "router",
]
