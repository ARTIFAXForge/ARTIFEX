from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field

from artifex.api.schemas.common import StrictRequestModel
from artifex.api.schemas.data_source import ApiMeta


class SnapshotNode(BaseModel):
    model_config = ConfigDict(extra="allow")

    element_id: str | None = Field(
        default=None,
        description="节点在图数据库中的稳定标识，用于与 SnapshotEdge 的端点关联",
    )
    labels: list[str]
    properties: dict[str, Any]


class SnapshotEdge(BaseModel):
    model_config = ConfigDict(extra="allow")

    source_element_id: str
    target_element_id: str
    relationship_id: str
    rel_type: str
    properties: dict[str, Any]


class SnapshotStats(BaseModel):
    model_config = ConfigDict(extra="forbid")

    job_count: int = Field(ge=0)
    skill_count: int = Field(ge=0)
    field_count: int = Field(ge=0)
    evidence_count: int = Field(ge=0)
    source_count: int = Field(ge=0)
    edge_count: int | None = Field(default=None, ge=0)


class JobSkillEdge(BaseModel):
    model_config = ConfigDict(extra="forbid")

    relationship: dict[str, Any]
    skill: dict[str, Any]


class JobEvidenceEdge(BaseModel):
    model_config = ConfigDict(extra="forbid")

    evidence: dict[str, Any]
    source: dict[str, Any] | None


class JobGraphData(BaseModel):
    model_config = ConfigDict(extra="forbid")

    job: dict[str, Any]
    field: dict[str, Any] | None
    skills: list[JobSkillEdge]
    evidences: list[JobEvidenceEdge]


class FieldJobNode(BaseModel):
    model_config = ConfigDict(extra="allow")

    job_id: str
    name: str | None = None
    normalized_name: str | None = None
    field: str | None = None
    level: str | None = None
    status: str | None = None
    confidence: float | None = None
    version: int | None = None


class FieldSkillEdge(BaseModel):
    model_config = ConfigDict(extra="forbid")

    relationship: dict[str, Any]
    skill: dict[str, Any]


class FieldGraphData(BaseModel):
    model_config = ConfigDict(extra="forbid")

    field: dict[str, Any]
    jobs: list[dict[str, Any]]
    skill_edges: list[FieldSkillEdge]
    evidences_by_job: dict[str, list[JobEvidenceEdge]]


class DashboardGraphNode(BaseModel):
    model_config = ConfigDict(extra="forbid")

    node_id: str
    node_type: Literal["job", "field", "skill"]
    label: str
    field: str | None
    level: str | None
    category: str | None
    truncated_edge_count: int = Field(
        ge=0,
        description=(
            "该节点还有多少条边没画进本次结果。孤立岗位不会被隐藏——隐藏会读成"
            "「这个领域没有这些岗位」——前端据此打角标并接 "
            "GET /graphs/nodes/{node_id}/neighbors 展开"
        ),
    )
    has_more_neighbors: bool = Field(
        description="等价于 truncated_edge_count > 0，供前端直接画虚线外环",
    )
    properties: dict[str, Any]


class DashboardGraphEdge(BaseModel):
    model_config = ConfigDict(extra="forbid")

    edge_id: str
    source_node_id: str
    target_node_id: str
    edge_type: Literal["belongs_to_field", "requires", "prefers"]
    weight: float | None = Field(ge=0, le=1)
    confidence: float | None = Field(ge=0, le=1)
    properties: dict[str, Any]


class DashboardGraphStats(BaseModel):
    model_config = ConfigDict(extra="forbid")

    returned_job_count: int = Field(ge=0)
    returned_field_count: int = Field(ge=0)
    returned_skill_count: int = Field(ge=0)
    returned_edge_count: int = Field(ge=0)
    total_job_count: int = Field(ge=0)
    total_skill_count: int = Field(ge=0)
    total_field_count: int = Field(
        ge=0,
        description="过滤条件下的领域总数；没有它就无从判断领域维度被截断了多少",
    )
    total_edge_count: int = Field(ge=0)


DashboardEdgePriority = Literal["semantic", "weight", "balanced"]
DashboardSuggestionDimension = Literal["field", "level", "skill_category"]


class DashboardTruncationWindow(BaseModel):
    model_config = ConfigDict(extra="forbid")

    returned: int = Field(ge=0)
    total: int = Field(ge=0)
    truncated: bool


class DashboardJobTruncation(DashboardTruncationWindow):
    offset: int = Field(ge=0, description="本次岗位窗口在全量排序里的起始位置")


