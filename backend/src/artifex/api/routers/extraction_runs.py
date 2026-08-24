from dishka.integrations.fastapi import FromDishka
from fastapi import APIRouter, Query, status

from artifex.api.access import AccessControlledRoute, require_workspace
from artifex.api.responses import api_success
from artifex.api.schemas.data_source import ErrorResponse
from artifex.api.schemas.extraction import (
    ExtractionRunClearResponse,
    ExtractionRunClearResult,
    ExtractionRunListItem,
    ExtractionRunListResponse,
    ExtractionRunPage,
)
from artifex.identity.permissions import Permission
from artifex.models.extraction import ExtractionStatus
from artifex.ontology.extraction_run_service import ExtractionRunQueryService


router = APIRouter(
    prefix="/extraction-runs",
    tags=["extraction"],
    route_class=AccessControlledRoute,
)


@router.get(
    "",
    operation_id="listExtractionRuns",
    response_model=ExtractionRunListResponse,
    responses={
        status.HTTP_400_BAD_REQUEST: {
            "model": ErrorResponse,
            "description": "请求参数不合法",
        }
    },
)
@require_workspace(Permission.CATALOG_READ)
async def list_extraction_runs(
    service: FromDishka[ExtractionRunQueryService],
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=20, ge=1, le=100),
    run_status: ExtractionStatus | None = Query(default=None, alias="status"),
    keyword: str | None = Query(default=None, min_length=1, max_length=200),
) -> dict[str, object]:
    result = await service.list_runs(
        page=page,
        page_size=page_size,
        status=run_status,
        keyword=keyword,
    )
    data = ExtractionRunPage(
        items=[
            ExtractionRunListItem.model_validate(item, from_attributes=True)
            for item in result.items
        ],
        page=result.page,
        page_size=result.page_size,
        total=result.total,
        has_next=result.has_next,
    )
    return api_success(data.model_dump(mode="json"))


@router.delete(
    "",
    operation_id="clearExtractionRuns",
    response_model=ExtractionRunClearResponse,
)
@require_workspace(Permission.DATA_MANAGE)
async def clear_extraction_runs(
    service: FromDishka[ExtractionRunQueryService],
) -> dict[str, object]:
    result = await service.clear_runs()
    data = ExtractionRunClearResult(
        deleted_count=result.deleted_count,
        deleted_at=result.deleted_at,
    )
    return api_success(data.model_dump(mode="json"))


__all__ = ["router"]
