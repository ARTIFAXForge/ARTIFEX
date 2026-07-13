from typing import Any

from dishka.integrations.fastapi import DishkaRoute, FromDishka
from fastapi import APIRouter, Query, status
from fastapi.responses import JSONResponse
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from artifex.api.responses import api_error, api_success
from artifex.api.schemas.data_source import (
    CreateDataSourceRequest,
    DataSourceListResponse,
    DataSourcePage,
    DataSourceRead,
    DataSourceResponse,
    ErrorResponse,
)
from artifex.models.data_source import SourceType
from artifex.storage.postgres.data_sources import DataSourceRepository


router = APIRouter(
    prefix="/data-sources",
    tags=["data-sources"],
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
    response_model=DataSourceListResponse,
    responses=validation_error_response,
)
async def list_data_sources(
    session: FromDishka[AsyncSession],
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=20, ge=1, le=100),
    source_type: SourceType | None = None,
) -> dict[str, object]:
    """Return a filtered, paginated list of data sources."""
    items, total = await DataSourceRepository(session).list(
        page=page,
        page_size=page_size,
        source_type=source_type,
    )
    data = DataSourcePage(
        items=[DataSourceRead.model_validate(item) for item in items],
        page=page,
        page_size=page_size,
        total=total,
        has_next=page * page_size < total,
    )
    return api_success(data.model_dump(mode="json"))


@router.post(
    "",
    status_code=status.HTTP_201_CREATED,
    response_model=DataSourceResponse,
    responses={
        **validation_error_response,
        status.HTTP_409_CONFLICT: {
            "model": ErrorResponse,
            "description": "同名且同类型的数据源已存在",
        },
    },
)
async def create_data_source(
    payload: CreateDataSourceRequest,
    session: FromDishka[AsyncSession],
) -> Any:
    """Register a new data source."""
    try:
        item = await DataSourceRepository(session).create(payload)
    except IntegrityError:
        await session.rollback()
        return JSONResponse(
            status_code=status.HTTP_409_CONFLICT,
            content=api_error(
                "DATA_SOURCE_ALREADY_EXISTS",
                "同名且同类型的数据源已存在",
            ),
        )

    data = DataSourceRead.model_validate(item)
    return api_success(data.model_dump(mode="json"))