class DashboardEdgeTypeShare(BaseModel):
    model_config = ConfigDict(extra="forbid")

    edge_type: Literal["requires", "belongs_to_field", "prefers"]
    returned: int = Field(ge=0)
    total: int = Field(ge=0)


class DashboardEdgeTruncation(DashboardTruncationWindow):
    by_edge_type: list[DashboardEdgeTypeShare] = Field(
        description="按边类型拆开的返回量/总量，用来发现某一类边是否被整体截掉",
    )


class DashboardGraphTruncation(BaseModel):
    model_config = ConfigDict(extra="forbid")

    jobs: DashboardJobTruncation
    edges: DashboardEdgeTruncation
    skills: DashboardTruncationWindow
    fields: DashboardTruncationWindow


class DashboardGraphCache(BaseModel):
    model_config = ConfigDict(extra="forbid")

    hit: bool = Field(description="true 表示 as_of 来自缓存条目，不是本次读库时刻")
    as_of: datetime
    stale_seconds: float = Field(ge=0, description="as_of 距当前的秒数")
    ttl_seconds: float | None = Field(
        ge=0,
        description="缓存条目存活时长；未启用缓存时为 null",
    )


class DashboardSuggestedFilter(BaseModel):
    model_config = ConfigDict(extra="forbid")

    dimension: DashboardSuggestionDimension
    value: str
    label: str
    would_return: int = Field(
        ge=0,
        description="本次返回窗口内该取值的节点数，是量级提示而非全库精确总数",
    )


class DashboardGraphData(BaseModel):
    model_config = ConfigDict(extra="forbid")

    as_of: datetime
    field: str | None
    level: str | None
    category: str | None
    job_limit: int = Field(ge=1, le=200)
    edge_limit: int = Field(ge=1, le=1000)
    edge_priority: DashboardEdgePriority
    per_job_edge_floor: int = Field(ge=0, le=20)
    job_offset: int = Field(ge=0)
    truncated: bool = Field(
        description="向后兼容的粗粒度标记；细节看 truncation",
    )
    truncation: DashboardGraphTruncation
    cache: DashboardGraphCache
    suggested_filters: list[DashboardSuggestedFilter]
    nodes: list[DashboardGraphNode]
    edges: list[DashboardGraphEdge]
    stats: DashboardGraphStats


# 图导航共用的枚举：node_kinds / rel_types 用 Neo4j 标签与关系类型的原样大小写，
# node_type / edge_type 沿用 Dashboard 图既有的小写形态。
GraphNodeKind = Literal["Job", "Field", "Skill", "Evidence", "Source"]
# 搜索与分面（search_graph_nodes / count_graph_node_facet）只对 Job / Field / Skill
# 建了锚点，Evidence / Source 传进去永远得到空结果；这两条路径的 node_kinds 只接受
# 前三种，邻域展开（read_node_neighbors）仍支持全部五种标签。
GraphSearchNodeKind = Literal["Job", "Field", "Skill"]
GraphNodeType = Literal["job", "field", "skill", "evidence", "source"]
GraphRelType = Literal[
    "REQUIRES",
    "PREFERS",
    "BELONGS_TO_FIELD",
    "SUPPORTED_BY",
    "FROM_SOURCE",
]
GraphEdgeType = Literal[
    "requires",
    "prefers",
    "belongs_to_field",
    "supported_by",
    "from_source",
]
GraphMatchedOn = Literal["name", "alias", "code", "text"]
GraphNeighborOrderBy = Literal["weight", "confidence", "degree"]


class GraphNodeHit(BaseModel):
    model_config = ConfigDict(extra="forbid")

    node_id: str
    node_type: GraphNodeType
    label: str
    sublabel: str | None
    field: str | None
    field_name: str | None = Field(
        description="领域展示名，来自 PostgreSQL occupation_fields；图上没有则为 null",
    )
    level: str | None
    category: str | None
    degree: int = Field(ge=0)
    matched_on: GraphMatchedOn
    business_id: str
    drilldown_href: str


class GraphNodeKindCount(BaseModel):
    model_config = ConfigDict(extra="forbid")

    kind: GraphNodeKind
    count: int = Field(ge=0)


class GraphNodeSearchData(BaseModel):
    model_config = ConfigDict(extra="forbid")

    items: list[GraphNodeHit]
    page: int = Field(ge=1)
    page_size: int = Field(ge=1, le=100)
    total: int = Field(ge=0)
    has_more: bool
    by_kind: list[GraphNodeKindCount]


