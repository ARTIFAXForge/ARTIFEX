from typing import Any

from dishka.integrations.fastapi import DishkaRoute, FromDishka
from fastapi import APIRouter, Query, status
from fastapi.responses import JSONResponse

from artifex.api.responses import api_error, api_success
from artifex.api.schemas.data_source import ErrorResponse
from artifex.api.schemas.field import FieldCode
from artifex.api.schemas.graph import (
    CreateGraphSnapshotRequest,
    Graph,
    GraphExport,
    GraphExportFormat,
    GraphExportResponse,
    GraphLevel,
    GraphResponse,
    GraphSnapshotCreated,
    GraphSnapshotCreatedResponse,
    GraphView,
)
from artifex.graph.service import (
    GraphNotFoundError,
    GraphService,
    GraphSnapshotNotFoundError,
)


router = APIRouter(
    prefix="/graphs",
    tags=["graphs"],
    route_class=DishkaRoute,
)

validation_error_response = {
    status.HTTP_400_BAD_REQUEST: {
        "model": ErrorResponse,
        "description": "请求参数不合法",
    }
}
not_found_response = {
    status.HTTP_404_NOT_FOUND: {
        "model": ErrorResponse,
        "description": "图谱或快照不存在",
    }
}


def _graph_not_found(message: str) -> JSONResponse:
    return JSONResponse(
        status_code=status.HTTP_404_NOT_FOUND,
        content=api_error("GRAPH_NOT_FOUND", message),
    )


@router.get(
    "/jobs/{job_id}",
    operation_id="getJobGraph",
    response_model=GraphResponse,
    responses={**validation_error_response, **not_found_response},
)
async def get_job_graph(
    job_id: str,
    service: FromDishka[GraphService],
    view: GraphView = Query(default=GraphView.SKILL),
    level: GraphLevel = Query(default=GraphLevel.SKILL_POINT),
) -> Any:
    try:
        result = await service.get_job_graph(
            job_id,
            view=view.value,
            level=level.value,
        )
    except GraphNotFoundError:
        return _graph_not_found("岗位图谱不存在")
    data = Graph.model_validate(result)
    return api_success(data.model_dump(mode="json", exclude_none=True))


@router.get(
    "/fields/{field}",
    operation_id="getFieldGraph",
    response_model=GraphResponse,
    responses={**validation_error_response, **not_found_response},
)
async def get_field_graph(
    field: FieldCode,
    service: FromDishka[GraphService],
    view: GraphView = Query(default=GraphView.SKILL),
    level: GraphLevel = Query(default=GraphLevel.SKILL_POINT),
) -> Any:
    try:
        result = await service.get_field_graph(
            field,
            view=view.value,
            level=level.value,
        )
    except GraphNotFoundError:
        return _graph_not_found("领域图谱不存在")
    data = Graph.model_validate(result)
    return api_success(data.model_dump(mode="json", exclude_none=True))


@router.post(
    "/snapshots",
    operation_id="createGraphSnapshot",
    status_code=status.HTTP_201_CREATED,
    response_model=GraphSnapshotCreatedResponse,
    responses={**validation_error_response, **not_found_response},
)
async def create_graph_snapshot(
    payload: CreateGraphSnapshotRequest,
    service: FromDishka[GraphService],
) -> Any:
    try:
        snapshot_id = await service.create_snapshot(
            field=payload.field,
            source_ids=payload.source_ids,
            include_statuses=[item.value for item in payload.include_statuses],
            snapshot_note=payload.snapshot_note,
        )
    except GraphNotFoundError:
        return _graph_not_found("指定条件下没有可构建快照的领域图谱")
    data = GraphSnapshotCreated(
        snapshot_id=snapshot_id,
        status="succeeded",
    )
    return api_success(data.model_dump(mode="json"))


@router.get(
    "/snapshots/{snapshot_id}/export",
    operation_id="exportGraphSnapshot",
    response_model=GraphExportResponse,
    responses={**validation_error_response, **not_found_response},
)
async def export_graph_snapshot(
    snapshot_id: str,
    service: FromDishka[GraphService],
    export_format: GraphExportFormat = Query(
        default=GraphExportFormat.JSON,
        alias="format",
    ),
) -> Any:
    try:
        result = await service.export_snapshot(snapshot_id, export_format.value)
    except GraphSnapshotNotFoundError:
        return _graph_not_found("图谱快照不存在")
    data = GraphExport(
        snapshot_id=result.snapshot_id,
        format=GraphExportFormat(result.format),
        download_url=result.download_url,
        expires_at=result.expires_at,
    )
    return api_success(data.model_dump(mode="json"))


__all__ = [
    "create_graph_snapshot",
    "export_graph_snapshot",
    "get_field_graph",
    "get_job_graph",
    "router",
]
