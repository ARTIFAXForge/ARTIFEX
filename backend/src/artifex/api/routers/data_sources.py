from typing import Any

from dishka.integrations.fastapi import FromDishka
from fastapi import APIRouter, Query, Response, status
from fastapi.responses import JSONResponse

from artifex.api.access import AccessControlledRoute, require_workspace
from artifex.api.responses import api_error, api_success
from artifex.api.schemas.data_source import (
    CreateDataSourceRequest,
    DataSourceLifecycleResponse,
    DataSourceLifecycleResult as DataSourceLifecycleData,
    DataSourceListResponse,
    DataSourcePage,
    DataSourceRead,
    DataSourceResponse,
    ErrorResponse,
    UpdateDataSourceRequest,
)
from artifex.models.data_source import SourceType
from artifex.ingestion.data_source_service import (
    CreateDataSourceCommand,
    CreateDataSourceEndpointCommand,
    DataSourceAlreadyExistsError,
    DataSourceNotFoundError,
    DataSourceService,
    DataSourceTransitionError,
    UpdateDataSourceCommand,
    UpdateDataSourceEndpointCommand,
)
from artifex.identity.permissions import Permission


router = APIRouter(
    prefix="/data-sources",
    tags=["data-sources"],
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
    operation_id="listDataSources",
    response_model=DataSourceListResponse,
    responses=validation_error_response,
)
@require_workspace(Permission.DATA_READ)
async def list_data_sources(
    service: FromDishka[DataSourceService],
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=20, ge=1, le=100),
    source_type: SourceType | None = None,
) -> dict[str, object]:
    """Return a filtered, paginated list of data sources."""
    result = await service.list(
        page=page,
        page_size=page_size,
        source_type=source_type,
    )
    data = DataSourcePage(
        items=[DataSourceRead.model_validate(item) for item in result.items],
        page=result.page,
        page_size=result.page_size,
        total=result.total,
        has_next=result.has_next,
    )
    return api_success(data.model_dump(mode="json"))


