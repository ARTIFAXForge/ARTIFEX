from typing import Any

from dishka.integrations.fastapi import FromDishka
from fastapi import APIRouter, Query, Request, status
from fastapi.responses import JSONResponse

from artifex.api.access import AccessControlledRoute, require_workspace
from artifex.api.responses import api_error, api_success
from artifex.api.schemas.archive import (
    ArchiveData,
    ArchiveResponse,
    UnarchiveData,
    UnarchiveResponse,
)
from artifex.api.schemas.data_source import ErrorResponse
from artifex.api.schemas.matching import (
    AdvantageSkill,
    CreateMatchRequest,
    DimensionScores,
    MatchDetail,
    MatchListItem,
    MatchListResponse,
    MatchIdentifier,
    MatchResponse,
    MatchedSkill,
    MissingSkill,
    ResumeIdentifier,
)
from artifex.identity.permissions import Permission
from artifex.matching import (
    CandidateSkillInput,
    CandidateSkillNotFoundError,
    CreateMatchCommand,
    DuplicateCandidateSkillError,
    GetMatchDetailQuery,
    InvalidCandidateInputError,
    JobNotFoundError,
    InvalidCandidateSourceError,
    ListMatchesQuery,
    MatchAnalysisUnavailableError,
    MatchArchiveConflictError,
    MatchDetailResult,
    MatchInputChangedError,
    MatchNotFoundError,
    MatchingService,
    ResumeNotFoundError,
)
from artifex.models.matching import MatchStatus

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


