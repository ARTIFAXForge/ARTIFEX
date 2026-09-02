from datetime import datetime
from hashlib import sha256
from typing import Any, Literal

from dishka.integrations.fastapi import FromDishka
from fastapi import APIRouter, Query, Request, Response, status
from fastapi.responses import JSONResponse

from artifex.api.access import AccessControlledRoute, require_workspace
from artifex.api.responses import api_error, api_success
from artifex.api.schemas.data_source import ErrorResponse
from artifex.api.schemas.graph import (
    DashboardEdgePriority,
    DashboardGraphData,
    DashboardGraphResponse,
    GraphFacetName,
    GraphFacetsData,
    GraphFacetsResponse,
    GraphFreshnessData,
    GraphFreshnessResponse,
    GraphFreshnessSnapshotRef,
    GraphNeighborOrderBy,
    GraphNeighborsData,
    GraphNeighborsResponse,
    GraphNodeKind,
    GraphSearchNodeKind,
    GraphNodeSearchData,
    GraphNodeSearchResponse,
    GraphProjectionFailureItem,
    GraphRelType,
    FieldGraphResponse,
    JobGraphResponse,
    SkillHubData,
    SkillHubResponse,
    SnapshotBuildResponse,
    SnapshotBuildResultData,
    SnapshotComposition,
    SnapshotCreateRequest,
    SnapshotDetailData,
    SnapshotDetailResponse,
    SnapshotExportData,
    SnapshotExportInclude,
    SnapshotExportPage,
    SnapshotExportPart,
    SnapshotExportResponse,
    SnapshotListData,
    SnapshotListResponse,
    SnapshotNodeKindShare,
    SnapshotRelTypeShare,
    SnapshotSummary,
)
from artifex.core.middleware import request_id_var
from artifex.ontology.graph_service import (
    FieldGraphNotFoundError,
    GraphNodeCursorError,
    GraphNodeNotFoundError,
    GraphService,
    GraphSnapshotBuildingError,
    GraphSnapshotCursorError,
    GraphSnapshotNotFoundError,
    JobGraphNotFoundError,
    SNAPSHOT_SENSITIVE_FIELDS,
    SkillHubNotFoundError,
    SnapshotSummary as SnapshotSummaryView,
)
from artifex.identity.permissions import Permission, role_has_permission
from artifex.identity.types import Principal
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

# 前端已加载节点集的上限：超过这个量说明该走快照导出而不是增量展开。
MAX_EXCLUDE_NODE_IDS = 500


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
    edge_priority: DashboardEdgePriority = Query(default="semantic"),
    per_job_edge_floor: int = Query(default=3, ge=0, le=20),
    job_offset: int = Query(default=0, ge=0),
) -> Any:
    """
    Dashboard 全景图：有界的岗位 / 领域 / 技能节点与它们之间的边，不含证据正文。

    **``category`` 的真实语义**：它筛的是「至少拥有一个该类目技能的岗位」的**全量**
    岗位集合，不是「只含该类目技能的子图」。命中的岗位会连同它在该类目下的技能边
    一起返回；同一岗位在别的类目下的技能边不在本次结果内。

    **截断不会伪造图形**：
    - 边按语义优先级排序（``requires`` > ``belongs_to_field`` > ``prefers``），
      不再按字母序 —— 字母序会把最重要的硬技能边排到最后并整体截掉，前端因此
      收到一张「这些岗位没有硬技能要求」的假图
    - ``per_job_edge_floor`` 给每个返回岗位保底若干条技能边，杜绝排序靠后的岗位
      一条技能边都拿不到；保底额度受 ``edge_limit`` 约束，不会反过来撑爆上限
    - ``job_offset`` 把纯截断升级为可分页窗口，超出上限的岗位不再永久不可达
    - **孤立岗位一律保留**。隐藏它们会制造「这个领域没有这些岗位」的更严重误读；
      节点上的 ``truncated_edge_count`` / ``has_more_neighbors`` 告诉前端还差多少
      条边，展开走 GET /graphs/nodes/{node_id}/neighbors

    ``truncation`` 给出四个维度（jobs / edges / skills / fields）的返回量与总量，
    ``edges.by_edge_type`` 还能看出某一类边是否被整体截掉。``cache`` 说明 ``as_of``
    是否来自缓存条目 —— 命中 5 分钟缓存时 ``as_of`` 是旧值，``cache.hit=true``。
    """
    graph = await service.get_dashboard_graph(
        field=field,
        level=level.value if level is not None else None,
        category=category.value if category is not None else None,
        job_limit=job_limit,
        edge_limit=edge_limit,
        edge_priority=edge_priority,
        per_job_edge_floor=per_job_edge_floor,
        job_offset=job_offset,
    )
    data = DashboardGraphData.model_validate(graph)
    return api_success(data.model_dump(mode="json"))


