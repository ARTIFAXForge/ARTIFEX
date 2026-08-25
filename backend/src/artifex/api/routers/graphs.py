from typing import Any

from dishka.integrations.fastapi import FromDishka
from fastapi import APIRouter, Query, status
from fastapi.responses import JSONResponse

from artifex.api.access import AccessControlledRoute, require_workspace
from artifex.api.responses import api_error, api_success
from artifex.api.schemas.data_source import ErrorResponse
from artifex.api.schemas.graph import (
    DashboardGraphData,
    DashboardGraphResponse,
    FieldGraphResponse,
    JobGraphResponse,
    SnapshotBuildResponse,
    SnapshotBuildResultData,
    SnapshotCreateRequest,
    SnapshotExportData,
    SnapshotExportResponse,
)
from artifex.ontology.graph_service import (
    FieldGraphNotFoundError,
    GraphService,
    GraphSnapshotNotFoundError,
    JobGraphNotFoundError,
)
from artifex.identity.permissions import Permission
from artifex.models.enums import JobLevel, SkillCategory


router = APIRouter(
    prefix="/graphs",
    tags=["graphs"],
    route_class=AccessControlledRoute,
)


validation_error_response = {
    status.HTTP_400_BAD_REQUEST: {
        "model": ErrorResponse,
        "description": "请求参数不合法",
    }
}


@router.get(
    "/jobs/{job_id}",
    operation_id="getJobGraph",
    response_model=JobGraphResponse,
    responses={
        **validation_error_response,
        status.HTTP_404_NOT_FOUND: {
            "model": ErrorResponse,
            "description": "岗位图谱不存在（岗位可能尚未发布或尚未同步）",
        },
    },
)
@require_workspace(Permission.CATALOG_READ)
async def get_job_graph(
    job_id: str,
    service: FromDishka[GraphService],
) -> Any:
    """查询指定岗位的能力图谱，包含技能、证据、来源和所属领域。"""
    try:
        graph = await service.get_job_graph(job_id)
    except JobGraphNotFoundError:
        return JSONResponse(
            status_code=status.HTTP_404_NOT_FOUND,
            content=api_error(
                "JOB_GRAPH_NOT_FOUND",
                f"岗位图谱不存在: {job_id}",
            ),
        )
    return api_success(graph)


@router.get(
    "/fields/{field}",
    operation_id="getFieldGraph",
    response_model=FieldGraphResponse,
    responses={
        **validation_error_response,
        status.HTTP_404_NOT_FOUND: {
            "model": ErrorResponse,
            "description": "领域图谱不存在（领域可能尚未发布或尚未同步）",
        },
    },
)
@require_workspace(Permission.CATALOG_READ)
async def get_field_graph(
    field: str,
    service: FromDishka[GraphService],
) -> Any:
    """查询指定领域的全景图谱，包含该领域下的全部岗位、技能、证据及来源。"""
    try:
        graph = await service.get_field_graph(field)
    except FieldGraphNotFoundError:
        return JSONResponse(
            status_code=status.HTTP_404_NOT_FOUND,
            content=api_error(
                "FIELD_GRAPH_NOT_FOUND",
                f"领域图谱不存在: {field}",
            ),
        )
    return api_success(graph)


@router.get(
    "/dashboard",
    operation_id="getDashboardGraph",
    response_model=DashboardGraphResponse,
    responses=validation_error_response,
)
@require_workspace(Permission.CATALOG_READ)
async def get_dashboard_graph(
    service: FromDishka[GraphService],
    field: str | None = Query(default=None, min_length=1, max_length=64),
    level: JobLevel | None = Query(default=None),
    category: SkillCategory | None = Query(default=None),
    job_limit: int = Query(default=80, ge=1, le=200),
    edge_limit: int = Query(default=400, ge=1, le=1000),
) -> Any:
    graph = await service.get_dashboard_graph(
        field=field,
        level=level.value if level is not None else None,
        category=category.value if category is not None else None,
        job_limit=job_limit,
        edge_limit=edge_limit,
    )
    data = DashboardGraphData.model_validate(graph)
    return api_success(data.model_dump(mode="json"))


@router.post(
    "/snapshots",
    operation_id="createGraphSnapshot",
    status_code=status.HTTP_201_CREATED,
    response_model=SnapshotBuildResponse,
    responses=validation_error_response,
)
@require_workspace(Permission.KNOWLEDGE_REBUILD)
async def build_graph_snapshot(
    payload: SnapshotCreateRequest,
    service: FromDishka[GraphService],
) -> Any:
    """
    构建图谱快照。

    - ``rebuild=true`` 时先从 PostgreSQL 重建 Neo4j 业务图谱，再序列化完整图数据
    - 默认 ``rebuild=false``，直接序列化当前 Neo4j 中的业务图谱
    - 快照以 JSONB 形式持久化到 ``graph_snapshots`` 表，可供后续导出
    """
    result = await service.build_snapshot(
        rebuild=payload.rebuild,
        label=payload.label,
    )
    data = SnapshotBuildResultData(
        snapshot_id=result.snapshot_id,
        job_count=result.job_count,
        skill_count=result.skill_count,
        field_count=result.field_count,
        evidence_count=result.evidence_count,
        source_count=result.source_count,
        edge_count=result.edge_count,
        created_at=result.created_at,
        rebuild_performed=result.rebuild_performed,
    )
    return api_success(data.model_dump(mode="json"))


@router.get(
    "/snapshots/{snapshot_id}/export",
    operation_id="exportGraphSnapshot",
    response_model=SnapshotExportResponse,
    responses={
        **validation_error_response,
        status.HTTP_404_NOT_FOUND: {
            "model": ErrorResponse,
            "description": "快照不存在",
        },
    },
)
@require_workspace(Permission.CATALOG_READ)
async def export_graph_snapshot(
    snapshot_id: str,
    service: FromDishka[GraphService],
) -> Any:
    """
    导出指定图谱快照的完整图数据（节点 + 边 + 统计信息）。

    返回的 ``nodes`` 和 ``edges`` 可直接用于前端可视化或离线分析工具。
    """
    try:
        export = await service.export_snapshot(snapshot_id)
    except GraphSnapshotNotFoundError:
        return JSONResponse(
            status_code=status.HTTP_404_NOT_FOUND,
            content=api_error(
                "SNAPSHOT_NOT_FOUND",
                f"图谱快照不存在: {snapshot_id}",
            ),
        )
    data = SnapshotExportData(
        snapshot_id=export.snapshot_id,
        label=export.label,
        created_at=export.created_at,
        nodes=export.nodes,
        edges=export.edges,
        stats={
            "job_count": export.stats["job_count"],
            "skill_count": export.stats["skill_count"],
            "field_count": export.stats["field_count"],
            "evidence_count": export.stats["evidence_count"],
            "source_count": export.stats["source_count"],
            "edge_count": export.stats["edge_count"],
        },
    )
    return api_success(data.model_dump(mode="json"))


__all__ = [
    "build_graph_snapshot",
    "export_graph_snapshot",
    "get_field_graph",
    "get_dashboard_graph",
    "get_job_graph",
    "router",
]