class GraphNeighborCenter(BaseModel):
    model_config = ConfigDict(extra="forbid")

    node_id: str
    node_type: GraphNodeType
    label: str
    degree: int = Field(ge=0)


class GraphNeighborNode(BaseModel):
    model_config = ConfigDict(extra="forbid")

    node_id: str
    node_type: GraphNodeType
    label: str
    sublabel: str | None
    field: str | None
    level: str | None
    category: str | None
    degree: int = Field(ge=0)
    has_more_neighbors: bool = Field(
        description="度数大于本次返回的相连边数，前端据此画虚线外环",
    )
    business_id: str
    properties: dict[str, Any] = Field(
        description="白名单属性，不含 definition / source_text 等长正文",
    )


class GraphNeighborEdge(BaseModel):
    model_config = ConfigDict(extra="forbid")

    edge_id: str
    source_node_id: str
    target_node_id: str
    edge_type: GraphEdgeType
    weight: float | None = Field(ge=0, le=1)
    confidence: float | None = Field(ge=0, le=1)
    evidence_count: int = Field(
        ge=0,
        description="只给计数，证据正文与 evidence_ids 全量数组不出该接口",
    )


class GraphNeighborKindShare(BaseModel):
    model_config = ConfigDict(extra="forbid")

    kind: GraphNodeKind
    returned: int = Field(ge=0)
    total: int = Field(ge=0)


class GraphNeighborRelTypeShare(BaseModel):
    model_config = ConfigDict(extra="forbid")

    rel_type: GraphRelType
    returned: int = Field(ge=0)
    total: int = Field(ge=0)


class GraphNeighborTruncation(BaseModel):
    model_config = ConfigDict(extra="forbid")

    returned_node_count: int = Field(ge=0)
    total_neighbor_count: int = Field(ge=0)
    truncated: bool
    next_cursor: str | None
    by_kind: list[GraphNeighborKindShare]
    by_rel_type: list[GraphNeighborRelTypeShare]


class GraphNeighborsData(BaseModel):
    model_config = ConfigDict(extra="forbid")

    center: GraphNeighborCenter
    nodes: list[GraphNeighborNode]
    edges: list[GraphNeighborEdge]
    truncation: GraphNeighborTruncation


# 分面维度：前四个基于节点，后两个基于边。
GraphFacetName = Literal[
    "node_kind",
    "rel_type",
    "field",
    "level",
    "skill_category",
    "confidence_bucket",
]


class GraphFacetBucket(BaseModel):
    model_config = ConfigDict(extra="forbid")

    value: str
    label: str
    count: int = Field(ge=0)
    share: float = Field(
        ge=0,
        le=1,
        description="该桶在本分面内的占比，分母是同一分面各桶计数之和",
    )
    selected: bool = Field(
        description="该取值是否命中当前请求里该分面自身的过滤条件",
    )


class GraphFacetGroups(BaseModel):
    model_config = ConfigDict(extra="forbid")

    node_kind: list[GraphFacetBucket]
    rel_type: list[GraphFacetBucket]
    field: list[GraphFacetBucket]
    level: list[GraphFacetBucket]
    skill_category: list[GraphFacetBucket]
    confidence_bucket: list[GraphFacetBucket]


class GraphFacetAppliedFilters(BaseModel):
    """服务端补齐默认值之后实际生效的过滤条件，用于排查前后端口径漂移。"""

    model_config = ConfigDict(extra="forbid")

    snapshot_id: str | None
    q: str | None
    field: str | None
    level: str | None
    category: str | None
    node_kinds: list[GraphNodeKind]
    rel_types: list[GraphRelType]
    min_weight: float | None = Field(ge=0, le=1)
    min_confidence: float | None = Field(ge=0, le=1)
    facets: list[GraphFacetName]


class GraphFacetsData(BaseModel):
    model_config = ConfigDict(extra="forbid")

    as_of: datetime
    applied_filters: GraphFacetAppliedFilters
    total_node_count: int = Field(ge=0)
    total_edge_count: int = Field(ge=0)
    facets: GraphFacetGroups


class SkillHubSkill(BaseModel):
    model_config = ConfigDict(extra="forbid")

    skill_id: str
    name: str
    normalized_name: str
    category: str
    category_label: str
    description: str | None
    status: str
    aliases: list[str] = Field(
        description="同义技能在图上散成多点时，前端靠别名把它们认回同一个技能",
    )
    merged_into_skill_id: str | None = Field(
        description="该技能已被合并到的目标技能；非空表示图上的这一点是历史别名",
    )