@router.get(
    "/nodes",
    operation_id="searchGraphNodes",
    response_model=GraphNodeSearchResponse,
    responses={
        **validation_error_response,
        status.HTTP_404_NOT_FOUND: {
            "model": ErrorResponse,
            "description": "指定的快照不存在",
        },
    },
)
@require_workspace(Permission.CATALOG_READ)
async def search_graph_nodes(
    service: FromDishka[GraphService],
    q: str | None = Query(default=None, min_length=1, max_length=200),
    node_kinds: list[GraphSearchNodeKind] | None = Query(default=None),
    field: str | None = Query(default=None, min_length=1, max_length=64),
    level: JobLevel | None = Query(default=None),
    category: SkillCategory | None = Query(default=None),
    snapshot_id: str | None = Query(default=None, min_length=1, max_length=64),
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=20, ge=1, le=100),
) -> Any:
    """
    跨 Job / Field / Skill 的服务端搜索。

    - 排名口径统一为 精确 > 前缀 > 包含 > 正文；Skill 同时按 ``skill_aliases``
      反查别名，命中别名时 ``matched_on='alias'``
    - ``level`` 只作用于 Job、``category`` 只作用于 Skill、``field`` 只作用于
      Job 与 Field；给了某个维度就意味着把结果收敛到该维度所属的节点类型
    - 给了 ``snapshot_id`` 就在该快照内搜，缺省搜实时 Neo4j 投影
    """
    try:
        result = await service.search_graph_nodes(
            query=q,
            node_kinds=node_kinds,
            field=field,
            level=level.value if level is not None else None,
            category=category.value if category is not None else None,
            snapshot_id=snapshot_id,
            page=page,
            page_size=page_size,
        )
    except GraphSnapshotNotFoundError:
        return JSONResponse(
            status_code=status.HTTP_404_NOT_FOUND,
            content=api_error(
                "SNAPSHOT_NOT_FOUND",
                f"图谱快照不存在: {snapshot_id}",
            ),
        )
    data = GraphNodeSearchData.model_validate(result)
    return api_success(data.model_dump(mode="json"))


