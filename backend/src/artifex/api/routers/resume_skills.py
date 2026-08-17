from typing import Any

from dishka.integrations.fastapi import FromDishka
from fastapi import APIRouter, status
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
from artifex.identity.permissions import Permission
from artifex.ontology.resume_skill_service import (
    ResumeSkillNotFoundError,
    ResumeSkillService,
    ResumeSkillTransitionError,
)


router = APIRouter(
    prefix="/resume-skills",
    tags=["resume-skills"],
    route_class=AccessControlledRoute,
)


@router.post(
    "/{resume_skill_id}/archive",
    operation_id="archiveResumeSkill",
    response_model=ArchiveResponse,
    responses={status.HTTP_404_NOT_FOUND: {"model": ErrorResponse}},
)
@require_workspace(Permission.DATA_MANAGE)
async def archive_resume_skill(
    resume_skill_id: str,
    service: FromDishka[ResumeSkillService],
) -> Any:
    try:
        result = await service.archive(resume_skill_id)
    except ResumeSkillNotFoundError:
        return JSONResponse(
            status_code=status.HTTP_404_NOT_FOUND,
            content=api_error("RESUME_SKILL_NOT_FOUND", "简历技能不存在"),
        )
    data = ArchiveData(
        resource_type="resume_skill",
        resource_id=result.resume_skill_id,
        status="archived",
    )
    return api_success(data.model_dump(mode="json"))


@router.post(
    "/{resume_skill_id}/unarchive",
    operation_id="unarchiveResumeSkill",
    response_model=UnarchiveResponse,
    responses={
        status.HTTP_404_NOT_FOUND: {"model": ErrorResponse},
        status.HTTP_409_CONFLICT: {"model": ErrorResponse},
    },
)
@require_workspace(Permission.DATA_MANAGE)
async def unarchive_resume_skill(
    resume_skill_id: str,
    service: FromDishka[ResumeSkillService],
) -> Any:
    try:
        result = await service.unarchive(resume_skill_id)
    except ResumeSkillNotFoundError:
        return JSONResponse(
            status_code=status.HTTP_404_NOT_FOUND,
            content=api_error("RESUME_SKILL_NOT_FOUND", "简历技能不存在"),
        )
    except ResumeSkillTransitionError as error:
        return JSONResponse(
            status_code=status.HTTP_409_CONFLICT,
            content=api_error("RESUME_SKILL_INVALID_TRANSITION", str(error)),
        )
    data = UnarchiveData(
        resource_type="resume_skill",
        resource_id=result.resume_skill_id,
        status="active",
    )
    return api_success(data.model_dump(mode="json"))


__all__ = ["archive_resume_skill", "router", "unarchive_resume_skill"]
