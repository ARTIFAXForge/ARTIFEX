from typing import Any

from dishka.integrations.fastapi import DishkaRoute, FromDishka
from fastapi import APIRouter, Query, status
from fastapi.responses import JSONResponse

from artifex.api.responses import api_error, api_success
from artifex.api.schemas.data_source import ErrorResponse
from artifex.api.schemas.skill import (
    CreateSkillRequest,
    MergeSkillsData,
    MergeSkillsRequest,
    MergeSkillsResponse,
    SkillItem,
    SkillListData,
    SkillListResponse,
    SkillMutationData,
    SkillMutationResponse,
)
from artifex.core.middleware import request_id_var
from artifex.models.enums import ReviewStatus, SkillCategory
from artifex.ontology.skill_service import (
    CreateSkillCommand,
    ListSkillsCommand,
    MergeSkillsCommand,
    SkillConflictError,
    SkillMergeInProgressError,
    SkillMergeConflictError,
    SkillNotFoundError,
    SkillService,
    SkillValidationError,
)


router = APIRouter(
    prefix="/skills",
    tags=["skills"],
    route_class=DishkaRoute,
)


@router.get(
    "",
    operation_id="listSkills",
    response_model=SkillListResponse,
    responses={
        status.HTTP_400_BAD_REQUEST: {
            "model": ErrorResponse,
            "description": "请求参数不合法",
        },
    },
)
async def list_skills(
    service: FromDishka[SkillService],
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=20, ge=1, le=100),
    keyword: str | None = None,
    category: SkillCategory | None = None,
    status_filter: ReviewStatus | None = Query(default=None, alias="status"),
) -> Any:
    result = await service.list_skills(
        ListSkillsCommand(
            page=page,
            page_size=page_size,
            keyword=keyword,
            category=str(category) if category is not None else None,
            status=str(status_filter) if status_filter is not None else None,
        )
    )
    data = SkillListData(
        items=[
            SkillItem(
                skill_id=row.skill.skill_id,
                skill_name=row.skill.name,
                normalized_name=row.skill.normalized_name,
                category=SkillCategory(row.skill.category),
                description=row.skill.description or "",
                aliases=list(row.aliases),
                status=ReviewStatus(row.skill.status),
                merged_into_skill_id=row.skill.merged_into_skill_id,
            )
            for row in result.items
        ],
        page=result.page,
        page_size=result.page_size,
        total=result.total,
        has_next=result.has_next,
    )
    return api_success(data.model_dump(mode="json"))


@router.post(
    "",
    operation_id="createSkill",
    response_model=SkillMutationResponse,
    status_code=status.HTTP_201_CREATED,
    responses={
        status.HTTP_400_BAD_REQUEST: {
            "model": ErrorResponse,
            "description": "请求参数不合法",
        },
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
        result = await service.create_skill(
            CreateSkillCommand(
                skill_name=payload.skill_name,
                category=str(payload.category),
                description=payload.description,
                aliases=payload.aliases,
            )
        )
    except SkillValidationError as error:
        return JSONResponse(
            status_code=status.HTTP_400_BAD_REQUEST,
            content=api_error("VALIDATION_ERROR", str(error)),
        )
    except SkillConflictError as error:
        return JSONResponse(
            status_code=status.HTTP_409_CONFLICT,
            content=api_error("SKILL_CONFLICT", str(error)),
        )

    data = SkillMutationData(
        skill_id=result.skill_id,
        status=ReviewStatus(result.status),
    )
    return JSONResponse(
        status_code=status.HTTP_201_CREATED,
        content=api_success(data.model_dump(mode="json")),
    )


@router.post(
    "/merge",
    operation_id="mergeSkills",
    response_model=MergeSkillsResponse,
    responses={
        status.HTTP_400_BAD_REQUEST: {
            "model": ErrorResponse,
            "description": "请求参数不合法",
        },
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
        result = await service.merge_skills(
            MergeSkillsCommand(
                target_skill_id=payload.target_skill_id,
                merged_skill_ids=payload.merged_skill_ids,
                reason=payload.reason,
                request_id=request_id_var.get() or None,
            )
        )
    except SkillValidationError as error:
        return JSONResponse(
            status_code=status.HTTP_400_BAD_REQUEST,
            content=api_error("VALIDATION_ERROR", str(error)),
        )
    except SkillNotFoundError as error:
        return JSONResponse(
            status_code=status.HTTP_404_NOT_FOUND,
            content=api_error("SKILL_NOT_FOUND", f"技能不存在: {error}"),
        )
    except SkillMergeInProgressError as error:
        return JSONResponse(
            status_code=status.HTTP_409_CONFLICT,
            content=api_error("SKILL_MERGE_IN_PROGRESS", str(error)),
        )
    except (SkillConflictError, SkillMergeConflictError) as error:
        return JSONResponse(
            status_code=status.HTTP_409_CONFLICT,
            content=api_error("SKILL_MERGE_CONFLICT", str(error)),
        )

    data = MergeSkillsData(
        target_skill_id=result.target_skill_id,
        merged_skill_ids=result.merged_skill_ids,
        status=result.status,
        migrated_alias_count=result.migrated_alias_count,
        migrated_relation_count=result.migrated_relation_count,
        migrated_evidence_count=result.migrated_evidence_count,
        collapsed_relation_count=result.collapsed_relation_count,
    )
    return api_success(data.model_dump(mode="json"))


__all__ = [
    "create_skill",
    "list_skills",
    "merge_skills",
    "router",
]