class SkillHubDemand(BaseModel):
    model_config = ConfigDict(extra="forbid")

    demand_job_count: int = Field(ge=0)
    demand_field_count: int = Field(ge=0)
    required_job_count: int = Field(ge=0)
    preferred_job_count: int = Field(ge=0)
    avg_weight: float | None = Field(ge=0, le=1)
    avg_confidence: float | None = Field(ge=0, le=1)
    coverage_rate: float = Field(
        ge=0,
        le=1,
        description="demand_job_count / total_job_count，分母同时给出",
    )
    total_job_count: int = Field(
        ge=0,
        description="coverage_rate 的分母：同一过滤范围内的在册岗位总数",
    )


class SkillHubFieldShare(BaseModel):
    model_config = ConfigDict(extra="forbid")

    field: str
    field_name: str
    job_count: int = Field(ge=0)
    share: float = Field(ge=0, le=1)


class SkillHubLevelShare(BaseModel):
    model_config = ConfigDict(extra="forbid")

    level: str
    level_label: str
    job_count: int = Field(ge=0)
    share: float = Field(ge=0, le=1)


class SkillHubJobItem(BaseModel):
    model_config = ConfigDict(extra="forbid")

    job_id: str
    job_name: str
    field: str | None
    field_name: str | None
    level: str | None
    requirement: Literal["required", "preferred"]
    weight: float = Field(ge=0, le=1)
    confidence: float = Field(ge=0, le=1)
    evidence_count: int = Field(ge=0)


class SkillHubJobs(BaseModel):
    model_config = ConfigDict(extra="forbid")

    items: list[SkillHubJobItem]
    returned: int = Field(ge=0)
    total: int = Field(ge=0)
    truncated: bool


class SkillHubCoOccurrence(BaseModel):
    model_config = ConfigDict(extra="forbid")

    skill_id: str
    name: str
    category: str
    co_occurrence_count: int = Field(
        ge=2,
        description="共现岗位数；只共现一次的长尾在 SQL 的 HAVING 里就被掐掉了",
    )
    jaccard: float = Field(ge=0, le=1)
    lift: float = Field(ge=0)


class SkillHubEvidenceItem(BaseModel):
    model_config = ConfigDict(extra="forbid")

    evidence_id: str
    job_id: str
    job_name: str
    text_span: str = Field(description="证据短片段；source_text 原文不出该接口")
    confidence: float = Field(ge=0, le=1)


class SkillHubData(BaseModel):
    model_config = ConfigDict(extra="forbid")

    skill: SkillHubSkill
    demand: SkillHubDemand
    by_field: list[SkillHubFieldShare]
    by_level: list[SkillHubLevelShare]
    jobs: SkillHubJobs
    co_occurring_skills: list[SkillHubCoOccurrence]
    evidence_preview: list[SkillHubEvidenceItem] | None = Field(
        description="仅 include_evidence=true 时返回，最多 5 条；否则为 null",
    )


class SnapshotCreateRequest(StrictRequestModel):
    rebuild: bool = Field(
        default=False,
        description="是否在快照前先从 PostgreSQL 重建 Neo4j 业务图谱",
    )
    label: str | None = Field(
        default=None,
        max_length=200,
        description="可选的标签，便于人工识别快照用途",
    )


class SnapshotBuildResultData(BaseModel):
    model_config = ConfigDict(extra="forbid")

    snapshot_id: str
    label: str | None = Field(
        description="回执客户端 POST 时提交的 label；缺了它客户端无从确认标签已生效",
    )
    job_count: int
    skill_count: int
    field_count: int
    evidence_count: int
    source_count: int
    edge_count: int
    created_at: datetime
    rebuild_performed: bool


# 快照全量导出里的敏感字段：证据原文、来源 URL、岗位定义正文。默认全不含。
SnapshotExportInclude = Literal["evidence_text", "source_url", "job_definition"]
SnapshotExportPart = Literal["all", "nodes", "edges", "stats"]


class SnapshotExportPage(BaseModel):
    model_config = ConfigDict(extra="forbid")

    returned_node_count: int = Field(ge=0)
    returned_edge_count: int = Field(ge=0)
    total_node_count: int = Field(ge=0)
    total_edge_count: int = Field(ge=0)
    next_cursor: str | None
    has_more: bool