@router.post(
    "",
    operation_id="createDataSource",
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
@require_workspace(Permission.DATA_MANAGE)
async def create_data_source(
    payload: CreateDataSourceRequest,
    service: FromDishka[DataSourceService],
) -> Any:
    """Register a new data source."""
    try:
        item = await service.create(
            CreateDataSourceCommand(
                name=payload.name,
                source_type=payload.source_type,
                base_url=str(payload.base_url)
                if payload.base_url is not None
                else None,
                license=payload.license,
                trust_level=payload.trust_level,
                description=payload.description,
                allowed_domains=tuple(payload.allowed_domains),
                crawl_enabled=payload.crawl_enabled,
                crawl_interval_seconds=payload.crawl_interval_seconds,
                endpoints=tuple(
                    CreateDataSourceEndpointCommand(
                        name=endpoint.name,
                        url=str(endpoint.url),
                        endpoint_type=endpoint.endpoint_type,
                        fetch_mode=endpoint.fetch_mode,
                        scope_json=endpoint.scope,
                        priority=endpoint.priority,
                        enabled=endpoint.enabled,
                    )
                    for endpoint in payload.endpoints
                ),
            )
        )
    except ValueError as error:
        return JSONResponse(
            status_code=status.HTTP_400_BAD_REQUEST,
            content=api_error("DATA_SOURCE_CRAWL_CONFIG_INVALID", str(error)),
        )
    except DataSourceAlreadyExistsError:
        return JSONResponse(
            status_code=status.HTTP_409_CONFLICT,
            content=api_error(
                "DATA_SOURCE_ALREADY_EXISTS",
                "同名且同类型的数据源已存在",
            ),
        )

    data = DataSourceRead.model_validate(item)
    return api_success(data.model_dump(mode="json"))


@router.put(
    "/{source_id}",
    operation_id="updateDataSource",
    response_model=DataSourceResponse,
    responses={
        **validation_error_response,
        status.HTTP_404_NOT_FOUND: {"model": ErrorResponse},
        status.HTTP_409_CONFLICT: {"model": ErrorResponse},
    },
)
@require_workspace(Permission.DATA_MANAGE)
async def update_data_source(
    source_id: str,
    payload: UpdateDataSourceRequest,
    service: FromDishka[DataSourceService],
) -> Any:
    """Replace all user-editable data-source fields and endpoint settings."""

    try:
        item = await service.update(
            source_id,
            UpdateDataSourceCommand(
                name=payload.name,
                source_type=payload.source_type,
                base_url=(
                    str(payload.base_url) if payload.base_url is not None else None
                ),
                license=payload.license,
                trust_level=payload.trust_level,
                description=payload.description,
                allowed_domains=tuple(payload.allowed_domains),
                crawl_enabled=payload.crawl_enabled,
                crawl_interval_seconds=payload.crawl_interval_seconds,
                endpoints=tuple(
                    UpdateDataSourceEndpointCommand(
                        endpoint_id=endpoint.endpoint_id,
                        name=endpoint.name,
                        url=str(endpoint.url),
                        endpoint_type=endpoint.endpoint_type,
                        fetch_mode=endpoint.fetch_mode,
                        scope_json=endpoint.scope,
                        priority=endpoint.priority,
                        enabled=endpoint.enabled,
                    )
                    for endpoint in payload.endpoints
                ),
            ),
        )
    except DataSourceNotFoundError:
        return JSONResponse(
            status_code=status.HTTP_404_NOT_FOUND,
            content=api_error("DATA_SOURCE_NOT_FOUND", "数据源不存在"),
        )
    except ValueError as error:
        return JSONResponse(
            status_code=status.HTTP_400_BAD_REQUEST,
            content=api_error("DATA_SOURCE_CRAWL_CONFIG_INVALID", str(error)),
        )
    except DataSourceAlreadyExistsError:
        return JSONResponse(
            status_code=status.HTTP_409_CONFLICT,
            content=api_error(
                "DATA_SOURCE_ALREADY_EXISTS",
                "同名且同类型的数据源或入口已存在",
            ),
        )
    return api_success(DataSourceRead.model_validate(item).model_dump(mode="json"))


def _lifecycle_response(result: Any) -> dict[str, object]:
    data = DataSourceLifecycleData.model_validate(result)
    return api_success(data.model_dump(mode="json"))


@router.post(
    "/{source_id}/archive",
    operation_id="archiveDataSource",
    response_model=DataSourceLifecycleResponse,
    responses={status.HTTP_404_NOT_FOUND: {"model": ErrorResponse}},
)
@require_workspace(Permission.DATA_MANAGE)
async def archive_data_source(
    source_id: str,
    service: FromDishka[DataSourceService],
) -> Any:
    try:
        result = await service.archive(source_id)
    except DataSourceNotFoundError:
        return JSONResponse(
            status_code=status.HTTP_404_NOT_FOUND,
            content=api_error("DATA_SOURCE_NOT_FOUND", "数据源不存在"),
        )
    return _lifecycle_response(result)


@router.post(
    "/{source_id}/unarchive",
    operation_id="unarchiveDataSource",
    response_model=DataSourceLifecycleResponse,
    responses={
        status.HTTP_404_NOT_FOUND: {"model": ErrorResponse},
        status.HTTP_409_CONFLICT: {"model": ErrorResponse},
    },
)
@require_workspace(Permission.DATA_MANAGE)
async def unarchive_data_source(
    source_id: str,
    service: FromDishka[DataSourceService],
) -> Any:
    try:
        result = await service.unarchive(source_id)
    except DataSourceNotFoundError:
        return JSONResponse(
            status_code=status.HTTP_404_NOT_FOUND,
            content=api_error("DATA_SOURCE_NOT_FOUND", "数据源不存在"),
        )
    except DataSourceTransitionError as error:
        return JSONResponse(
            status_code=status.HTTP_409_CONFLICT,
            content=api_error("DATA_SOURCE_INVALID_TRANSITION", str(error)),
        )
    return _lifecycle_response(result)


@router.delete(
    "/{source_id}",
    operation_id="deleteDataSource",
    status_code=status.HTTP_204_NO_CONTENT,
    response_class=Response,
    response_model=None,
    responses={status.HTTP_404_NOT_FOUND: {"model": ErrorResponse}},
)
@require_workspace(Permission.DATA_MANAGE)
async def delete_data_source(
    source_id: str,
    service: FromDishka[DataSourceService],
) -> Response:
    try:
        await service.delete(source_id)
    except DataSourceNotFoundError:
        return JSONResponse(
            status_code=status.HTTP_404_NOT_FOUND,
            content=api_error("DATA_SOURCE_NOT_FOUND", "数据源不存在"),
        )
    return Response(status_code=status.HTTP_204_NO_CONTENT)