@router.get(
    "/nodes/{node_id}/neighbors",
    operation_id="getGraphNodeNeighbors",
    response_model=GraphNeighborsResponse,
    responses={
        **validation_error_response,
        status.HTTP_404_NOT_FOUND: {
            "model": ErrorResponse,
            "description": "中心节点或指定快照不存在",
        },
    },
)
@require_workspace(Permission.CATALOG_READ)
async def get_graph_node_neighbors(
    node_id: str,
    service: FromDishka[GraphService],
    hops: int = Query(default=1, ge=1, le=3),
    limit: int = Query(default=100, ge=1, le=500),
    cursor: str | None = Query(default=None, min_length=1, max_length=200),
    node_kinds: list[GraphNodeKind] | None = Query(default=None),
    rel_types: list[GraphRelType] | None = Query(default=None),
    min_weight: float | None = Query(default=None, ge=0, le=1),
    min_confidence: float | None = Query(default=None, ge=0, le=1),
    exclude_node_ids: list[str] | None = Query(default=None),
    snapshot_id: str | None = Query(default=None, min_length=1, max_length=64),
    order_by: GraphNeighborOrderBy = Query(default="weight"),
) -> Any:
    """
    以 ``node_id`` 为中心增量展开邻域。

    - ``exclude_node_ids`` 是前端已加载的节点：这些节点不会重复出现在 ``nodes``
      里，但连向它们的边仍会出现在 ``edges`` 里，避免前端拼图断线
    - ``truncation`` 给出本次返回量与总量的对照及 ``next_cursor``；节点上的
      ``has_more_neighbors`` 指示该节点外面还有未展开的邻居
    - 边只返回 ``evidence_count``，不返回证据正文与 ``evidence_ids`` 全量数组
    """
    excluded = list(exclude_node_ids or ())
    if len(excluded) > MAX_EXCLUDE_NODE_IDS:
        return JSONResponse(
            status_code=status.HTTP_400_BAD_REQUEST,
            content=api_error(
                "TOO_MANY_EXCLUDED_NODES",
                f"exclude_node_ids 最多 {MAX_EXCLUDE_NODE_IDS} 个，"
                f"当前 {len(excluded)} 个",
            ),
        )
    try:
        result = await service.get_node_neighbors(
            node_id=node_id,
            hops=hops,
            limit=limit,
            cursor=cursor,
            node_kinds=node_kinds,
            rel_types=rel_types,
            min_weight=min_weight,
            min_confidence=min_confidence,
            exclude_node_ids=excluded,
            snapshot_id=snapshot_id,
            order_by=order_by,
        )
    except GraphNodeCursorError as error:
        return JSONResponse(
            status_code=status.HTTP_400_BAD_REQUEST,
            content=api_error("INVALID_CURSOR", str(error)),
        )
    except ValueError as error:
        # parse_node_id 对形如 "job:job_1" 之外的输入抛 ValueError。
        return JSONResponse(
            status_code=status.HTTP_400_BAD_REQUEST,
            content=api_error("INVALID_NODE_ID", str(error)),
        )
    except GraphNodeNotFoundError:
        return JSONResponse(
            status_code=status.HTTP_404_NOT_FOUND,
            content=api_error("GRAPH_NODE_NOT_FOUND", f"图节点不存在: {node_id}"),
        )
    except GraphSnapshotNotFoundError:
        return JSONResponse(
            status_code=status.HTTP_404_NOT_FOUND,
            content=api_error(
                "SNAPSHOT_NOT_FOUND",
                f"图谱快照不存在: {snapshot_id}",
            ),
        )
    data = GraphNeighborsData.model_validate(result)
    return api_success(data.model_dump(mode="json"))


@router.get(
    "/facets",
    operation_id="getGraphFacets",
    response_model=GraphFacetsResponse,
    responses={
        **validation_error_response,
        status.HTTP_404_NOT_FOUND: {
            "model": ErrorResponse,
            "description": "指定的快照不存在",
        },
    },
)
@require_workspace(Permission.CATALOG_READ)
async def get_graph_facets(
    service: FromDishka[GraphService],
    q: str | None = Query(default=None, min_length=1, max_length=200),
    node_kinds: list[GraphSearchNodeKind] | None = Query(default=None),
    rel_types: list[GraphRelType] | None = Query(default=None),
    field: str | None = Query(default=None, min_length=1, max_length=64),
    level: JobLevel | None = Query(default=None),
    category: SkillCategory | None = Query(default=None),
    min_weight: float | None = Query(default=None, ge=0, le=1),
    min_confidence: float | None = Query(default=None, ge=0, le=1),
    snapshot_id: str | None = Query(default=None, min_length=1, max_length=64),
    facets: list[GraphFacetName] | None = Query(default=None),
) -> Any:
    """
    图导航的分面计数；过滤参数与 GET /graphs/nodes、GET /graphs/dashboard 共用同
    一套，保证计数与实际结果同源。

    **每个分面的 count 采用 OLAP facet 口径**：计算某个分面时**排除该分面自身的
    过滤条件**，其余条件仍然生效。因此用户勾了「高级」之后，level 分面里的
    「初级 / 中级」仍显示真实可选数量而不是 0 —— 分面要回答「还能选什么」，
    而不是复述「已经选了什么」。

    - 节点分面（node_kind / field / level / skill_category）走与 /graphs/nodes
      完全一致的节点谓词；node_kind 只覆盖可搜索的 Job / Field / Skill
    - 边分面（rel_type / confidence_bucket）走邻域展开的边谓词，端点按
      dashboard 图的口径收敛：field / level 只约束 Job 端点、category 只约束
      Skill 端点，``q`` 不参与边计数
    - ``field`` 分面的 label 取自 PostgreSQL ``occupation_fields.display_name``，
      不是机器码
    - ``applied_filters`` 回显服务端补齐默认值之后实际生效的过滤条件
    - 未被 ``facets`` 请求的维度返回空数组，键位始终齐全
    """
    try:
        result = await service.get_graph_facets(
            query=q,
            node_kinds=node_kinds,
            rel_types=rel_types,
            field=field,
            level=level.value if level is not None else None,
            category=category.value if category is not None else None,
            min_weight=min_weight,
            min_confidence=min_confidence,
            snapshot_id=snapshot_id,
            facets=facets,
        )
    except GraphSnapshotNotFoundError:
        return JSONResponse(
            status_code=status.HTTP_404_NOT_FOUND,
            content=api_error(
                "SNAPSHOT_NOT_FOUND",
                f"图谱快照不存在: {snapshot_id}",
            ),
        )
    data = GraphFacetsData.model_validate(result)
    return api_success(data.model_dump(mode="json"))