class SnapshotExportData(BaseModel):
    """
    快照导出回执。

    三个敏感字段清单 ``included`` / ``omitted`` / ``redacted_fields`` **互斥且并集
    恰好覆盖全部敏感字段**（evidence_text、source_url、job_definition）。分成三段是
    为了让「没请求」和「请求了但没权限」不再混为一谈：只有一个 redacted_fields 时，
    默认调用（不传 include）会拿到空数组，前端会把「有但看不到」误判成「本来就没有」，
    敏感内容就此静默消失 —— 静默消失比报错更危险。
    """

    model_config = ConfigDict(extra="forbid")

    snapshot_id: str
    label: str | None
    created_at: datetime
    part: SnapshotExportPart
    included: list[SnapshotExportInclude] = Field(
        description=(
            "本次**实际返回**了原文的敏感字段：调用方请求了它，且权限校验通过。"
            "默认空，即证据原文/来源 URL/岗位定义全不含"
        ),
    )
    omitted: list[SnapshotExportInclude] = Field(
        description=(
            "因**未请求**而未返回的敏感字段（属性置 null）。"
            "这些字段调用方补上 include 即可拿到，无需更高角色；"
            "前端据此显示「未加载（点此加载）」"
        ),
    )
    redacted_fields: list[SnapshotExportInclude] = Field(
        description=(
            "请求了但因**权限不足**（需 data.manage）被置 null 的字段。"
            "服务端绝不静默留空，前端据此提示「需更高权限查看原文」；"
            "补 include 无用，调用方需要更高角色"
        ),
    )
    nodes: list[SnapshotNode]
    edges: list[SnapshotEdge]
    stats: SnapshotStats
    page: SnapshotExportPage


SnapshotStatus = Literal["ready", "building", "failed"]


class SnapshotSummary(BaseModel):
    """快照元数据摘要，任何情况下都不包含 payload。"""

    model_config = ConfigDict(extra="forbid")

    snapshot_id: str
    label: str | None
    status: SnapshotStatus
    created_at: datetime
    rebuild_started_at: datetime | None
    rebuild_completed_at: datetime | None
    rebuild_duration_ms: int | None = Field(
        ge=0,
        description="由两个重建时间戳派生；null 表示该快照未执行重建",
    )
    rebuild_performed: bool
    stats: SnapshotStats
    created_by: str | None


class SnapshotListData(BaseModel):
    model_config = ConfigDict(extra="forbid")

    items: list[SnapshotSummary]
    page: int = Field(ge=1)
    page_size: int = Field(ge=1, le=100)
    total: int = Field(ge=0)
    has_more: bool


class SnapshotNodeKindShare(BaseModel):
    model_config = ConfigDict(extra="forbid")

    kind: str
    count: int = Field(ge=0)
    share: float = Field(ge=0, le=1)


class SnapshotRelTypeShare(BaseModel):
    model_config = ConfigDict(extra="forbid")

    rel_type: str
    count: int = Field(ge=0)
    share: float = Field(ge=0, le=1)


class SnapshotComposition(BaseModel):
    model_config = ConfigDict(extra="forbid")

    by_node_kind: list[SnapshotNodeKindShare]
    by_rel_type: list[SnapshotRelTypeShare]


class SnapshotDetailData(SnapshotSummary):
    model_config = ConfigDict(extra="forbid")

    failure_reason: str | None = Field(
        description="脱敏后的失败原因，不含文件路径、SQL 与堆栈",
    )
    composition: SnapshotComposition
    payload_bytes: int = Field(ge=0)
    export_href: str


class GraphProjectionFailureItem(BaseModel):
    model_config = ConfigDict(extra="forbid")

    resource_id: str
    desired_revision_no: int = Field(ge=0)
    synced_revision_no: int = Field(ge=0)
    retry_count: int = Field(ge=0)
    next_retry_at: datetime | None
    updated_at: datetime
    last_error: str | None = Field(max_length=500)


class GraphFreshnessSnapshotRef(BaseModel):
    model_config = ConfigDict(extra="forbid")

    snapshot_id: str
    created_at: datetime
    status: SnapshotStatus


class GraphFreshnessData(BaseModel):
    model_config = ConfigDict(extra="forbid")

    as_of: datetime
    overall: Literal["fresh", "lagging", "degraded"]
    synced_count: int = Field(ge=0)
    pending_count: int = Field(ge=0)
    failed_count: int = Field(ge=0)
    max_revision_lag: int = Field(ge=0)
    oldest_pending_since: datetime | None
    last_synced_at: datetime | None
    failures: list[GraphProjectionFailureItem]
    latest_snapshot: GraphFreshnessSnapshotRef | None


