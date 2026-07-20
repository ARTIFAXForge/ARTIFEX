from typing import Any

from dishka.integrations.fastapi import DishkaRoute, FromDishka
from fastapi import APIRouter, Query, status
from fastapi.responses import JSONResponse

from artifex.api.responses import api_error, api_success
from artifex.api.schemas.skill import (
    CreateSkillRequest,
    ErrorResponse,
    MergeSkillsRequest,
    MergeSkillsResponse,
    MergeSkillsResult,
    SkillListResponse,
    SkillMutation,
    SkillMutationResponse,
    SkillPage,
    SkillRead,
)
from artifex.models.enums import ReviewStatus, SkillCategory
from artifex.ontology.skill_service import (
    CreateSkillCommand,
    MergeSkillsCommand,
    SkillAliasConflictError,
    SkillAlreadyExistsError,
    SkillMergeConflictError,
    SkillNotFoundError,
    SkillService,
)


router = APIRouter(
    prefix="/skills",
    tags=["skills"],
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
    response_model=SkillListResponse,
    responses=validation_error_response,
)
async def list_skills(
    service: FromDishka[SkillService],
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=20, ge=1, le=100),
    keyword: str | None = None,
    category: SkillCategory | None = None,
    skill_status: ReviewStatus | None = Query(default=None, alias="status"),
) -> dict[str, object]:
    result = await service.list(
        page=page,
        page_size=page_size,
        keyword=keyword,
        category=category,
        status=skill_status,
    )
    data = SkillPage(
        items=[SkillRead.model_validate(item) for item in result.items],
        page=result.page,
        page_size=result.page_size,
        total=result.total,
        has_next=result.has_next,
    )
    return api_success(data.model_dump(mode="json"))


@router.post(
    "",
    status_code=status.HTTP_201_CREATED,
    response_model=SkillMutationResponse,
    responses={
        **validation_error_response,
        status.HTTP_409_CONFLICT: {
            "model": ErrorResponse,
            "description": "规范名称或别名已被其他技能占用",
        },
    },
)
async def create_skill(
    payload: CreateSkillRequest,
    service: FromDishka[SkillService],
) -> Any:
    try:
        result = await service.create(
            CreateSkillCommand(
                skill_name=payload.skill_name,
                category=payload.category,
                description=payload.description,
                aliases=payload.aliases,
            )
        )
    except SkillAlreadyExistsError:
        return JSONResponse(
            status_code=status.HTTP_409_CONFLICT,
            content=api_error(
                "SKILL_ALREADY_EXISTS",
                "规范名称或别名已被其他技能占用",
            ),
        )

    data = SkillMutation.model_validate(result)
    return api_success(data.model_dump(mode="json"))


@router.post(
    "/merge",
    response_model=MergeSkillsResponse,
    responses={
        **validation_error_response,
        status.HTTP_404_NOT_FOUND: {
            "model": ErrorResponse,
            "description": "技能不存在",
        },
        status.HTTP_409_CONFLICT: {
            "model": ErrorResponse,
            "description": "技能状态、别名或岗位技能关系发生合并冲突",
        },
    },
)
async def merge_skills(
    payload: MergeSkillsRequest,
    service: FromDishka[SkillService],
) -> Any:
    try:
        result = await service.merge(
            MergeSkillsCommand(
                target_skill_id=payload.target_skill_id,
                merged_skill_ids=payload.merged_skill_ids,
                reason=payload.reason,
            )
        )
    except SkillNotFoundError:
        return JSONResponse(
            status_code=status.HTTP_404_NOT_FOUND,
            content=api_error("SKILL_NOT_FOUND", "技能不存在"),
        )
    except (SkillAliasConflictError, SkillMergeConflictError):
        return JSONResponse(
            status_code=status.HTTP_409_CONFLICT,
            content=api_error("SKILL_MERGE_CONFLICT", "技能合并发生冲突"),
        )

    data = MergeSkillsResult.model_validate(result)
    return api_success(data.model_dump(mode="json"))