@router.get(
    "/skills/{skill_id}",
    operation_id="getGraphSkillHub",
    response_model=SkillHubResponse,
    responses={
        **validation_error_response,
        status.HTTP_404_NOT_FOUND: {
            "model": ErrorResponse,
            "description": "技能不存在",
        },
    },
)
@require_workspace(Permission.CATALOG_READ)
async def get_graph_skill_hub(
    skill_id: str,
    service: FromDishka[GraphService],
    requirement: Literal["any", "required", "preferred"] = Query(default="any"),
    field: str | None = Query(default=None, min_length=1, max_length=64),
    level: JobLevel | None = Query(default=None),
    job_limit: int = Query(default=50, ge=1, le=200),
    co_occurrence_limit: int = Query(default=20, ge=1, le=100),
    include_evidence: bool = Query(default=False),
) -> Any:
    """
    单个技能点的中心视图：需求强度、领域/级别分布、代表岗位与共现技能。

    - ``skill`` 带上 ``aliases`` 与 ``merged_into_skill_id``，前端据此把散在图上
      的同义技能节点认回同一个技能
    - ``demand.coverage_rate`` 与它的分母 ``total_job_count`` 一起给出
    - ``requirement`` 只收敛锚定技能所在的岗位集合，不过滤伙伴技能自身的
      必备 / 加分属性
    - ``co_occurring_skills`` 由一次 SQL 自连接 GROUP BY 得出，共现次数不足 2 的
      长尾在 HAVING 里就被掐掉
    - ``evidence_preview`` 只在 ``include_evidence=true`` 时返回，最多 5 条，且只
      给证据短片段，不给 ``source_text`` 原文
    """
    try:
        result = await service.get_skill_hub(
            skill_id=skill_id,
            requirement=requirement,
            field=field,
            level=level.value if level is not None else None,
            job_limit=job_limit,
            co_occurrence_limit=co_occurrence_limit,
            include_evidence=include_evidence,
        )
    except SkillHubNotFoundError:
        return JSONResponse(
            status_code=status.HTTP_404_NOT_FOUND,
            content=api_error("SKILL_NOT_FOUND", f"技能不存在: {skill_id}"),
        )
    data = SkillHubData.model_validate(result)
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
        label=result.label,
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
    "/snapshots",
    operation_id="listGraphSnapshots",
    response_model=SnapshotListResponse,
    responses=validation_error_response,
)
@require_workspace(Permission.CATALOG_READ)
async def list_graph_snapshots(
    service: FromDishka[GraphService],
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=20, ge=1, le=100),
    snapshot_status: Literal["ready", "building", "failed"] | None = Query(
        default=None,
        alias="status",
    ),
    label_contains: str | None = Query(default=None, max_length=200),
    created_after: datetime | None = Query(default=None),
    created_before: datetime | None = Query(default=None),
    order_by: Literal["created_at", "job_count", "edge_count"] = Query(
        default="created_at"
    ),
    order: Literal["asc", "desc"] = Query(default="desc"),
) -> Any:
    """分页列出图谱快照元数据；响应体不含 payload。"""
    result = await service.list_snapshots(
        page=page,
        page_size=page_size,
        status=snapshot_status,
        label_contains=label_contains,
        created_after=created_after,
        created_before=created_before,
        order_by=order_by,
        order=order,
    )
    data = SnapshotListData(
        items=[_snapshot_summary(item) for item in result.items],
        page=result.page,
        page_size=result.page_size,
        total=result.total,
        has_more=result.has_more,
    )
    return api_success(data.model_dump(mode="json"))


