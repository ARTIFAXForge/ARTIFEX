from typing import Annotated

from dishka.integrations.fastapi import FromDishka
from fastapi import APIRouter, Query, status
from pydantic import StringConstraints

from artifex.api.access import AccessControlledRoute, require_workspace
from artifex.api.responses import api_success
from artifex.api.schemas.audit import (
    AuditLogItem,
    AuditLogListResponse,
    AuditLogPage,
)
from artifex.api.schemas.data_source import ErrorResponse
from artifex.ontology.audit_service import AuditLogService
from artifex.identity.permissions import Permission


OptionalNonEmptyString = Annotated[
    str,
    StringConstraints(strip_whitespace=True, min_length=1),
]

router = APIRouter(
    prefix="/audit-logs",
    tags=["audit"],
    route_class=AccessControlledRoute,
)


@router.get(
    "",
    operation_id="listAuditLogs",
    response_model=AuditLogListResponse,
    responses={
        status.HTTP_400_BAD_REQUEST: {
            "model": ErrorResponse,
            "description": "请求参数不合法",
        }
    },
)
@require_workspace(Permission.AUDIT_READ)
async def list_audit_logs(
    service: FromDishka[AuditLogService],
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=20, ge=1, le=100),
    resource_type: OptionalNonEmptyString | None = Query(default=None),
    resource_id: OptionalNonEmptyString | None = Query(default=None),
) -> dict[str, object]:
    result = await service.list(
        page=page,
        page_size=page_size,
        resource_type=resource_type,
        resource_id=resource_id,
    )
    data = AuditLogPage(
        items=[AuditLogItem.model_validate(item) for item in result.items],
        page=result.page,
        page_size=result.page_size,
        total=result.total,
        has_next=result.has_next,
    )
    return api_success(data.model_dump(mode="json"))


__all__ = ["list_audit_logs", "router"]