def _to_match_detail(result: MatchDetailResult) -> MatchDetail:
    return MatchDetail(
        match_id=result.match_id,
        target_job_id=result.target_job_id,
        resume_id=result.resume_id,
        candidate_name=result.candidate_name,
        overall_score=result.overall_score,
        match_level=result.match_level,
        dimension_scores=DimensionScores(**result.dimension_scores),
        matched_skills=[
            MatchedSkill(
                skill_id=item.skill_id,
                skill_name=item.skill_name,
                candidate_evidence=item.candidate_evidence,
                job_evidence_ids=item.job_evidence_ids,
                score=item.score,
                match_type=item.match_type,
            )
            for item in result.matched_skills
        ],
        missing_skills=[
            MissingSkill(
                skill_id=item.skill_id,
                skill_name=item.skill_name,
                importance=item.importance,
                reason=item.reason,
            )
            for item in result.missing_skills
        ],
        advantage_skills=[
            AdvantageSkill(
                skill_id=item.skill_id,
                skill_name=item.skill_name,
                reason=item.reason,
            )
            for item in result.advantage_skills
        ],
        status=result.status,
        error_message=result.error_message,
        created_at=result.created_at,
        updated_at=result.updated_at,
        archived_at=result.archived_at,
        evidence_report=result.evidence_report,
        interview_recommendation=result.interview_recommendation,
        eligibility_status=result.eligibility_status,
    )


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
    job_id: MatchIdentifier | None = Query(default=None),
    resume_id: ResumeIdentifier | None = Query(default=None),
    status_filter: MatchStatus | None = Query(default=None, alias="status"),
    archived: bool = Query(default=False),
) -> Any:
    workspace = request.state.workspace_context
    query = ListMatchesQuery(
        workspace=workspace,
        page=page,
        page_size=page_size,
        job_id=job_id,
        resume_id=resume_id,
        status_filter=status_filter,
        archived=archived,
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
            archived_at=item.archived_at,
            error_message=item.error_message,
            interview_recommendation=item.interview_recommendation,
        )
        for item in result.items
    ]
    return api_success(
        {
            "items": [item.model_dump(mode="json") for item in items],
            "page": result.page,
            "page_size": result.page_size,
            "total": result.total,
            "has_next": (result.page * result.page_size) < result.total,
        }
    )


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
        status.HTTP_409_CONFLICT: {
            "model": ErrorResponse,
            "description": "匹配期间岗位或简历校对版本发生变化",
        },
        status.HTTP_502_BAD_GATEWAY: {
            "model": ErrorResponse,
            "description": "模型返回的结构化结果无效，失败记录已经保存",
        },
        status.HTTP_503_SERVICE_UNAVAILABLE: {
            "model": ErrorResponse,
            "description": "模型服务暂时限流，失败记录已经保存",
        },
        status.HTTP_504_GATEWAY_TIMEOUT: {
            "model": ErrorResponse,
            "description": "模型分析超时，失败记录已经保存",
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
    except InvalidCandidateSourceError:
        return JSONResponse(
            status_code=status.HTTP_400_BAD_REQUEST,
            content=api_error(
                "INVALID_CANDIDATE_SOURCE",
                "简历与人工候选技能必须且只能提供一种",
            ),
        )
    except InvalidCandidateInputError as error:
        return JSONResponse(
            status_code=status.HTTP_400_BAD_REQUEST,
            content=api_error("INVALID_CANDIDATE_INPUT", str(error)),
        )
    except CandidateSkillNotFoundError as error:
        return JSONResponse(
            status_code=status.HTTP_400_BAD_REQUEST,
            content=api_error(
                "CANDIDATE_SKILL_NOT_FOUND",
                "以下候选技能无法在当前技能库中解析: " + ", ".join(error.skill_names),
            ),
        )
    except DuplicateCandidateSkillError as error:
        return JSONResponse(
            status_code=status.HTTP_400_BAD_REQUEST,
            content=api_error(
                "DUPLICATE_CANDIDATE_SKILL",
                "候选技能不能重复: " + ", ".join(error.skill_names),
            ),
        )
    except MatchInputChangedError as error:
        return JSONResponse(
            status_code=status.HTTP_409_CONFLICT,
            content=api_error(
                "MATCH_INPUT_CHANGED",
                str(error),
                details=[{"field": "match_id", "reason": error.match_id}],
            ),
        )
    except MatchAnalysisUnavailableError as error:
        response_status = {
            "MATCH_MODEL_INVALID_RESPONSE": status.HTTP_502_BAD_GATEWAY,
            "MATCH_MODEL_RATE_LIMITED": status.HTTP_503_SERVICE_UNAVAILABLE,
            "MATCH_MODEL_TIMEOUT": status.HTTP_504_GATEWAY_TIMEOUT,
        }[error.code]
        return JSONResponse(
            status_code=response_status,
            content=api_error(
                error.code,
                str(error),
                details=[{"field": "match_id", "reason": error.match_id}],
            ),
            headers=(
                {"Retry-After": "15"}
                if error.code == "MATCH_MODEL_RATE_LIMITED"
                else None
            ),
        )

    data = _to_match_detail(result)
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
    match_id: MatchIdentifier,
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

    data = _to_match_detail(result)
    return api_success(data.model_dump(mode="json"))


@router.post(
    "/{match_id}/archive",
    operation_id="archiveMatch",
    response_model=ArchiveResponse,
    responses={
        status.HTTP_404_NOT_FOUND: {"model": ErrorResponse},
        status.HTTP_409_CONFLICT: {"model": ErrorResponse},
    },
)
@require_workspace(Permission.ANALYSIS_RUN)
async def archive_match(
    request: Request,
    match_id: MatchIdentifier,
    service: FromDishka[MatchingService],
) -> Any:
    try:
        result = await service.archive_match(
            workspace=request.state.workspace_context, match_id=match_id
        )
    except MatchNotFoundError:
        return JSONResponse(
            status_code=status.HTTP_404_NOT_FOUND,
            content=api_error("MATCH_NOT_FOUND", "匹配记录不存在"),
        )
    except MatchArchiveConflictError as error:
        return JSONResponse(
            status_code=status.HTTP_409_CONFLICT,
            content=api_error("MATCH_ARCHIVE_CONFLICT", str(error)),
        )
    data = ArchiveData(
        resource_type="match", resource_id=result.match_id, status="archived"
    )
    return api_success(data.model_dump(mode="json"))


@router.post(
    "/{match_id}/unarchive",
    operation_id="unarchiveMatch",
    response_model=UnarchiveResponse,
    responses={status.HTTP_404_NOT_FOUND: {"model": ErrorResponse}},
)
@require_workspace(Permission.ANALYSIS_RUN)
async def unarchive_match(
    request: Request,
    match_id: MatchIdentifier,
    service: FromDishka[MatchingService],
) -> Any:
    try:
        result = await service.unarchive_match(
            workspace=request.state.workspace_context, match_id=match_id
        )
    except MatchNotFoundError:
        return JSONResponse(
            status_code=status.HTTP_404_NOT_FOUND,
            content=api_error("MATCH_NOT_FOUND", "匹配记录不存在"),
        )
    data = UnarchiveData(
        resource_type="match", resource_id=result.match_id, status="active"
    )
    return api_success(data.model_dump(mode="json"))


__all__ = [
    "archive_match",
    "create_match",
    "get_match",
    "list_matches",
    "router",
    "unarchive_match",
]