@router.get(
    "/freshness",
    operation_id="getGraphFreshness",
    response_model=GraphFreshnessResponse,
    responses=validation_error_response,
)
@require_workspace(Permission.CATALOG_READ)
async def get_graph_freshness(
    service: FromDishka[GraphService],
    include_failures: bool = Query(default=False),
    failure_limit: int = Query(default=10, ge=1, le=50),
) -> Any:
    """查询岗位图投影相对 PostgreSQL 的新鲜度，以及最近一份快照。"""
    freshness = await service.get_projection_freshness(
        include_failures=include_failures,
        failure_limit=failure_limit,
    )
    data = GraphFreshnessData(
        as_of=freshness.as_of,
        overall=freshness.overall,
        synced_count=freshness.synced_count,
        pending_count=freshness.pending_count,
        failed_count=freshness.failed_count,
        max_revision_lag=freshness.max_revision_lag,
        oldest_pending_since=freshness.oldest_pending_since,
        last_synced_at=freshness.last_synced_at,
        failures=[
            GraphProjectionFailureItem(
                resource_id=failure.resource_id,
                desired_revision_no=failure.desired_revision_no,
                synced_revision_no=failure.synced_revision_no,
                retry_count=failure.retry_count,
                next_retry_at=failure.next_retry_at,
                updated_at=failure.updated_at,
                last_error=failure.last_error,
            )
            for failure in freshness.failures
        ],
        latest_snapshot=(
            GraphFreshnessSnapshotRef(
                snapshot_id=freshness.latest_snapshot.snapshot_id,
                created_at=freshness.latest_snapshot.created_at,
                status=freshness.latest_snapshot.status,
            )
            if freshness.latest_snapshot is not None
            else None
        ),
    )
    return api_success(data.model_dump(mode="json"))


@router.get(
    "/snapshots/{snapshot_id}",
    operation_id="getGraphSnapshot",
    response_model=SnapshotDetailResponse,
    responses={
        **validation_error_response,
        status.HTTP_404_NOT_FOUND: {
            "model": ErrorResponse,
            "description": "快照不存在",
        },
    },
)
@require_workspace(Permission.CATALOG_READ)
async def get_graph_snapshot(
    snapshot_id: str,
    service: FromDishka[GraphService],
) -> Any:
    """查询单份快照的元数据与构成分布；响应体不含 payload。"""
    try:
        detail = await service.get_snapshot_detail(snapshot_id)
    except GraphSnapshotNotFoundError:
        return JSONResponse(
            status_code=status.HTTP_404_NOT_FOUND,
            content=api_error(
                "SNAPSHOT_NOT_FOUND",
                f"图谱快照不存在: {snapshot_id}",
            ),
        )
    summary = detail.summary
    data = SnapshotDetailData(
        **_snapshot_summary(summary).model_dump(),
        failure_reason=detail.failure_reason,
        composition=SnapshotComposition(
            by_node_kind=[
                SnapshotNodeKindShare(
                    kind=entry.key,
                    count=entry.count,
                    share=entry.share,
                )
                for entry in detail.by_node_kind
            ],
            by_rel_type=[
                SnapshotRelTypeShare(
                    rel_type=entry.key,
                    count=entry.count,
                    share=entry.share,
                )
                for entry in detail.by_rel_type
            ],
        ),
        payload_bytes=detail.payload_bytes,
        export_href=detail.export_href,
    )
    headers: dict[str, str] = {}
    if summary.status == "ready":
        # 快照一旦 ready 就不可变，可长期缓存。
        headers = {
            "ETag": f'W/"{summary.snapshot_id}"',
            "Cache-Control": "private, max-age=86400, immutable",
        }
    return JSONResponse(
        content=api_success(data.model_dump(mode="json")),
        headers=headers,
    )


