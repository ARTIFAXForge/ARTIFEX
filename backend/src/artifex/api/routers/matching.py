from typing import Any

from dishka.integrations.fastapi import FromDishka
from fastapi import APIRouter, Query, Request, status
from fastapi.responses import JSONResponse

from artifex.api.access import AccessControlledRoute, require_workspace
from artifex.api.responses import api_error, api_success
from artifex.api.schemas.data_source import ErrorResponse
from artifex.api.schemas.matching import (
    AdvantageSkill,
    CreateMatchRequest,
    DimensionScores,
    MatchDetail,
    MatchListItem,
    MatchListResponse,
    MatchResponse,
    MatchedSkill,
    MissingSkill,
)
from artifex.identity.permissions import Permission
from artifex.matching import (
    CandidateSkillInput,
    CreateMatchCommand,
    GetMatchDetailQuery,
    JobNotFoundError,
    ListMatchesQuery,
    MatchingService,
    ResumeNotFoundError,
)

router = APIRouter(
    prefix="/matches",
    tags=["matching"],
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
    operation_id="listMatches",
    response_model=MatchListResponse,
    responses=validation_error_response,
)
@require_workspace(Permission.ANALYSIS_RUN)
async def list_matches(
    request: Request,
    service: FromDishka[MatchingService],
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=20, ge=1, le=100),
    job_id: str | None = Query(default=None),
    resume_id: str | None = Query(default=None),
    status_filter: str | None = Query(default=None, alias="status"),
) -> Any:
    workspace = request.state.workspace_context
    query = ListMatchesQuery(
        workspace=workspace,
        page=page,
        page_size=page_size,
        job_id=job_id,
        resume_id=resume_id,
        status_filter=status_filter,
    )
    result = await service.list_matches(query)
    items = [
        MatchListItem(
            match_id=item.match_id,
            target_job_id=item.target_job_id,
            target_job_title=item.target_job_title,
            resume_id=item.resume_id,
            candidate_name=item.candidate_name,
            overall_score=item.overall_score,
            match_level=item.match_level,
            status=item.status,
            created_at=item.created_at,
        )
        for item in result.items
    ]
    return api_success({
        "items": [item.model_dump(mode="json") for item in items],
        "page": result.page,
        "page_size": result.page_size,
        "total": result.total,
        "has_next": (result.page * result.page_size) < result.total,
    })


@router.post(
    "",
    operation_id="createMatch",
    status_code=status.HTTP_201_CREATED,
    response_model=MatchResponse,
    responses={
        **validation_error_response,
        status.HTTP_404_NOT_FOUND: {
            "model": ErrorResponse,
            "description": "岗位或简历不存在",
        },
    },
)
@require_workspace(Permission.ANALYSIS_RUN)
async def create_match(
    request: Request,
    payload: CreateMatchRequest,
    service: FromDishka[MatchingService],
) -> Any:
    workspace = request.state.workspace_context
    try:
        command = CreateMatchCommand(
            workspace=workspace,
            target_job_id=payload.target_job_id,
            resume_id=payload.resume_id,
            candidate_name=payload.candidate_name,
            candidate_skills=[
                CandidateSkillInput(
                    skill_id=s.skill_id,
                    skill_name=s.skill_name,
                    proficiency_level=s.proficiency_level,
                    years_experience=s.years_experience,
                    source=s.source,
                    evidence=s.evidence,
                )
                for s in payload.candidate_skills
            ],
        )
        result = await service.create_match(command)
    except JobNotFoundError:
        return JSONResponse(
            status_code=status.HTTP_404_NOT_FOUND,
            content=api_error("JOB_NOT_FOUND", "岗位不存在"),
        )
    except ResumeNotFoundError:
        return JSONResponse(
            status_code=status.HTTP_404_NOT_FOUND,
            content=api_error("RESUME_NOT_FOUND", "简历不存在或未完成解析"),
        )

    data = MatchDetail(
        match_id=result.match_id,
        target_job_id=result.target_job_id,
        resume_id=result.resume_id,
        candidate_name=result.candidate_name,
        overall_score=result.overall_score,
        match_level=result.match_level,
        dimension_scores=DimensionScores(**result.dimension_scores),
        matched_skills=[
            MatchedSkill(
                skill_id=s.skill_id,
                skill_name=s.skill_name,
                candidate_evidence=s.candidate_evidence,
                job_evidence_ids=s.job_evidence_ids,
                score=s.score,
                match_type=s.match_type,
            )
            for s in result.matched_skills
        ],
        missing_skills=[
            MissingSkill(
                skill_id=s.skill_id,
                skill_name=s.skill_name,
                importance=s.importance,
                reason=s.reason,
            )
            for s in result.missing_skills
        ],
        advantage_skills=[
            AdvantageSkill(
                skill_id=s.skill_id,
                skill_name=s.skill_name,
                reason=s.reason,
            )
            for s in result.advantage_skills
        ],
        status=result.status,
        created_at=result.created_at,
        updated_at=result.updated_at,
    )
    return api_success(data.model_dump(mode="json"))


@router.get(
    "/{match_id}",
    operation_id="getMatch",
    response_model=MatchResponse,
    responses={
        **validation_error_response,
        status.HTTP_404_NOT_FOUND: {
            "model": ErrorResponse,
            "description": "匹配记录不存在",
        },
    },
)
@require_workspace(Permission.ANALYSIS_RUN)
async def get_match(
    request: Request,
    match_id: str,
    service: FromDishka[MatchingService],
) -> Any:
    workspace = request.state.workspace_context
    query = GetMatchDetailQuery(workspace=workspace, match_id=match_id)
    result = await service.get_match_detail(query)
    if result is None:
        return JSONResponse(
            status_code=status.HTTP_404_NOT_FOUND,
            content=api_error("MATCH_NOT_FOUND", "匹配记录不存在"),
        )

    data = MatchDetail(
        match_id=result.match_id,
        target_job_id=result.target_job_id,
        resume_id=result.resume_id,
        candidate_name=result.candidate_name,
        overall_score=result.overall_score,
        match_level=result.match_level,
        dimension_scores=DimensionScores(**result.dimension_scores),
        matched_skills=[
            MatchedSkill(
                skill_id=s.skill_id,
                skill_name=s.skill_name,
                candidate_evidence=s.candidate_evidence,
                job_evidence_ids=s.job_evidence_ids,
                score=s.score,
                match_type=s.match_type,
            )
            for s in result.matched_skills
        ],
        missing_skills=[
            MissingSkill(
                skill_id=s.skill_id,
                skill_name=s.skill_name,
                importance=s.importance,
                reason=s.reason,
            )
            for s in result.missing_skills
        ],
        advantage_skills=[
            AdvantageSkill(
                skill_id=s.skill_id,
                skill_name=s.skill_name,
                reason=s.reason,
            )
            for s in result.advantage_skills
        ],
        status=result.status,
        created_at=result.created_at,
        updated_at=result.updated_at,
    )
    return api_success(data.model_dump(mode="json"))


__all__ = ["create_match", "get_match", "list_matches", "router"]
