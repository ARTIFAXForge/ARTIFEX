from typing import Annotated, Any

from dishka.integrations.fastapi import DishkaRoute, FromDishka
from fastapi import APIRouter, Query, status
from fastapi.responses import JSONResponse

from artifex.api.responses import api_error, api_success
from artifex.api.schemas.data_source import ErrorResponse
from artifex.api.schemas.resume_skill_review import (
    ApproveResumeSkillCandidateRequest,
    RejectResumeSkillCandidateRequest,
    ResumeSkillCandidateListResponse,
    ResumeSkillCandidateResponse,
    ResumeSkillReviewCandidate,
    ResumeSkillReviewCandidatePage,
)
from artifex.core.middleware import request_id_var
from artifex.models.resume import ResumeSkillReviewStatus
from artifex.ontology.resume_skill_review import (
    ApproveResumeSkillCandidateCommand,
    RejectResumeSkillCandidateCommand,
    ResumeSkillReviewCandidateNotFoundError,
    ResumeSkillReviewConflictError,
    ResumeSkillReviewService,
)


router = APIRouter(
    prefix="/resume-skill-candidates",
    tags=["resumes"],
    route_class=DishkaRoute,
)

validation_error_response = {
    status.HTTP_400_BAD_REQUEST: {
        "model": ErrorResponse,
        "description": "请求参数不合法",
    }
}


@router.get(
    "",
    operation_id="listResumeSkillCandidates",
    response_model=ResumeSkillCandidateListResponse,
    responses=validation_error_response,
)
async def list_resume_skill_candidates(
    service: FromDishka[ResumeSkillReviewService],
    status_filter: Annotated[
        ResumeSkillReviewStatus | None,
        Query(alias="status"),
    ] = None,
    page: Annotated[int, Query(ge=1)] = 1,
    page_size: Annotated[int, Query(ge=1, le=100)] = 20,
) -> Any:
    result = await service.list_candidates(
        page=page,
        page_size=page_size,
        status=status_filter,
    )
    data = ResumeSkillReviewCandidatePage(
        items=[
            ResumeSkillReviewCandidate.model_validate(item) for item in result.items
        ],
        page=result.page,
        page_size=result.page_size,
        total=result.total,
        has_next=result.has_next,
    )
    return api_success(data.model_dump(mode="json"))


@router.post(
    "/{candidate_id}/approve",
    operation_id="approveResumeSkillCandidate",
    response_model=ResumeSkillCandidateResponse,
    responses={
        **validation_error_response,
        status.HTTP_404_NOT_FOUND: {"model": ErrorResponse},
        status.HTTP_409_CONFLICT: {"model": ErrorResponse},
    },
)
async def approve_resume_skill_candidate(
    candidate_id: str,
    payload: ApproveResumeSkillCandidateRequest,
    service: FromDishka[ResumeSkillReviewService],
) -> Any:
    try:
        result = await service.approve(
            ApproveResumeSkillCandidateCommand(
                candidate_id=candidate_id,
                canonical_name=payload.canonical_name,
                category=payload.category.value,
                aliases=tuple(payload.aliases),
                description=payload.description,
                actor_id=payload.actor_id,
                note=payload.note,
                request_id=request_id_var.get() or None,
            )
        )
    except ResumeSkillReviewCandidateNotFoundError:
        return JSONResponse(
            status_code=status.HTTP_404_NOT_FOUND,
            content=api_error("RESUME_SKILL_CANDIDATE_NOT_FOUND", "候选技能不存在"),
        )
    except ResumeSkillReviewConflictError as error:
        return JSONResponse(
            status_code=status.HTTP_409_CONFLICT,
            content=api_error("RESUME_SKILL_REVIEW_CONFLICT", str(error)),
        )
    data = ResumeSkillReviewCandidate.model_validate(result)
    return api_success(data.model_dump(mode="json"))


@router.post(
    "/{candidate_id}/reject",
    operation_id="rejectResumeSkillCandidate",
    response_model=ResumeSkillCandidateResponse,
    responses={
        **validation_error_response,
        status.HTTP_404_NOT_FOUND: {"model": ErrorResponse},
        status.HTTP_409_CONFLICT: {"model": ErrorResponse},
    },
)
async def reject_resume_skill_candidate(
    candidate_id: str,
    payload: RejectResumeSkillCandidateRequest,
    service: FromDishka[ResumeSkillReviewService],
) -> Any:
    try:
        result = await service.reject(
            RejectResumeSkillCandidateCommand(
                candidate_id=candidate_id,
                actor_id=payload.actor_id,
                note=payload.note,
                request_id=request_id_var.get() or None,
            )
        )
    except ResumeSkillReviewCandidateNotFoundError:
        return JSONResponse(
            status_code=status.HTTP_404_NOT_FOUND,
            content=api_error("RESUME_SKILL_CANDIDATE_NOT_FOUND", "候选技能不存在"),
        )
    except ResumeSkillReviewConflictError as error:
        return JSONResponse(
            status_code=status.HTTP_409_CONFLICT,
            content=api_error("RESUME_SKILL_REVIEW_CONFLICT", str(error)),
        )
    data = ResumeSkillReviewCandidate.model_validate(result)
    return api_success(data.model_dump(mode="json"))


__all__ = [
    "approve_resume_skill_candidate",
    "list_resume_skill_candidates",
    "reject_resume_skill_candidate",
    "router",
]
