from typing import Any

from dishka.integrations.fastapi import FromDishka
from fastapi import APIRouter, HTTPException, Query, Request, status
from fastapi.responses import JSONResponse

from artifex.api.access import AccessControlledRoute, require_workspace
from artifex.api.responses import api_error, api_success
from artifex.api.schemas.data_source import ErrorResponse
from artifex.api.schemas.review import (
    ReviewItem,
    ReviewItemListResponse,
    ReviewItemPage,
    ReviewTransitionData,
    ReviewTransitionRequest,
    ReviewTransitionResponse,
)
from artifex.core.middleware import request_id_var
from artifex.identity.permissions import Permission, role_has_permission
from artifex.identity.types import Principal, WorkspaceContext
from artifex.models.enums import ReviewAction, ReviewResourceType, ReviewStatus
from artifex.ontology.review_workflow import (
    ReviewItemNotFoundError,
    ReviewNoteRequiredError,
    ReviewStatusConflictError,
    ReviewTransitionCommand,
    ReviewTransitionConflictError,
    ReviewWorkflowService,
)


router = APIRouter(
    prefix="/review-items",
    tags=["review"],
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
    operation_id="listReviewItems",
    response_model=ReviewItemListResponse,
    responses=validation_error_response,
)
@require_workspace(Permission.CATALOG_READ)
async def list_review_items(
    service: FromDishka[ReviewWorkflowService],
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=20, ge=1, le=100),
    resource_type: ReviewResourceType | None = Query(default=None),
    status_filter: ReviewStatus | None = Query(default=None, alias="status"),
) -> dict[str, object]:
    result = await service.list_items(
        page=page,
        page_size=page_size,
        resource_type=resource_type,
        status=status_filter,
    )
    data = ReviewItemPage(
        items=[
            ReviewItem(
                resource_type=item.resource_type,
                resource_id=item.resource_id,
                title=item.title,
                status=item.status,
                created_at=item.created_at,
                allowed_actions=list(item.allowed_actions),
            )
            for item in result.items
        ],
        page=result.page,
        page_size=result.page_size,
        total=result.total,
        has_next=result.has_next,
    )
    return api_success(data.model_dump(mode="json"))


@router.post(
    "/{resource_type}/{resource_id}/transitions",
    operation_id="transitionReviewItem",
    response_model=ReviewTransitionResponse,
    responses={
        **validation_error_response,
        status.HTTP_404_NOT_FOUND: {
            "model": ErrorResponse,
            "description": "审核资源不存在",
        },
        status.HTTP_409_CONFLICT: {
            "model": ErrorResponse,
            "description": "资源状态已变化或迁移不合法",
        },
    },
)
@require_workspace(
    Permission.CATALOG_EDIT,
    Permission.CATALOG_REVIEW,
    any_permission=True,
)
async def transition_review_item(
    resource_type: ReviewResourceType,
    resource_id: str,
    payload: ReviewTransitionRequest,
    request: Request,
    service: FromDishka[ReviewWorkflowService],
) -> Any:
    principal: Principal = request.state.principal
    workspace: WorkspaceContext = request.state.workspace_context
    required_permission = (
        Permission.CATALOG_REVIEW
        if payload.action in {ReviewAction.APPROVE, ReviewAction.REJECT}
        else Permission.CATALOG_EDIT
    )
    if not role_has_permission(
        workspace.role,
        required_permission,
        reviewer_can_run_agent=workspace.reviewer_can_run_agent,
    ):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="当前角色不能执行该审核状态迁移",
        )
    try:
        result = await service.transition(
            ReviewTransitionCommand(
                resource_type=resource_type,
                resource_id=resource_id,
                action=payload.action,
                expected_status=payload.expected_status,
                actor_id=principal.actor_id,
                note=payload.note,
                request_id=request_id_var.get() or None,
                actor_type=principal.audit_actor_type,
            )
        )
    except ReviewItemNotFoundError:
        return JSONResponse(
            status_code=status.HTTP_404_NOT_FOUND,
            content=api_error("REVIEW_ITEM_NOT_FOUND", "审核资源不存在"),
        )
    except ReviewNoteRequiredError as error:
        return JSONResponse(
            status_code=status.HTTP_400_BAD_REQUEST,
            content=api_error("REVIEW_NOTE_REQUIRED", str(error)),
        )
    except ReviewStatusConflictError as error:
        return JSONResponse(
            status_code=status.HTTP_409_CONFLICT,
            content=api_error("REVIEW_STATUS_CONFLICT", str(error)),
        )
    except ReviewTransitionConflictError as error:
        return JSONResponse(
            status_code=status.HTTP_409_CONFLICT,
            content=api_error("REVIEW_TRANSITION_CONFLICT", str(error)),
        )

    data = ReviewTransitionData(
        resource_type=result.resource_type,
        resource_id=result.resource_id,
        action=result.action,
        from_status=result.from_status,
        status=result.status,
        allowed_actions=list(result.allowed_actions),
        audit_id=result.audit_id,
    )
    return api_success(data.model_dump(mode="json"))


__all__ = ["list_review_items", "router", "transition_review_item"]