@router.delete(
    "/snapshots/{snapshot_id}",
    operation_id="deleteGraphSnapshot",
    status_code=status.HTTP_204_NO_CONTENT,
    response_class=Response,
    response_model=None,
    responses={
        **validation_error_response,
        status.HTTP_404_NOT_FOUND: {
            "model": ErrorResponse,
            "description": "快照不存在",
        },
        status.HTTP_409_CONFLICT: {
            "model": ErrorResponse,
            "description": "快照仍在构建中，不能删除",
        },
    },
)
@require_workspace(Permission.KNOWLEDGE_REBUILD)
async def delete_graph_snapshot(
    snapshot_id: str,
    request: Request,
    service: FromDishka[GraphService],
) -> Any:
    """删除图谱快照，并写入审计日志。"""
    principal: Principal = request.state.principal
    try:
        await service.delete_snapshot(
            snapshot_id,
            actor_type=principal.audit_actor_type,
            actor_id=principal.actor_id,
            request_id=request_id_var.get() or None,
        )
    except GraphSnapshotNotFoundError:
        return JSONResponse(
            status_code=status.HTTP_404_NOT_FOUND,
            content=api_error(
                "SNAPSHOT_NOT_FOUND",
                f"图谱快照不存在: {snapshot_id}",
            ),
        )
    except GraphSnapshotBuildingError as error:
        return JSONResponse(
            status_code=status.HTTP_409_CONFLICT,
            content=api_error("SNAPSHOT_BUILDING", str(error)),
        )
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.get(
    "/snapshots/{snapshot_id}/export",
    operation_id="exportGraphSnapshot",
    response_model=SnapshotExportResponse,
    responses={
        **validation_error_response,
        status.HTTP_304_NOT_MODIFIED: {
            "description": "If-None-Match 命中，快照内容未变",
        },
        status.HTTP_404_NOT_FOUND: {
            "model": ErrorResponse,
            "description": "快照不存在",
        },
    },
)
@require_workspace(Permission.CATALOG_READ)
async def export_graph_snapshot(
    snapshot_id: str,
    request: Request,
    service: FromDishka[GraphService],
    include: list[SnapshotExportInclude] | None = Query(default=None),
    part: SnapshotExportPart = Query(default="all"),
    cursor: str | None = Query(default=None, min_length=1, max_length=200),
    limit: int = Query(default=5000, ge=1, le=20000),
) -> Any:
    """
    导出指定图谱快照的图数据（节点 + 边 + 统计信息）。

    **敏感字段默认全不含。** 整包拉取含 Evidence 原文与 source_url 的全量快照，
    过去只要 catalog.read（全角色，viewer 即可），比创建快照本身还低 —— 敏感的那条
    路权限反而更低。现在：

    - 基础仍是 catalog.read，但 ``evidence_text`` / ``source_url`` /
      ``job_definition`` 只有显式写进 ``include`` 才会带出
    - 这三项额外要求 **data.manage**；未带出时对应属性一律置 null 而非删键
    - ``part`` / ``cursor`` / ``limit`` 提供游标分页，``page`` 回报本页与总量
    - 响应带弱 ETag 与 ``Cache-Control: private, max-age=86400, immutable``；
      快照一旦生成即不可变，``If-None-Match`` 命中返回 304

    **三个字段清单口径（互斥，并集恰好覆盖全部敏感字段）：**

    - ``included``：本次**实际返回**了原文的字段（请求了且有权限）
    - ``omitted``：因**未请求**而未返回的字段 —— 调用方补上 ``include`` 即可拿到，
      不需要更高角色
    - ``redacted_fields``：请求了但因**权限不足**被扣掉的字段 —— 补 ``include``
      无用，调用方需要 data.manage

    拆成三段是因为只有 ``redacted_fields`` 时，默认调用（不传 ``include``）会返回
    空数组，前端会把「有但看不到」误判成「本来就没有」，敏感内容就此静默消失。
    **静默消失比报错更危险**：权限不足或未请求都必须能显示占位。
    """
    requested = _ordered_includes(include)
    workspace = getattr(request.state, "workspace_context", None)
    # 拿不到 Workspace 上下文时按最小权限处理：宁可脱敏，也不放行原文。
    may_read_sensitive = workspace is not None and role_has_permission(
        workspace.role,
        Permission.DATA_MANAGE,
        reviewer_can_run_agent=workspace.reviewer_can_run_agent,
    )
    granted = requested if may_read_sensitive else ()
    # requested 被权限一刀切成 granted / redacted；剩下没请求的全归 omitted。
    # 三者互斥且并集 == SNAPSHOT_SENSITIVE_FIELDS，前端才分得清两种「空」。
    redacted = () if may_read_sensitive else requested
    omitted = tuple(
        name for name in SNAPSHOT_SENSITIVE_FIELDS if name not in requested
    )

    etag = _snapshot_export_etag(
        snapshot_id=snapshot_id,
        part=part,
        cursor=cursor,
        granted=granted,
    )
    cache_headers = {
        "ETag": etag,
        "Cache-Control": "private, max-age=86400, immutable",
    }
    if _if_none_match(request, etag):
        return Response(
            status_code=status.HTTP_304_NOT_MODIFIED,
            headers=cache_headers,
        )

    try:
        export = await service.export_snapshot(
            snapshot_id,
            include=granted,
            part=part,
            cursor=cursor,
            limit=limit,
        )
    except GraphSnapshotCursorError as error:
        return JSONResponse(
            status_code=status.HTTP_400_BAD_REQUEST,
            content=api_error("INVALID_CURSOR", str(error)),
        )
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
        part=export.part,
        included=list(export.included),
        omitted=list(omitted),
        redacted_fields=list(redacted),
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
        page=(
            SnapshotExportPage(
                returned_node_count=export.page.returned_node_count,
                returned_edge_count=export.page.returned_edge_count,
                total_node_count=export.page.total_node_count,
                total_edge_count=export.page.total_edge_count,
                next_cursor=export.page.next_cursor,
                has_more=export.page.has_more,
            )
            if export.page is not None
            else None
        ),
    )
    return JSONResponse(
        content=api_success(data.model_dump(mode="json")),
        headers=cache_headers,
    )