class JobGraphResponse(BaseModel):
    success: Literal[True]
    data: JobGraphData
    error: None
    meta: ApiMeta


class FieldGraphResponse(BaseModel):
    success: Literal[True]
    data: FieldGraphData
    error: None
    meta: ApiMeta


class DashboardGraphResponse(BaseModel):
    success: Literal[True]
    data: DashboardGraphData
    error: None
    meta: ApiMeta


class GraphNodeSearchResponse(BaseModel):
    success: Literal[True]
    data: GraphNodeSearchData
    error: None
    meta: ApiMeta


class GraphNeighborsResponse(BaseModel):
    success: Literal[True]
    data: GraphNeighborsData
    error: None
    meta: ApiMeta


class GraphFacetsResponse(BaseModel):
    success: Literal[True]
    data: GraphFacetsData
    error: None
    meta: ApiMeta


class SkillHubResponse(BaseModel):
    success: Literal[True]
    data: SkillHubData
    error: None
    meta: ApiMeta


class SnapshotBuildResponse(BaseModel):
    success: Literal[True]
    data: SnapshotBuildResultData
    error: None
    meta: ApiMeta


class SnapshotExportResponse(BaseModel):
    success: Literal[True]
    data: SnapshotExportData
    error: None
    meta: ApiMeta


class SnapshotListResponse(BaseModel):
    success: Literal[True]
    data: SnapshotListData
    error: None
    meta: ApiMeta


class SnapshotDetailResponse(BaseModel):
    success: Literal[True]
    data: SnapshotDetailData
    error: None
    meta: ApiMeta


class GraphFreshnessResponse(BaseModel):
    success: Literal[True]
    data: GraphFreshnessData
    error: None
    meta: ApiMeta


__all__ = [
    "DashboardEdgePriority",
    "DashboardEdgeTruncation",
    "DashboardEdgeTypeShare",
    "DashboardGraphCache",
    "DashboardGraphData",
    "DashboardGraphEdge",
    "DashboardGraphNode",
    "DashboardGraphResponse",
    "DashboardGraphStats",
    "DashboardGraphTruncation",
    "DashboardJobTruncation",
    "DashboardSuggestedFilter",
    "DashboardSuggestionDimension",
    "DashboardTruncationWindow",
    "FieldGraphData",
    "FieldGraphResponse",
    "FieldJobNode",
    "FieldSkillEdge",
    "GraphNeighborEdge",
    "GraphEdgeType",
    "GraphFacetAppliedFilters",
    "GraphFacetBucket",
    "GraphFacetGroups",
    "GraphFacetName",
    "GraphFacetsData",
    "GraphFacetsResponse",
    "GraphFreshnessData",
    "GraphFreshnessResponse",
    "GraphFreshnessSnapshotRef",
    "GraphMatchedOn",
    "GraphNeighborCenter",
    "GraphNeighborKindShare",
    "GraphNeighborOrderBy",
    "GraphNeighborRelTypeShare",
    "GraphNeighborTruncation",
    "GraphNeighborsData",
    "GraphNeighborsResponse",
    "GraphNeighborNode",
    "GraphNodeHit",
    "GraphNodeKind",
    "GraphNodeKindCount",
    "GraphNodeSearchData",
    "GraphNodeSearchResponse",
    "GraphNodeType",
    "GraphSearchNodeKind",
    "GraphProjectionFailureItem",
    "GraphRelType",
    "JobEvidenceEdge",
    "JobGraphData",
    "JobGraphResponse",
    "JobSkillEdge",
    "SkillHubCoOccurrence",
    "SkillHubData",
    "SkillHubDemand",
    "SkillHubEvidenceItem",
    "SkillHubFieldShare",
    "SkillHubJobItem",
    "SkillHubJobs",
    "SkillHubLevelShare",
    "SkillHubResponse",
    "SkillHubSkill",
    "SnapshotBuildResponse",
    "SnapshotBuildResultData",
    "SnapshotComposition",
    "SnapshotCreateRequest",
    "SnapshotDetailData",
    "SnapshotDetailResponse",
    "SnapshotExportData",
    "SnapshotExportInclude",
    "SnapshotExportPage",
    "SnapshotExportPart",
    "SnapshotExportResponse",
    "SnapshotEdge",
    "SnapshotListData",
    "SnapshotListResponse",
    "SnapshotNode",
    "SnapshotNodeKindShare",
    "SnapshotRelTypeShare",
    "SnapshotStats",
    "SnapshotStatus",
    "SnapshotSummary",
]