def _ordered_includes(include: list[str] | None) -> tuple[str, ...]:
    """按固定顺序去重，保证 ETag 与 include 顺序无关。"""
    requested = set(include or ())
    return tuple(name for name in SNAPSHOT_SENSITIVE_FIELDS if name in requested)


def _snapshot_export_etag(
    *,
    snapshot_id: str,
    part: str,
    cursor: str | None,
    granted: tuple[str, ...],
) -> str:
    include_hash = sha256(",".join(granted).encode()).hexdigest()[:12]
    return f'W/"{snapshot_id}:{part}:{cursor or ""}:{include_hash}"'


def _if_none_match(request: Request, etag: str) -> bool:
    header = request.headers.get("if-none-match")
    if not header:
        return False
    if header.strip() == "*":
        return True
    candidates = {value.strip() for value in header.split(",")}
    # RFC 9110 的弱比较：W/ 前缀不参与相等判断。
    normalized = {value.removeprefix("W/") for value in candidates}
    return etag.removeprefix("W/") in normalized


def _snapshot_summary(view: SnapshotSummaryView) -> SnapshotSummary:
    return SnapshotSummary(
        snapshot_id=view.snapshot_id,
        label=view.label,
        status=view.status,
        created_at=view.created_at,
        rebuild_started_at=view.rebuild_started_at,
        rebuild_completed_at=view.rebuild_completed_at,
        rebuild_duration_ms=view.rebuild_duration_ms,
        rebuild_performed=view.rebuild_performed,
        stats={
            "job_count": view.stats["job_count"],
            "skill_count": view.stats["skill_count"],
            "field_count": view.stats["field_count"],
            "evidence_count": view.stats["evidence_count"],
            "source_count": view.stats["source_count"],
            "edge_count": view.stats["edge_count"],
        },
        created_by=view.created_by,
    )


__all__ = [
    "build_graph_snapshot",
    "delete_graph_snapshot",
    "export_graph_snapshot",
    "get_field_graph",
    "get_dashboard_graph",
    "get_graph_facets",
    "get_graph_freshness",
    "get_graph_node_neighbors",
    "get_graph_skill_hub",
    "get_graph_snapshot",
    "get_job_graph",
    "list_graph_snapshots",
    "router",
    "search_graph_nodes",
]
