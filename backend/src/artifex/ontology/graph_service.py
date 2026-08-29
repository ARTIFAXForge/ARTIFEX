from __future__ import annotations

import base64
import binascii
import re
from collections import Counter, defaultdict, deque
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any
from uuid import uuid4

from sqlalchemy import or_, select

from artifex.dashboard.cache import DashboardCache, DashboardCacheBlock
from artifex.models.graph_snapshot import GraphSnapshot
from artifex.models.occupation_field import OccupationField
from artifex.models.skill import SkillAlias
from artifex.storage.neo4j import Neo4jSessionFactory
from artifex.storage.neo4j.graph import (
    GRAPH_NODE_LABELS,
    GRAPH_REL_TYPES,
    FieldGraphNotFoundError,
    GraphJobSearchIntegrityError,
    GraphNodeNotFoundError,
    JobGraphNotFoundError,
    Neo4jGraphRepository,
    build_graph_node_view,
    compose_node_id,
    node_kind_from_labels,
    node_label_from_type,
    parse_node_id,
)
from artifex.storage.postgres import AsyncSessionFactory
from artifex.storage.postgres.audit import AuditLogRepository
from artifex.storage.postgres.graph_projection import (
    GraphProjectionFreshnessRepository,
)
from artifex.storage.postgres.graph_snapshots import (
    GraphSnapshotNotFoundError,
    GraphSnapshotRepository,
)
from artifex.models.base import DEFAULT_WORKSPACE_ID
from artifex.models.enums import (
    JobLevel,
    SkillCategory,
    get_skill_category_display_name,
)
from artifex.storage.postgres.graph_skill_hub import GraphSkillHubRepository
from artifex.storage.postgres.workspace_scope import set_workspace_scope


# 对外暴露的错误文本上限：投影失败原因与快照失败原因都按同一口径截断。
MAX_ERROR_TEXT_CHARS = 500

# 跨类型搜索的默认节点范围；Evidence / Source 只在邻居展开里出现。
DEFAULT_SEARCH_NODE_KINDS: tuple[str, ...] = ("Job", "Field", "Skill")
# 别名解析一次最多取多少条，避免 %q% 命中面过大时把整张别名表拉回来。
MAX_ALIAS_CANDIDATES = 500
# 邻居展开时一次最多回填多少条边：节点上限 500，每节点按平均 4 条边给足预算。
NEIGHBOR_EDGE_LIMIT = 2000

# 分面维度：前四个基于节点，后两个基于边。
GRAPH_FACET_NAMES: tuple[str, ...] = (
    "node_kind",
    "rel_type",
    "field",
    "level",
    "skill_category",
    "confidence_bucket",
)
# 分面里出现的节点类型只到可搜索的三种，与 GET /graphs/nodes 的默认范围一致：
# Evidence / Source 不参与跨类型搜索，也就不该在节点分面里冒出一个恒为 0 的桶。
FACET_NODE_KINDS = DEFAULT_SEARCH_NODE_KINDS
# 快照分面在内存里重放，扫描上限只是防御性护栏，不用于分页。
FACET_SNAPSHOT_SCAN_LIMIT = 1_000_000
# 置信度分桶：高 ≥0.8 > 中 ≥0.5 > 低；边上没写 confidence 的落 unknown。
CONFIDENCE_BUCKET_BOUNDS: tuple[tuple[str, float], ...] = (
    ("high", 0.8),
    ("medium", 0.5),
    ("low", 0.0),
)
CONFIDENCE_BUCKET_NAMES: tuple[str, ...] = ("high", "medium", "low", "unknown")

_NODE_KIND_LABELS: dict[str, str] = {
    "Job": "岗位",
    "Field": "领域",
    "Skill": "技能",
    "Evidence": "证据",
    "Source": "来源",
}
_REL_TYPE_LABELS: dict[str, str] = {
    "REQUIRES": "必备技能",
    "PREFERS": "加分技能",
    "BELONGS_TO_FIELD": "所属领域",
    "SUPPORTED_BY": "证据支撑",
    "FROM_SOURCE": "来源出处",
}
JOB_LEVEL_LABELS: dict[str, str] = {
    JobLevel.INTERN.value: "实习",
    JobLevel.JUNIOR.value: "初级",
    JobLevel.INTERMEDIATE.value: "中级",
    JobLevel.SENIOR.value: "高级",
    JobLevel.EXPERT.value: "专家",
}
_CONFIDENCE_BUCKET_LABELS: dict[str, str] = {
    "high": "高置信（≥0.8）",
    "medium": "中置信（0.5~0.8）",
    "low": "低置信（<0.5）",
    "unknown": "未标注置信度",
}

# 技能中心的证据预览条数上限：它只是「有据可查」的抽样，不是证据检索接口。
SKILL_HUB_EVIDENCE_LIMIT = 5

_TRACEBACK_MARKER = "Traceback (most recent call last)"
# SQLAlchemy 会把语句与绑定参数追加在异常文本尾部，一律丢弃。
_SQL_TAIL = re.compile(r"(?is)\[(?:sql|parameters|cached\s+since).*")
_SOURCE_LOCATION = re.compile(r'(?i)file\s+"[^"]*",\s*line\s*\d+(?:,\s*in\s+\S+)?')
# 至少两级分隔符才算路径，避免把 "a/b" 之类的普通文本误伤。
_PATH_LIKE = re.compile(r"(?:[A-Za-z]:)?(?:[\\/][\w.@%+-]+){2,}[\\/]?")


class GraphSnapshotBuildingError(RuntimeError):
    """Snapshot is still building and must not be deleted."""


# 快照全量导出里的敏感字段 → 实际承载它们的图属性键。
# 这三项默认全不含；要带出必须显式 include，且需要 data.manage 权限。
SNAPSHOT_SENSITIVE_FIELDS: dict[str, tuple[str, ...]] = {
    "evidence_text": ("source_text", "text_span"),
    "source_url": ("source_url",),
    "job_definition": ("definition",),
}


@dataclass(frozen=True, slots=True)
class SnapshotBuildResult:
    snapshot_id: str
    label: str | None
    job_count: int
    skill_count: int
    field_count: int
    evidence_count: int
    source_count: int
    edge_count: int
    created_at: datetime
    rebuild_performed: bool


@dataclass(frozen=True, slots=True)
class SnapshotExportPage:
    returned_node_count: int
    returned_edge_count: int
    total_node_count: int
    total_edge_count: int
    next_cursor: str | None
    has_more: bool


@dataclass(frozen=True, slots=True)
class SnapshotExport:
    snapshot_id: str
    label: str | None
    created_at: datetime
    nodes: list[dict[str, Any]]
    edges: list[dict[str, Any]]
    stats: dict[str, int]
    part: str = "all"
    included: tuple[str, ...] = ()
    page: SnapshotExportPage | None = None


@dataclass(frozen=True, slots=True)
class SnapshotSummary:
    snapshot_id: str
    label: str | None
    status: str
    created_at: datetime
    rebuild_started_at: datetime | None
    rebuild_completed_at: datetime | None
    rebuild_duration_ms: int | None
    rebuild_performed: bool
    stats: dict[str, int]
    created_by: str | None


@dataclass(frozen=True, slots=True)
class SnapshotPage:
    items: tuple[SnapshotSummary, ...]
    page: int
    page_size: int
    total: int
    has_more: bool


@dataclass(frozen=True, slots=True)
class SnapshotCompositionEntry:
    key: str
    count: int
    share: float


@dataclass(frozen=True, slots=True)
class SnapshotDetail:
    summary: SnapshotSummary
    failure_reason: str | None
    by_node_kind: tuple[SnapshotCompositionEntry, ...]
    by_rel_type: tuple[SnapshotCompositionEntry, ...]
    payload_bytes: int
    export_href: str


@dataclass(frozen=True, slots=True)
class ProjectionFailure:
    resource_id: str
    desired_revision_no: int
    synced_revision_no: int
    retry_count: int
    next_retry_at: datetime | None
    updated_at: datetime
    last_error: str | None


@dataclass(frozen=True, slots=True)
class SnapshotRef:
    snapshot_id: str
    created_at: datetime
    status: str


@dataclass(frozen=True, slots=True)
class ProjectionFreshness:
    as_of: datetime
    overall: str
    synced_count: int
    pending_count: int
    failed_count: int
    max_revision_lag: int
    oldest_pending_since: datetime | None
    last_synced_at: datetime | None
    failures: tuple[ProjectionFailure, ...]
    latest_snapshot: SnapshotRef | None


class GraphService:
    """Read graph views and manage durable snapshots."""

    def __init__(
        self,
        postgres_session_factory: AsyncSessionFactory,
        neo4j_session_factory: Neo4jSessionFactory,
        workspace_id: str = DEFAULT_WORKSPACE_ID,
        dashboard_cache: DashboardCache | None = None,
    ) -> None:
        self._postgres_session_factory = postgres_session_factory
        self._neo4j_session_factory = neo4j_session_factory
        self._workspace_id = workspace_id
        self._dashboard_cache = dashboard_cache

    async def get_job_graph(self, job_id: str) -> dict[str, Any]:
        async with self._neo4j_session_factory() as session:
            repository = Neo4jGraphRepository(await session.begin_transaction())
            try:
                graph = await repository.read_job_graph(
                    job_id,
                    workspace_id=self._workspace_id,
                )
            except JobGraphNotFoundError:
                raise
            return graph

    async def get_field_graph(self, field_code: str) -> dict[str, Any]:
        async with self._neo4j_session_factory() as session:
            repository = Neo4jGraphRepository(await session.begin_transaction())
            try:
                graph = await repository.read_field_graph(
                    field_code,
                    workspace_id=self._workspace_id,
                )
            except FieldGraphNotFoundError:
                raise
            return graph

    async def get_dashboard_graph(
        self,
        *,
        field: str | None = None,
        level: str | None = None,
        category: str | None = None,
        job_limit: int = 80,
        edge_limit: int = 400,
        edge_priority: str = "semantic",
        per_job_edge_floor: int = 3,
        job_offset: int = 0,
    ) -> dict[str, Any]:
        loaded = False

        async def load() -> dict[str, Any]:
            nonlocal loaded
            loaded = True
            as_of = datetime.now(UTC)
            async with self._neo4j_session_factory() as session:
                repository = Neo4jGraphRepository(await session.begin_transaction())
                graph = await repository.read_dashboard_graph(
                    workspace_id=self._workspace_id,
                    field=field,
                    level=level,
                    category=category,
                    job_limit=job_limit,
                    edge_limit=edge_limit,
                    edge_priority=edge_priority,
                    per_job_edge_floor=per_job_edge_floor,
                    job_offset=job_offset,
                )
            field_names = await self._field_display_names(
                {node.get("field") for node in graph["nodes"]}
            )
            return {
                "as_of": as_of,
                "field": field,
                "level": level,
                "category": category,
                "job_limit": job_limit,
                "edge_limit": edge_limit,
                "edge_priority": edge_priority,
                "per_job_edge_floor": per_job_edge_floor,
                "job_offset": job_offset,
                "suggested_filters": _dashboard_suggested_filters(
                    graph,
                    field=field,
                    level=level,
                    category=category,
                    field_names=field_names,
                ),
                **graph,
            }

        if self._dashboard_cache is None:
            graph = await load()
        else:
            graph = await self._dashboard_cache.get_or_load(
                workspace_id=self._workspace_id,
                block=DashboardCacheBlock.GRAPH,
                parameters=(
                    field,
                    level,
                    category,
                    job_limit,
                    edge_limit,
                    edge_priority,
                    per_job_edge_floor,
                    job_offset,
                ),
                loader=load,
            )

        # as_of 在 loader 里生成；命中缓存时它是旧值，前端必须能分辨这一点。
        as_of = graph["as_of"]
        ttl_seconds = (
            self._dashboard_cache.ttl_seconds
            if self._dashboard_cache is not None
            else None
        )
        return {
            **graph,
            "cache": {
                "hit": not loaded,
                "as_of": as_of,
                "stale_seconds": max(0.0, (datetime.now(UTC) - as_of).total_seconds()),
                "ttl_seconds": ttl_seconds,
            },
        }

    async def search_graph_nodes(
        self,
        *,
        query: str | None = None,
        node_kinds: Sequence[str] | None = None,
        field: str | None = None,
        level: str | None = None,
        category: str | None = None,
        snapshot_id: str | None = None,
        page: int = 1,
        page_size: int = 20,
    ) -> dict[str, Any]:
        """跨类型服务端搜索：Job / Field / Skill 同一套排名口径，Skill 兼查别名。"""
        kinds = tuple(node_kinds) if node_kinds else DEFAULT_SEARCH_NODE_KINDS
        normalized_query = _normalize_query(query)
        offset = (page - 1) * page_size
        alias_ranks: dict[str, int] = {}
        if normalized_query is not None and "Skill" in kinds:
            alias_ranks = await self._skill_alias_ranks(normalized_query)

        if snapshot_id is not None:
            payload = await self._load_snapshot_payload(snapshot_id)
            hits, by_kind = _search_snapshot_nodes(
                payload,
                query=normalized_query,
                node_kinds=kinds,
                field=field,
                level=level,
                category=category,
                alias_ranks=alias_ranks,
                offset=offset,
                limit=page_size,
            )
        else:
            async with self._neo4j_session_factory() as session:
                repository = Neo4jGraphRepository(await session.begin_transaction())
                hits, by_kind = await repository.search_nodes(
                    workspace_id=self._workspace_id,
                    query=normalized_query,
                    node_kinds=kinds,
                    field=field,
                    level=level,
                    category=category,
                    alias_ranks=alias_ranks,
                    offset=offset,
                    limit=page_size,
                )

        items = await self._decorate_hits(hits)
        total = sum(by_kind.values())
        return {
            "items": items,
            "page": page,
            "page_size": page_size,
            "total": total,
            "has_more": offset + len(items) < total,
            "by_kind": [
                {"kind": kind, "count": int(by_kind.get(kind, 0))}
                for kind in sorted(kinds)
            ],
        }

    async def get_node_neighbors(
        self,
        *,
        node_id: str,
        hops: int = 1,
        limit: int = 100,
        cursor: str | None = None,
        node_kinds: Sequence[str] | None = None,
        rel_types: Sequence[str] | None = None,
        min_weight: float | None = None,
        min_confidence: float | None = None,
        exclude_node_ids: Sequence[str] = (),
        snapshot_id: str | None = None,
        order_by: str = "weight",
    ) -> dict[str, Any]:
        """增量展开一个节点的邻域；exclude_node_ids 里的节点只补边不补点。"""
        label, business_id = parse_node_id(node_id)
        kinds = tuple(node_kinds) if node_kinds else GRAPH_NODE_LABELS
        types = tuple(rel_types) if rel_types else GRAPH_REL_TYPES
        # 去重但保留调用方顺序，避免同一个 node_id 重复占用参数体积。
        excluded = tuple(dict.fromkeys(exclude_node_ids))
        offset = decode_graph_cursor(cursor)

        if snapshot_id is not None:
            payload = await self._load_snapshot_payload(snapshot_id)
            center, neighbors, edges, by_kind, by_rel_type = _snapshot_neighborhood(
                payload,
                label=label,
                business_id=business_id,
                hops=hops,
                node_kinds=kinds,
                rel_types=types,
                min_weight=min_weight,
                min_confidence=min_confidence,
                exclude_node_ids=excluded,
                order_by=order_by,
                offset=offset,
                limit=limit,
            )
        else:
            async with self._neo4j_session_factory() as session:
                repository = Neo4jGraphRepository(await session.begin_transaction())
                center = await repository.read_graph_node(
                    workspace_id=self._workspace_id,
                    label=label,
                    business_id=business_id,
                )
                neighbors = await repository.read_node_neighbors(
                    workspace_id=self._workspace_id,
                    label=label,
                    business_id=business_id,
                    hops=hops,
                    node_kinds=kinds,
                    rel_types=types,
                    min_weight=min_weight,
                    min_confidence=min_confidence,
                    exclude_node_ids=excluded,
                    order_by=order_by,
                    offset=offset,
                    limit=limit,
                )
                edges = await repository.read_node_neighbor_edges(
                    workspace_id=self._workspace_id,
                    scope_element_ids=[
                        center["element_id"],
                        *(neighbor["element_id"] for neighbor in neighbors),
                    ],
                    visible_node_ids=excluded,
                    rel_types=types,
                    min_weight=min_weight,
                    min_confidence=min_confidence,
                    edge_limit=NEIGHBOR_EDGE_LIMIT,
                )
                by_kind, by_rel_type = await repository.count_node_neighbors(
                    workspace_id=self._workspace_id,
                    label=label,
                    business_id=business_id,
                    hops=hops,
                    node_kinds=kinds,
                    rel_types=types,
                    min_weight=min_weight,
                    min_confidence=min_confidence,
                )

        return _neighborhood_payload(
            center=center,
            neighbors=neighbors,
            edges=edges,
            node_kinds=kinds,
            rel_types=types,
            by_kind=by_kind,
            by_rel_type=by_rel_type,
            offset=offset,
            limit=limit,
        )

    async def get_graph_facets(
        self,
        *,
        query: str | None = None,
        node_kinds: Sequence[str] | None = None,
        rel_types: Sequence[str] | None = None,
        field: str | None = None,
        level: str | None = None,
        category: str | None = None,
        min_weight: float | None = None,
        min_confidence: float | None = None,
        snapshot_id: str | None = None,
        facets: Sequence[str] | None = None,
    ) -> dict[str, Any]:
        """图导航的分面计数，过滤参数与 GET /graphs/nodes、/graphs/dashboard 同源。

        **每个分面的 count 采用 OLAP facet 口径**：计算某个分面时**排除该分面自身
        的过滤条件**，其余条件照常生效。所以用户勾了「高级」之后，level 分面里的
        「初级 / 中级」仍然显示真实可选数量，而不是被自己的过滤条件压成 0 —— 否则
        分面只会告诉用户「你已经选了什么」，而不是「你还能选什么」。

        节点分面（node_kind / field / level / skill_category）走与
        GET /graphs/nodes 完全一致的节点谓词；边分面（rel_type /
        confidence_bucket）走邻域展开的边谓词，端点按 dashboard 图的口径收敛
        —— field / level 只约束 Job 端点、category 只约束 Skill 端点，q 不参与
        边计数。给了 snapshot_id 就在该快照内重放，缺省统计实时 Neo4j 投影。
        """
        as_of = datetime.now(UTC)
        kinds = tuple(node_kinds) if node_kinds else FACET_NODE_KINDS
        types = tuple(rel_types) if rel_types else GRAPH_REL_TYPES
        wanted = tuple(dict.fromkeys(facets)) if facets else GRAPH_FACET_NAMES
        normalized_query = _normalize_query(query)
        alias_ranks: dict[str, int] = {}
        if normalized_query is not None:
            # node_kind 分面会放开 node_kinds，Skill 随时可能进结果，别名一律先解析。
            alias_ranks = await self._skill_alias_ranks(normalized_query)

        if snapshot_id is not None:
            payload = await self._load_snapshot_payload(snapshot_id)
            counts, total_node_count, total_edge_count = _snapshot_facet_counts(
                payload,
                facets=wanted,
                query=normalized_query,
                node_kinds=kinds,
                rel_types=types,
                field=field,
                level=level,
                category=category,
                min_weight=min_weight,
                min_confidence=min_confidence,
                alias_ranks=alias_ranks,
            )
        else:
            counts, total_node_count, total_edge_count = await self._live_facet_counts(
                facets=wanted,
                query=normalized_query,
                node_kinds=kinds,
                rel_types=types,
                field=field,
                level=level,
                category=category,
                min_weight=min_weight,
                min_confidence=min_confidence,
                alias_skill_ids=sorted(alias_ranks),
            )

        field_codes: set[str | None] = set(counts.get("field", {}))
        field_codes.add(field)
        display_names = await self._field_display_names(field_codes)
        return {
            "as_of": as_of,
            "applied_filters": {
                "snapshot_id": snapshot_id,
                "q": normalized_query,
                "field": field,
                "level": level,
                "category": category,
                # 回显服务端补齐默认值之后实际生效的集合，便于排查口径漂移。
                "node_kinds": list(kinds),
                "rel_types": list(types),
                "min_weight": min_weight,
                "min_confidence": min_confidence,
                "facets": list(wanted),
            },
            "total_node_count": total_node_count,
            "total_edge_count": total_edge_count,
            "facets": _facet_groups(
                counts,
                wanted=wanted,
                field=field,
                level=level,
                category=category,
                selected_node_kinds=tuple(node_kinds or ()),
                selected_rel_types=tuple(rel_types or ()),
                min_confidence=min_confidence,
                field_names=display_names,
            ),
        }

    async def _live_facet_counts(
        self,
        *,
        facets: Sequence[str],
        query: str | None,
        node_kinds: Sequence[str],
        rel_types: Sequence[str],
        field: str | None,
        level: str | None,
        category: str | None,
        min_weight: float | None,
        min_confidence: float | None,
        alias_skill_ids: Sequence[str],
    ) -> tuple[dict[str, dict[str, int]], int, int]:
        counts: dict[str, dict[str, int]] = {}
        node_cache: dict[tuple[Any, ...], dict[str, int]] = {}
        edge_cache: dict[tuple[Any, ...], dict[str, int]] = {}
        async with self._neo4j_session_factory() as session:
            repository = Neo4jGraphRepository(await session.begin_transaction())

            async def node_counts(
                facet: str,
                *,
                kinds: Sequence[str],
                field_filter: str | None,
                level_filter: str | None,
                category_filter: str | None,
            ) -> dict[str, int]:
                # 总量与「过滤条件恰好是默认值」的分面参数完全一致，缓存直接省掉一次往返。
                key = (
                    facet,
                    tuple(kinds),
                    field_filter,
                    level_filter,
                    category_filter,
                )
                if key not in node_cache:
                    node_cache[key] = await repository.count_node_facet(
                        workspace_id=self._workspace_id,
                        facet=facet,
                        query=query,
                        node_kinds=kinds,
                        field=field_filter,
                        level=level_filter,
                        category=category_filter,
                        alias_skill_ids=alias_skill_ids,
                    )
                return node_cache[key]

            async def edge_counts(
                facet: str,
                *,
                types: Sequence[str],
                confidence_filter: float | None,
            ) -> dict[str, int]:
                key = (facet, tuple(types), confidence_filter)
                if key not in edge_cache:
                    edge_cache[key] = await repository.count_edge_facet(
                        workspace_id=self._workspace_id,
                        facet=facet,
                        rel_types=types,
                        field=field,
                        level=level,
                        category=category,
                        min_weight=min_weight,
                        min_confidence=confidence_filter,
                    )
                return edge_cache[key]

            total_node_count = sum(
                (
                    await node_counts(
                        "node_kind",
                        kinds=node_kinds,
                        field_filter=field,
                        level_filter=level,
                        category_filter=category,
                    )
                ).values()
            )
            total_edge_count = sum(
                (
                    await edge_counts(
                        "rel_type",
                        types=rel_types,
                        confidence_filter=min_confidence,
                    )
                ).values()
            )

            if "node_kind" in facets:
                counts["node_kind"] = await node_counts(
                    "node_kind",
                    kinds=FACET_NODE_KINDS,
                    field_filter=field,
                    level_filter=level,
                    category_filter=category,
                )
            if "field" in facets:
                counts["field"] = await node_counts(
                    "field",
                    kinds=node_kinds,
                    field_filter=None,
                    level_filter=level,
                    category_filter=category,
                )
            if "level" in facets:
                counts["level"] = await node_counts(
                    "level",
                    kinds=node_kinds,
                    field_filter=field,
                    level_filter=None,
                    category_filter=category,
                )
            if "skill_category" in facets:
                counts["skill_category"] = await node_counts(
                    "skill_category",
                    kinds=node_kinds,
                    field_filter=field,
                    level_filter=level,
                    category_filter=None,
                )
            if "rel_type" in facets:
                counts["rel_type"] = await edge_counts(
                    "rel_type",
                    types=GRAPH_REL_TYPES,
                    confidence_filter=min_confidence,
                )
            if "confidence_bucket" in facets:
                counts["confidence_bucket"] = await edge_counts(
                    "confidence_bucket",
                    types=rel_types,
                    confidence_filter=None,
                )
        return counts, total_node_count, total_edge_count

    async def get_skill_hub(
        self,
        *,
        skill_id: str,
        requirement: str = "any",
        field: str | None = None,
        level: str | None = None,
        job_limit: int = 50,
        co_occurrence_limit: int = 20,
        include_evidence: bool = False,
    ) -> dict[str, Any]:
        """单个技能点的中心视图：需求强度、分布、代表岗位与共现技能。

        全部走 PostgreSQL 的「已发布岗位 × 最新已发布版本技能」扫描面；
        共现技能由一次 SQL 自连接 GROUP BY 得出，Python 只做 Jaccard / Lift 的
        除法。``requirement`` 只收敛锚定技能所在的岗位集合，不过滤伙伴技能自身
        的必备/加分属性。
        """
        async with self._postgres_session_factory() as pg_session:
            set_workspace_scope(pg_session, self._workspace_id)
            repository = GraphSkillHubRepository(pg_session, self._workspace_id)
            skill = await repository.get_skill(skill_id)
            if skill is None:
                raise SkillHubNotFoundError(f"技能不存在: {skill_id}")
            scope = {
                "skill_id": skill_id,
                "requirement": requirement,
                "field": field,
                "level": level,
            }
            aliases = await repository.aliases(skill_id)
            demand = await repository.demand(**scope)
            total_job_count = await repository.total_job_count(
                field=field,
                level=level,
            )
            by_field = await repository.counts_by_field(**scope)
            by_level = await repository.counts_by_level(**scope)
            jobs = await repository.jobs(**scope, limit=job_limit)
            co_rows = await repository.co_occurring_skills(
                **scope,
                limit=co_occurrence_limit,
            )
            evidence: list[dict[str, Any]] = []
            if include_evidence:
                evidence = await repository.evidence_preview(
                    **scope,
                    limit=SKILL_HUB_EVIDENCE_LIMIT,
                )
            field_names = await repository.field_names(
                [code for code, _ in by_field]
                + [str(job["field"]) for job in jobs if job.get("field")]
            )
        return _skill_hub_payload(
            skill=skill,
            aliases=aliases,
            demand=demand,
            total_job_count=total_job_count,
            by_field=by_field,
            by_level=by_level,
            jobs=jobs,
            co_rows=co_rows,
            evidence=evidence,
            include_evidence=include_evidence,
            field_names=field_names,
        )

    async def _decorate_hits(
        self,
        hits: Sequence[dict[str, Any]],
    ) -> list[dict[str, Any]]:
        """补上只有 PostgreSQL 才有的领域名，以及前端下钻用的 href。"""
        display_names = await self._field_display_names(
            {hit.get("field") for hit in hits}
        )
        items: list[dict[str, Any]] = []
        for hit in hits:
            field_code = hit.get("field")
            field_name = display_names.get(field_code) if field_code else None
            sublabel = hit.get("sublabel")
            if hit["node_type"] == "field" and sublabel is None:
                sublabel = field_name
            items.append(
                {
                    "node_id": hit["node_id"],
                    "node_type": hit["node_type"],
                    "label": hit["label"],
                    "sublabel": sublabel,
                    "field": field_code,
                    "field_name": field_name,
                    "level": hit.get("level"),
                    "category": hit.get("category"),
                    "degree": int(hit.get("degree") or 0),
                    "matched_on": hit["matched_on"],
                    "business_id": hit["business_id"],
                    "drilldown_href": _drilldown_href(
                        hit["node_type"],
                        hit["business_id"],
                        hit["node_id"],
                    ),
                }
            )
        return items

    async def _skill_alias_ranks(self, query: str) -> dict[str, int]:
        """按别名反查技能，并给出与名称同一口径的排名（精确 > 前缀 > 包含）。"""
        pattern = f"%{query}%"
        async with self._postgres_session_factory() as pg_session:
            set_workspace_scope(pg_session, self._workspace_id)
            rows = (
                await pg_session.execute(
                    select(SkillAlias.skill_id, SkillAlias.normalized_alias)
                    .where(
                        or_(
                            SkillAlias.normalized_alias.ilike(pattern),
                            SkillAlias.alias.ilike(pattern),
                        )
                    )
                    .order_by(SkillAlias.alias_id)
                    .limit(MAX_ALIAS_CANDIDATES)
                )
            ).all()
        ranks: dict[str, int] = {}
        for skill_id, normalized_alias in rows:
            rank = _match_rank(str(normalized_alias or "").lower(), query)
            # ilike 命中但 normalized_alias 没命中时，说明是原文别名命中，按“包含”计。
            rank = 2 if rank is None else rank
            key = str(skill_id)
            if rank < ranks.get(key, 9):
                ranks[key] = rank
        return ranks

    async def _field_display_names(
        self,
        codes: set[str | None],
    ) -> dict[str, str]:
        wanted = sorted({code for code in codes if code})
        if not wanted:
            return {}
        async with self._postgres_session_factory() as pg_session:
            set_workspace_scope(pg_session, self._workspace_id)
            rows = (
                await pg_session.execute(
                    select(
                        OccupationField.code,
                        OccupationField.display_name,
                    ).where(OccupationField.code.in_(wanted))
                )
            ).all()
        return {str(code): str(name) for code, name in rows if name}

    async def _load_snapshot_payload(self, snapshot_id: str) -> dict[str, Any]:
        async with self._postgres_session_factory() as pg_session:
            set_workspace_scope(pg_session, self._workspace_id)
            snapshot = await GraphSnapshotRepository(pg_session).get(snapshot_id)
            return snapshot.payload or {}

    async def build_snapshot(
        self,
        *,
        rebuild: bool = False,
        label: str | None = None,
    ) -> SnapshotBuildResult:
        snapshot_id = f"snapshot_{uuid4().hex[:16]}"
        started_at = datetime.now(UTC)

        if rebuild:
            from artifex.graph.rebuild import GraphRebuilder

            rebuilder = GraphRebuilder(
                self._postgres_session_factory,
                self._neo4j_session_factory,
                workspace_id=self._workspace_id,
            )
            await rebuilder.rebuild(replace=True)
            if self._dashboard_cache is not None:
                self._dashboard_cache.invalidate(
                    workspace_id=self._workspace_id,
                    blocks=(DashboardCacheBlock.GRAPH,),
                )

        async with self._neo4j_session_factory() as neo4j_session:
            repository = Neo4jGraphRepository(await neo4j_session.begin_transaction())
            graph_data = await repository.read_full_graph(
                workspace_id=self._workspace_id
            )

        stats = graph_data["stats"]
        edge_count = len(graph_data["edges"])
        completed_at = datetime.now(UTC)

        snapshot = GraphSnapshot(
            snapshot_id=snapshot_id,
            label=label,
            job_count=stats["job_count"],
            skill_count=stats["skill_count"],
            field_count=stats["field_count"],
            evidence_count=stats["evidence_count"],
            source_count=stats["source_count"],
            edge_count=edge_count,
            payload=graph_data,
            rebuild_started_at=started_at if rebuild else None,
            rebuild_completed_at=completed_at if rebuild else None,
            status="ready",
        )

        async with self._postgres_session_factory() as pg_session:
            set_workspace_scope(pg_session, self._workspace_id)
            pg_repository = GraphSnapshotRepository(pg_session)
            await pg_repository.create(snapshot)
            await pg_session.commit()

        return SnapshotBuildResult(
            snapshot_id=snapshot_id,
            label=label,
            job_count=stats["job_count"],
            skill_count=stats["skill_count"],
            field_count=stats["field_count"],
            evidence_count=stats["evidence_count"],
            source_count=stats["source_count"],
            edge_count=edge_count,
            created_at=completed_at,
            rebuild_performed=rebuild,
        )

    async def list_snapshots(
        self,
        *,
        page: int = 1,
        page_size: int = 20,
        status: str | None = None,
        label_contains: str | None = None,
        created_after: datetime | None = None,
        created_before: datetime | None = None,
        order_by: str = "created_at",
        order: str = "desc",
    ) -> SnapshotPage:
        async with self._postgres_session_factory() as pg_session:
            set_workspace_scope(pg_session, self._workspace_id)
            repository = GraphSnapshotRepository(pg_session)
            snapshots, total = await repository.list(
                page=page,
                page_size=page_size,
                status=status,
                label_contains=label_contains,
                created_after=created_after,
                created_before=created_before,
                order_by=order_by,
                order=order,
            )
        items = tuple(_snapshot_summary(snapshot) for snapshot in snapshots)
        return SnapshotPage(
            items=items,
            page=page,
            page_size=page_size,
            total=total,
            has_more=(page - 1) * page_size + len(items) < total,
        )

    async def get_snapshot_detail(self, snapshot_id: str) -> SnapshotDetail:
        async with self._postgres_session_factory() as pg_session:
            set_workspace_scope(pg_session, self._workspace_id)
            repository = GraphSnapshotRepository(pg_session)
            # 先确认快照存在且属于当前 Workspace，再做构成统计。
            snapshot = await repository.get_metadata(snapshot_id)
            summary = _snapshot_summary(snapshot)
            composition = await repository.get_composition(snapshot_id)
        return SnapshotDetail(
            summary=summary,
            failure_reason=sanitize_error_text(
                getattr(snapshot, "failure_reason", None)
            ),
            by_node_kind=_composition_entries(composition.node_kinds),
            by_rel_type=_composition_entries(composition.rel_types),
            payload_bytes=composition.payload_bytes,
            export_href=f"/api/v1/graphs/snapshots/{snapshot_id}/export",
        )

    async def delete_snapshot(
        self,
        snapshot_id: str,
        *,
        actor_type: str | None = None,
        actor_id: str | None = None,
        request_id: str | None = None,
    ) -> None:
        async with self._postgres_session_factory() as pg_session:
            set_workspace_scope(pg_session, self._workspace_id)
            repository = GraphSnapshotRepository(pg_session)
            snapshot = await repository.get_metadata(snapshot_id)
            if snapshot.status == "building":
                raise GraphSnapshotBuildingError(
                    f"图谱快照正在构建中，无法删除: {snapshot_id}"
                )
            label = snapshot.label
            created_at = snapshot.created_at
            stats = _snapshot_stats(snapshot)
            await repository.delete(snapshot_id)
            AuditLogRepository(pg_session).record_graph_snapshot_deleted(
                snapshot_id=snapshot_id,
                label=label,
                created_at=created_at,
                stats=stats,
                actor_type=actor_type,
                actor_id=actor_id,
                request_id=request_id,
            )
            await pg_session.commit()

    async def get_projection_freshness(
        self,
        *,
        include_failures: bool = False,
        failure_limit: int = 10,
    ) -> ProjectionFreshness:
        as_of = datetime.now(UTC)
        async with self._postgres_session_factory() as pg_session:
            set_workspace_scope(pg_session, self._workspace_id)
            freshness_repository = GraphProjectionFreshnessRepository(pg_session)
            summary = await freshness_repository.summarize()
            failures = (
                await freshness_repository.list_failures(failure_limit)
                if include_failures
                else ()
            )
            latest = await GraphSnapshotRepository(pg_session).get_latest()

        if summary.failed_count > 0:
            overall = "degraded"
        elif summary.pending_count > 0:
            overall = "lagging"
        else:
            overall = "fresh"

        return ProjectionFreshness(
            as_of=as_of,
            overall=overall,
            synced_count=summary.synced_count,
            pending_count=summary.pending_count,
            failed_count=summary.failed_count,
            max_revision_lag=summary.max_revision_lag,
            oldest_pending_since=_as_utc(summary.oldest_pending_since),
            last_synced_at=_as_utc(summary.last_synced_at),
            failures=tuple(
                ProjectionFailure(
                    resource_id=row.resource_id,
                    desired_revision_no=row.desired_revision_no,
                    synced_revision_no=row.synced_revision_no,
                    retry_count=row.retry_count,
                    next_retry_at=_as_utc(row.next_retry_at),
                    updated_at=_as_utc(row.updated_at),
                    last_error=sanitize_error_text(row.last_error),
                )
                for row in failures
            ),
            latest_snapshot=(
                SnapshotRef(
                    snapshot_id=latest.snapshot_id,
                    created_at=_as_utc(latest.created_at),
                    status=latest.status,
                )
                if latest is not None
                else None
            ),
        )

    async def export_snapshot(
        self,
        snapshot_id: str,
        *,
        include: Sequence[str] = (),
        part: str = "all",
        cursor: str | None = None,
        limit: int | None = None,
    ) -> SnapshotExport:
        """
        导出快照，按 ``include`` 决定是否带出敏感原文，并按游标窗口分页。

        ``include`` 只允许调用方**已经通过权限校验**的项；未列入的敏感字段一律
        置 null，不做删除 —— 键位保持稳定，前端才能分辨「没有这个字段」和
        「有但看不到」。

        返回的 ``included`` 就是本次**实际带出**的字段集合。本层不区分「未请求」
        与「权限不足」（两者在这里都只是不在 ``include`` 里），那份三分清单由
        路由层组装：它才知道调用方原本请求了什么、以及被权限扣掉了什么。
        """
        granted = tuple(
            name for name in SNAPSHOT_SENSITIVE_FIELDS if name in set(include)
        )
        node_offset, edge_offset = decode_snapshot_cursor(cursor)
        async with self._postgres_session_factory() as pg_session:
            set_workspace_scope(pg_session, self._workspace_id)
            repository = GraphSnapshotRepository(pg_session)
            snapshot = await repository.get(snapshot_id)
            payload = snapshot.payload or {}
            created_at = snapshot.created_at
            if created_at is not None and created_at.tzinfo is None:
                created_at = created_at.replace(tzinfo=UTC)
            all_nodes = list(payload.get("nodes", []))
            all_edges = list(payload.get("edges", []))
            stats = {
                "job_count": snapshot.job_count,
                "skill_count": snapshot.skill_count,
                "field_count": snapshot.field_count,
                "evidence_count": snapshot.evidence_count,
                "source_count": snapshot.source_count,
                "edge_count": snapshot.edge_count,
            }

        wants_nodes = part in ("all", "nodes")
        wants_edges = part in ("all", "edges")
        budget = len(all_nodes) + len(all_edges) if limit is None else limit
        nodes_window: list[dict[str, Any]] = []
        edges_window: list[dict[str, Any]] = []
        if wants_nodes:
            nodes_window = all_nodes[node_offset : node_offset + budget]
        remaining = budget - len(nodes_window)
        if wants_edges and remaining > 0:
            edges_window = all_edges[edge_offset : edge_offset + remaining]

        next_node_offset = node_offset + len(nodes_window)
        next_edge_offset = edge_offset + len(edges_window)
        has_more = (wants_nodes and next_node_offset < len(all_nodes)) or (
            wants_edges and next_edge_offset < len(all_edges)
        )
        page = SnapshotExportPage(
            returned_node_count=len(nodes_window),
            returned_edge_count=len(edges_window),
            total_node_count=len(all_nodes) if wants_nodes else 0,
            total_edge_count=len(all_edges) if wants_edges else 0,
            next_cursor=(
                encode_snapshot_cursor(next_node_offset, next_edge_offset)
                if has_more
                else None
            ),
            has_more=has_more,
        )
        return SnapshotExport(
            snapshot_id=snapshot.snapshot_id,
            label=snapshot.label,
            created_at=created_at,
            nodes=[_redact_snapshot_node(node, granted) for node in nodes_window],
            edges=[_redact_snapshot_edge(edge, granted) for edge in edges_window],
            stats=stats,
            part=part,
            included=granted,
            page=page,
        )


class GraphNodeCursorError(ValueError):
    """邻居展开游标不可解析。"""


class GraphSnapshotCursorError(ValueError):
    """快照导出游标不可解析。"""


class SkillHubNotFoundError(LookupError):
    """技能中心视图的锚定技能在当前 Workspace 不存在。"""


_DASHBOARD_SUGGESTION_LIMIT = 6


def _dashboard_suggested_filters(
    graph: dict[str, Any],
    *,
    field: str | None,
    level: str | None,
    category: str | None,
    field_names: dict[str, str],
) -> list[dict[str, Any]]:
    """
    图被截断时，给出「再收窄一层就能看全」的候选过滤条件。

    ``would_return`` 是**本次返回窗口内**该取值的岗位数，不是全库计数 —— 全库
    计数需要每个维度各一次额外聚合查询，代价与收益不匹配。前端把它当作量级提示
    展示，不要当作精确总数。
    """
    truncation = graph.get("truncation") or {}
    jobs_truncated = bool((truncation.get("jobs") or {}).get("truncated"))
    edges_truncated = bool((truncation.get("edges") or {}).get("truncated"))
    if not (jobs_truncated or edges_truncated):
        return []

    job_nodes = [
        node for node in graph.get("nodes", ()) if node.get("node_type") == "job"
    ]
    skill_nodes = [
        node for node in graph.get("nodes", ()) if node.get("node_type") == "skill"
    ]
    counters: list[tuple[str, dict[str, int]]] = []
    if field is None:
        counters.append(("field", _count_values(job_nodes, "field")))
    if level is None:
        counters.append(("level", _count_values(job_nodes, "level")))
    if category is None:
        counters.append(("skill_category", _count_values(skill_nodes, "category")))

    suggestions: list[dict[str, Any]] = []
    for dimension, counts in counters:
        for value, count in counts.items():
            label = field_names.get(value, value) if dimension == "field" else value
            suggestions.append(
                {
                    "dimension": dimension,
                    "value": value,
                    "label": label,
                    "would_return": count,
                }
            )
    suggestions.sort(
        key=lambda item: (-item["would_return"], item["dimension"], item["value"])
    )
    return suggestions[:_DASHBOARD_SUGGESTION_LIMIT]


def _count_values(nodes: list[dict[str, Any]], key: str) -> dict[str, int]:
    counts: dict[str, int] = {}
    for node in nodes:
        value = node.get(key)
        if not isinstance(value, str) or not value:
            continue
        counts[value] = counts.get(value, 0) + 1
    return counts


def _confidence_bucket(confidence: Any) -> str:
    """把一条边的置信度落到分桶；没写 confidence 的边落 unknown，不假装高置信。"""
    if confidence is None:
        return "unknown"
    value = float(confidence)
    for name, lower in CONFIDENCE_BUCKET_BOUNDS:
        if value >= lower:
            return name
    return "low"


def _selected_confidence_buckets(min_confidence: float | None) -> frozenset[str]:
    """confidence_bucket 的过滤条件是阈值不是取值，整桶都在阈值之上才算被选中。"""
    if min_confidence is None:
        return frozenset()
    selected = {
        name for name, lower in CONFIDENCE_BUCKET_BOUNDS if lower >= min_confidence
    }
    # 未标注置信度的边在阈值比较里按 1.0 处理，与 Cypher 的 coalesce 保持一致。
    if min_confidence <= 1.0:
        selected.add("unknown")
    return frozenset(selected)


def _facet_buckets(
    counts: dict[str, int],
    *,
    universe: Sequence[str] = (),
    labels: dict[str, str] | None = None,
    label_of: Any = None,
    selected: frozenset[str] = frozenset(),
) -> list[dict[str, Any]]:
    """把一个分面的原始计数整形成桶；``universe`` 里的取值零填充后仍然出现。"""
    values = list(dict.fromkeys((*universe, *sorted(counts), *sorted(selected))))
    total = sum(counts.values())
    buckets = [
        {
            "value": value,
            "label": (
                label_of(value)
                if label_of is not None
                else (labels or {}).get(value, value)
            ),
            "count": counts.get(value, 0),
            "share": (
                round(counts.get(value, 0) / total, 4) if total else 0.0
            ),
            "selected": value in selected,
        }
        for value in values
    ]
    buckets.sort(key=lambda bucket: (-bucket["count"], bucket["value"]))
    return buckets


def _facet_groups(
    counts: dict[str, dict[str, int]],
    *,
    wanted: Sequence[str],
    field: str | None,
    level: str | None,
    category: str | None,
    selected_node_kinds: Sequence[str],
    selected_rel_types: Sequence[str],
    min_confidence: float | None,
    field_names: dict[str, str],
) -> dict[str, list[dict[str, Any]]]:
    """未被请求的分面留空数组，键位始终齐全，前端不用做存在性判断。"""
    groups: dict[str, list[dict[str, Any]]] = {
        name: [] for name in GRAPH_FACET_NAMES
    }
    if "node_kind" in wanted:
        groups["node_kind"] = _facet_buckets(
            counts.get("node_kind", {}),
            universe=FACET_NODE_KINDS,
            labels=_NODE_KIND_LABELS,
            selected=frozenset(selected_node_kinds),
        )
    if "rel_type" in wanted:
        groups["rel_type"] = _facet_buckets(
            counts.get("rel_type", {}),
            universe=GRAPH_REL_TYPES,
            labels=_REL_TYPE_LABELS,
            selected=frozenset(selected_rel_types),
        )
    if "field" in wanted:
        # 领域没有固定枚举，只把当前选中的领域补进去，保证前端能画出激活态。
        groups["field"] = _facet_buckets(
            counts.get("field", {}),
            label_of=lambda code: field_names.get(code, code),
            selected=frozenset({field} if field else ()),
        )
    if "level" in wanted:
        groups["level"] = _facet_buckets(
            counts.get("level", {}),
            universe=tuple(item.value for item in JobLevel),
            labels=JOB_LEVEL_LABELS,
            selected=frozenset({level} if level else ()),
        )
    if "skill_category" in wanted:
        groups["skill_category"] = _facet_buckets(
            counts.get("skill_category", {}),
            universe=tuple(item.value for item in SkillCategory),
            label_of=get_skill_category_display_name,
            selected=frozenset({category} if category else ()),
        )
    if "confidence_bucket" in wanted:
        groups["confidence_bucket"] = _facet_buckets(
            counts.get("confidence_bucket", {}),
            universe=CONFIDENCE_BUCKET_NAMES,
            labels=_CONFIDENCE_BUCKET_LABELS,
            selected=_selected_confidence_buckets(min_confidence),
        )
    return groups


def _snapshot_facet_counts(
    payload: dict[str, Any],
    *,
    facets: Sequence[str],
    query: str | None,
    node_kinds: Sequence[str],
    rel_types: Sequence[str],
    field: str | None,
    level: str | None,
    category: str | None,
    min_weight: float | None,
    min_confidence: float | None,
    alias_ranks: dict[str, int],
) -> tuple[dict[str, dict[str, int]], int, int]:
    """在一份快照 payload 上重放分面计数，每个分面按 OLAP 口径排除自身的过滤条件。

    节点侧直接复用 ``_search_snapshot_nodes``，分面计数与 GET /graphs/nodes
    在快照内的实际结果因此是同一段代码算出来的，不会各写一遍导致口径漂移。
    """

    def scan(
        *,
        kinds: Sequence[str],
        field_filter: str | None,
        level_filter: str | None,
        category_filter: str | None,
    ) -> tuple[list[dict[str, Any]], dict[str, int]]:
        return _search_snapshot_nodes(
            payload,
            query=query,
            node_kinds=kinds,
            field=field_filter,
            level=level_filter,
            category=category_filter,
            alias_ranks=alias_ranks,
            offset=0,
            limit=FACET_SNAPSHOT_SCAN_LIMIT,
        )

    nodes = _snapshot_node_index(payload)
    edges, _ = _snapshot_edge_index(payload, nodes)

    def edge_scan(
        *,
        types: Sequence[str],
        confidence_filter: float | None,
    ) -> list[dict[str, Any]]:
        return [
            edge
            for edge in edges
            if _snapshot_edge_allowed(edge, types, min_weight, confidence_filter)
            and _snapshot_edge_endpoints_match(
                edge,
                nodes,
                field=field,
                level=level,
                category=category,
            )
        ]

    counts: dict[str, dict[str, int]] = {}
    _, totals_by_kind = scan(
        kinds=node_kinds,
        field_filter=field,
        level_filter=level,
        category_filter=category,
    )
    total_node_count = sum(totals_by_kind.values())
    total_edge_count = len(
        edge_scan(types=rel_types, confidence_filter=min_confidence)
    )

    if "node_kind" in facets:
        _, by_kind = scan(
            kinds=FACET_NODE_KINDS,
            field_filter=field,
            level_filter=level,
            category_filter=category,
        )
        counts["node_kind"] = dict(by_kind)
    if "field" in facets:
        hits, _ = scan(
            kinds=node_kinds,
            field_filter=None,
            level_filter=level,
            category_filter=category,
        )
        counts["field"] = _count_hit_dimension(hits, "field")
    if "level" in facets:
        hits, _ = scan(
            kinds=node_kinds,
            field_filter=field,
            level_filter=None,
            category_filter=category,
        )
        counts["level"] = _count_hit_dimension(hits, "level")
    if "skill_category" in facets:
        hits, _ = scan(
            kinds=node_kinds,
            field_filter=field,
            level_filter=level,
            category_filter=None,
        )
        counts["skill_category"] = _count_hit_dimension(hits, "category")
    if "rel_type" in facets:
        counts["rel_type"] = dict(
            Counter(
                str(edge["rel_type"])
                for edge in edge_scan(
                    types=GRAPH_REL_TYPES,
                    confidence_filter=min_confidence,
                )
            )
        )
    if "confidence_bucket" in facets:
        counts["confidence_bucket"] = dict(
            Counter(
                _confidence_bucket(edge["confidence"])
                for edge in edge_scan(types=rel_types, confidence_filter=None)
            )
        )
    return counts, total_node_count, total_edge_count


def _count_hit_dimension(
    hits: Sequence[dict[str, Any]],
    dimension: str,
) -> dict[str, int]:
    """按某个维度给命中节点分桶；不拥有该维度的节点类型（值为 None）不参与计数。"""
    return dict(
        Counter(
            str(hit[dimension]) for hit in hits if hit.get(dimension) is not None
        )
    )


def _snapshot_edge_endpoints_match(
    edge: dict[str, Any],
    nodes: dict[str, dict[str, Any]],
    *,
    field: str | None,
    level: str | None,
    category: str | None,
) -> bool:
    """端点过滤走 dashboard 图的口径：不拥有该维度的节点类型不受该维度约束。"""
    for key in (edge["source_element_id"], edge["target_element_id"]):
        node = nodes.get(key)
        if node is None:
            return False
        properties = node["raw_properties"]
        kind = node["kind"]
        if kind == "Job":
            if field is not None and properties.get("field") != field:
                return False
            if level is not None and properties.get("level") != level:
                return False
        elif kind == "Field":
            if field is not None and node["business_id"] != field:
                return False
        elif kind == "Skill":
            if category is not None and properties.get("category") != category:
                return False
    return True


def _skill_hub_payload(
    *,
    skill: dict[str, Any],
    aliases: Sequence[str],
    demand: dict[str, Any],
    total_job_count: int,
    by_field: Sequence[tuple[str, int]],
    by_level: Sequence[tuple[str, int]],
    jobs: Sequence[dict[str, Any]],
    co_rows: Sequence[dict[str, Any]],
    evidence: Sequence[dict[str, Any]],
    include_evidence: bool,
    field_names: dict[str, str],
) -> dict[str, Any]:
    """把仓储读到的原始行整形成技能中心视图；比率一律连着分子分母一起给。"""
    demand_job_count = int(demand["demand_job_count"])
    coverage_rate = (
        round(demand_job_count / total_job_count, 4) if total_job_count else 0.0
    )
    field_total = sum(count for _, count in by_field)
    level_total = sum(count for _, count in by_level)

    co_occurring: list[dict[str, Any]] = []
    for row in co_rows:
        co_occurrence_count = int(row["co_occurrence_count"])
        partner_job_count = int(row["skill_job_count"])
        union = demand_job_count + partner_job_count - co_occurrence_count
        expected = demand_job_count * partner_job_count
        co_occurring.append(
            {
                "skill_id": row["skill_id"],
                "name": row["name"],
                "category": row["category"],
                "co_occurrence_count": co_occurrence_count,
                "jaccard": round(co_occurrence_count / union, 4) if union > 0 else 0.0,
                # lift = P(A∩B) / (P(A)·P(B))，分母为 0 时退化成 0 而不是无穷大。
                "lift": (
                    round(co_occurrence_count * total_job_count / expected, 4)
                    if expected and total_job_count
                    else 0.0
                ),
            }
        )

    return {
        "skill": {
            "skill_id": skill["skill_id"],
            "name": skill["name"],
            "normalized_name": skill["normalized_name"],
            "category": skill["category"],
            "category_label": get_skill_category_display_name(skill["category"]),
            "description": skill["description"],
            "status": skill["status"],
            "aliases": list(aliases),
            "merged_into_skill_id": skill["merged_into_skill_id"],
        },
        "demand": {
            "demand_job_count": demand_job_count,
            "demand_field_count": int(demand["demand_field_count"]),
            "required_job_count": int(demand["required_job_count"]),
            "preferred_job_count": int(demand["preferred_job_count"]),
            "avg_weight": (
                None if demand["avg_weight"] is None
                else round(float(demand["avg_weight"]), 4)
            ),
            "avg_confidence": (
                None if demand["avg_confidence"] is None
                else round(float(demand["avg_confidence"]), 4)
            ),
            # coverage_rate 的分母显式给出：指标必须同时能看到分子与分母。
            "coverage_rate": coverage_rate,
            "total_job_count": total_job_count,
        },
        "by_field": [
            {
                "field": code,
                "field_name": field_names.get(code, code),
                "job_count": count,
                "share": round(count / field_total, 4) if field_total else 0.0,
            }
            for code, count in by_field
        ],
        "by_level": [
            {
                "level": value,
                "level_label": JOB_LEVEL_LABELS.get(value, value),
                "job_count": count,
                "share": round(count / level_total, 4) if level_total else 0.0,
            }
            for value, count in by_level
        ],
        "jobs": {
            "items": [
                {
                    "job_id": job["job_id"],
                    "job_name": job["job_name"],
                    "field": job["field"],
                    "field_name": (
                        field_names.get(job["field"], job["field"])
                        if job.get("field")
                        else None
                    ),
                    "level": job["level"],
                    "requirement": job["requirement"],
                    "weight": round(float(job["weight"]), 4),
                    "confidence": round(float(job["confidence"]), 4),
                    "evidence_count": int(job["evidence_count"]),
                }
                for job in jobs
            ],
            "returned": len(jobs),
            "total": demand_job_count,
            "truncated": demand_job_count > len(jobs),
        },
        "co_occurring_skills": co_occurring,
        "evidence_preview": (
            [
                {
                    "evidence_id": item["evidence_id"],
                    "job_id": item["job_id"],
                    "job_name": item["job_name"],
                    "text_span": item["text_span"],
                    "confidence": round(float(item["confidence"]), 4),
                }
                for item in evidence
            ]
            if include_evidence
            else None
        ),
    }


def encode_snapshot_cursor(node_offset: int, edge_offset: int) -> str:
    """快照导出游标同时承载节点与边两个偏移量，不签名。"""
    raw = f"snapshot:{node_offset}:{edge_offset}"
    return base64.urlsafe_b64encode(raw.encode()).decode().rstrip("=")


def decode_snapshot_cursor(cursor: str | None) -> tuple[int, int]:
    if cursor is None:
        return (0, 0)
    padded = cursor + "=" * (-len(cursor) % 4)
    try:
        raw = base64.urlsafe_b64decode(padded.encode()).decode("utf-8")
    except (binascii.Error, UnicodeDecodeError, ValueError) as error:
        raise GraphSnapshotCursorError(f"游标不可解析: {cursor}") from error
    parts = raw.split(":")
    if len(parts) != 3 or parts[0] != "snapshot":
        raise GraphSnapshotCursorError(f"游标不可解析: {cursor}")
    if not (parts[1].isdigit() and parts[2].isdigit()):
        raise GraphSnapshotCursorError(f"游标不可解析: {cursor}")
    return (int(parts[1]), int(parts[2]))


def _redact_properties(
    properties: Any,
    *,
    keys: Sequence[str],
) -> dict[str, Any]:
    redacted = dict(properties or {})
    for key in keys:
        if key in redacted:
            # 置 null 而不是删键：前端要能分辨「没有这个字段」和「有但看不到」。
            redacted[key] = None
    return redacted


def _redact_snapshot_node(
    node: dict[str, Any],
    granted: Sequence[str],
) -> dict[str, Any]:
    labels = set(node.get("labels") or ())
    withheld: list[str] = []
    if "Evidence" in labels and "evidence_text" not in granted:
        withheld.extend(SNAPSHOT_SENSITIVE_FIELDS["evidence_text"])
    if "Job" in labels and "job_definition" not in granted:
        withheld.extend(SNAPSHOT_SENSITIVE_FIELDS["job_definition"])
    if not withheld:
        return node
    return {
        **node,
        "properties": _redact_properties(node.get("properties"), keys=withheld),
    }


def _redact_snapshot_edge(
    edge: dict[str, Any],
    granted: Sequence[str],
) -> dict[str, Any]:
    if "source_url" in granted:
        return edge
    withheld = SNAPSHOT_SENSITIVE_FIELDS["source_url"]
    properties = edge.get("properties") or {}
    if not any(key in properties for key in withheld):
        return edge
    return {
        **edge,
        "properties": _redact_properties(properties, keys=withheld),
    }


def encode_graph_cursor(offset: int) -> str:
    """游标只承载偏移量，不签名：它不携带任何鉴权语义，越权仍由权限层拦截。"""
    return base64.urlsafe_b64encode(f"offset:{offset}".encode()).decode().rstrip("=")


def decode_graph_cursor(cursor: str | None) -> int:
    if cursor is None:
        return 0
    padded = cursor + "=" * (-len(cursor) % 4)
    try:
        raw = base64.urlsafe_b64decode(padded.encode()).decode("utf-8")
    except (binascii.Error, UnicodeDecodeError, ValueError) as error:
        raise GraphNodeCursorError(f"游标不可解析: {cursor}") from error
    prefix, separator, value = raw.partition(":")
    if prefix != "offset" or not separator or not value.isdigit():
        raise GraphNodeCursorError(f"游标不可解析: {cursor}")
    return int(value)


def _normalize_query(query: str | None) -> str | None:
    if query is None:
        return None
    text = " ".join(query.split()).lower()
    return text or None


def _match_rank(text: str, query: str | None) -> int | None:
    """与 Cypher 内的排名口径保持一致：精确 0 > 前缀 1 > 包含 2 > 无查询 4。"""
    if query is None:
        return 4
    if not text:
        return None
    if text == query:
        return 0
    if text.startswith(query):
        return 1
    if query in text:
        return 2
    return None


def _drilldown_href(node_type: str, business_id: str, node_id: str) -> str:
    if node_type == "job":
        return f"/api/v1/graphs/jobs/{business_id}"
    if node_type == "field":
        return f"/api/v1/graphs/fields/{business_id}"
    return f"/api/v1/graphs/nodes/{node_id}/neighbors"


def _neighborhood_payload(
    *,
    center: dict[str, Any],
    neighbors: Sequence[dict[str, Any]],
    edges: Sequence[dict[str, Any]],
    node_kinds: Sequence[str],
    rel_types: Sequence[str],
    by_kind: dict[str, int],
    by_rel_type: dict[str, int],
    offset: int,
    limit: int,
) -> dict[str, Any]:
    # 一个节点的度数大于本次返回的、与它相连的边数，就说明外面还有没展开的邻居。
    incident: Counter[str] = Counter()
    for edge in edges:
        incident[edge["source_node_id"]] += 1
        incident[edge["target_node_id"]] += 1

    nodes: list[dict[str, Any]] = []
    returned_by_kind: Counter[str] = Counter()
    returned_by_rel_type: Counter[str] = Counter()
    for neighbor in neighbors:
        degree = int(neighbor.get("degree") or 0)
        nodes.append(
            {
                "node_id": neighbor["node_id"],
                "node_type": neighbor["node_type"],
                "label": neighbor["label"],
                "sublabel": neighbor.get("sublabel"),
                "field": neighbor.get("field"),
                "level": neighbor.get("level"),
                "category": neighbor.get("category"),
                "degree": degree,
                "has_more_neighbors": degree > incident.get(neighbor["node_id"], 0),
                "business_id": neighbor["business_id"],
                "properties": dict(neighbor.get("properties") or {}),
            }
        )
        returned_by_kind[node_label_from_type(neighbor["node_type"])] += 1
        for rel_type in neighbor.get("anchor_rel_types") or ():
            returned_by_rel_type[str(rel_type)] += 1

    total_neighbor_count = sum(by_kind.values())
    returned_node_count = len(nodes)
    # 没取满一页就说明候选集已经走完；总量里还含 exclude_node_ids 命中的节点，
    # 只用总量判断会在“剩下的全被前端加载过”时误报还有下一页。
    truncated = (
        returned_node_count == limit
        and offset + returned_node_count < total_neighbor_count
    )
    return {
        "center": {
            "node_id": center["node_id"],
            "node_type": center["node_type"],
            "label": center["label"],
            "degree": int(center.get("degree") or 0),
        },
        "nodes": nodes,
        "edges": [dict(edge) for edge in edges],
        "truncation": {
            "returned_node_count": returned_node_count,
            "total_neighbor_count": total_neighbor_count,
            "truncated": truncated,
            "next_cursor": (
                encode_graph_cursor(offset + returned_node_count)
                if truncated
                else None
            ),
            "by_kind": [
                {
                    "kind": kind,
                    "returned": int(returned_by_kind.get(kind, 0)),
                    "total": int(by_kind.get(kind, 0)),
                }
                for kind in sorted(node_kinds)
            ],
            "by_rel_type": [
                {
                    "rel_type": rel_type,
                    "returned": int(returned_by_rel_type.get(rel_type, 0)),
                    "total": int(by_rel_type.get(rel_type, 0)),
                }
                for rel_type in sorted(rel_types)
            ],
        },
    }


def _snapshot_node_index(payload: dict[str, Any]) -> dict[str, dict[str, Any]]:
    """把快照 payload 里的节点整形成与实时投影同构的视图，按 element_id 建索引。"""
    nodes: dict[str, dict[str, Any]] = {}
    for raw in payload.get("nodes") or ():
        labels = list(raw.get("labels") or ())
        kind = node_kind_from_labels(labels)
        if kind is None:
            continue
        properties = dict(raw.get("properties") or {})
        try:
            view = build_graph_node_view(labels, properties)
        except GraphJobSearchIntegrityError:
            # 旧快照里可能存在缺业务主键的脏节点，直接跳过而不是整份快照失败。
            continue
        key = str(raw.get("element_id") or view["node_id"])
        nodes[key] = {
            **view,
            "element_id": key,
            "kind": kind,
            "raw_properties": properties,
        }
    return nodes


def _snapshot_edge_index(
    payload: dict[str, Any],
    nodes: dict[str, dict[str, Any]],
) -> tuple[list[dict[str, Any]], dict[str, list[dict[str, Any]]]]:
    edges: list[dict[str, Any]] = []
    adjacency: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for raw in payload.get("edges") or ():
        source = str(raw.get("source_element_id") or "")
        target = str(raw.get("target_element_id") or "")
        if source not in nodes or target not in nodes:
            continue
        properties = dict(raw.get("properties") or {})
        rel_type = str(raw.get("rel_type") or properties.get("type") or "")
        edge = {
            "edge_id": str(
                properties.get("edge_id")
                or raw.get("relationship_id")
                or f"{rel_type.lower()}:{source}:{target}"
            ),
            "rel_type": rel_type,
            "source_element_id": source,
            "target_element_id": target,
            "weight": properties.get("weight"),
            "confidence": properties.get("confidence"),
            "evidence_count": len(properties.get("evidence_ids") or ()),
        }
        edges.append(edge)
        adjacency[source].append(edge)
        adjacency[target].append(edge)
    return edges, adjacency


def _snapshot_edge_allowed(
    edge: dict[str, Any],
    rel_types: Sequence[str],
    min_weight: float | None,
    min_confidence: float | None,
) -> bool:
    if edge["rel_type"] not in rel_types:
        return False
    # 与 Cypher 一致：属性缺失按 1.0 处理，不会被阈值误杀。
    weight = 1.0 if edge["weight"] is None else float(edge["weight"])
    if min_weight is not None and weight < min_weight:
        return False
    confidence = 1.0 if edge["confidence"] is None else float(edge["confidence"])
    if min_confidence is not None and confidence < min_confidence:
        return False
    return True


def _snapshot_neighborhood(
    payload: dict[str, Any],
    *,
    label: str,
    business_id: str,
    hops: int,
    node_kinds: Sequence[str],
    rel_types: Sequence[str],
    min_weight: float | None,
    min_confidence: float | None,
    exclude_node_ids: Sequence[str],
    order_by: str,
    offset: int,
    limit: int,
) -> tuple[
    dict[str, Any],
    list[dict[str, Any]],
    list[dict[str, Any]],
    dict[str, int],
    dict[str, int],
]:
    """在一份快照 payload 上重放与实时投影同口径的邻居展开。"""
    nodes = _snapshot_node_index(payload)
    _, adjacency = _snapshot_edge_index(payload, nodes)
    center_node_id = compose_node_id(label, business_id)
    center_key = next(
        (key for key, node in nodes.items() if node["node_id"] == center_node_id),
        None,
    )
    if center_key is None:
        raise GraphNodeNotFoundError(f"图节点不存在: {center_node_id}")

    reached: dict[str, dict[str, Any]] = {}
    frontier: deque[tuple[str, int]] = deque([(center_key, 0)])
    best_distance: dict[str, int] = {center_key: 0}
    while frontier:
        key, distance = frontier.popleft()
        if distance >= hops:
            continue
        for edge in adjacency.get(key, ()):
            if not _snapshot_edge_allowed(
                edge, rel_types, min_weight, min_confidence
            ):
                continue
            other = (
                edge["target_element_id"]
                if edge["source_element_id"] == key
                else edge["source_element_id"]
            )
            if other == key or other == center_key:
                continue
            next_distance = distance + 1
            entry = reached.get(other)
            if entry is None:
                entry = {
                    "hop_distance": next_distance,
                    "best_weight": 0.0,
                    "best_confidence": 0.0,
                    "anchor_rel_types": set(),
                }
                reached[other] = entry
            else:
                entry["hop_distance"] = min(entry["hop_distance"], next_distance)
            entry["best_weight"] = max(
                entry["best_weight"], float(edge["weight"] or 0.0)
            )
            entry["best_confidence"] = max(
                entry["best_confidence"], float(edge["confidence"] or 0.0)
            )
            entry["anchor_rel_types"].add(edge["rel_type"])
            if best_distance.get(other, hops + 1) > next_distance:
                best_distance[other] = next_distance
                frontier.append((other, next_distance))

    reached = {
        key: entry
        for key, entry in reached.items()
        if nodes[key]["kind"] in node_kinds
    }
    by_kind = Counter(nodes[key]["kind"] for key in reached)
    by_rel_type: Counter[str] = Counter()
    for entry in reached.values():
        for rel_type in entry["anchor_rel_types"]:
            by_rel_type[rel_type] += 1

    excluded = set(exclude_node_ids)
    candidates = [
        key for key in reached if nodes[key]["node_id"] not in excluded
    ]

    def sort_key(key: str) -> tuple[float, int, str]:
        entry = reached[key]
        degree = len(adjacency.get(key, ()))
        if order_by == "confidence":
            primary = -float(entry["best_confidence"])
        elif order_by == "degree":
            primary = -float(degree)
        else:
            primary = -float(entry["best_weight"])
        return (primary, int(entry["hop_distance"]), nodes[key]["node_id"])

    candidates.sort(key=sort_key)
    selected = candidates[offset : offset + limit]

    neighbors = [
        {
            **{
                name: value
                for name, value in nodes[key].items()
                if name not in {"kind", "raw_properties"}
            },
            "hop_distance": int(reached[key]["hop_distance"]),
            "anchor_rel_types": tuple(sorted(reached[key]["anchor_rel_types"])),
            "degree": len(adjacency.get(key, ())),
        }
        for key in selected
    ]

    scope = {center_key, *selected}
    page_edges: list[dict[str, Any]] = []
    seen_edges: set[str] = set()
    for key in scope:
        for edge in adjacency.get(key, ()):
            if edge["edge_id"] in seen_edges:
                continue
            if not _snapshot_edge_allowed(
                edge, rel_types, min_weight, min_confidence
            ):
                continue
            source = edge["source_element_id"]
            target = edge["target_element_id"]
            source_node_id = nodes[source]["node_id"]
            target_node_id = nodes[target]["node_id"]
            source_visible = source in scope or source_node_id in excluded
            target_visible = target in scope or target_node_id in excluded
            if not (source_visible and target_visible):
                continue
            seen_edges.add(edge["edge_id"])
            page_edges.append(
                {
                    "edge_id": edge["edge_id"],
                    "source_node_id": source_node_id,
                    "target_node_id": target_node_id,
                    "edge_type": edge["rel_type"].lower(),
                    "weight": (
                        float(edge["weight"]) if edge["weight"] is not None else None
                    ),
                    "confidence": (
                        float(edge["confidence"])
                        if edge["confidence"] is not None
                        else None
                    ),
                    "evidence_count": int(edge["evidence_count"]),
                }
            )
    page_edges.sort(
        key=lambda edge: (
            edge["edge_type"],
            edge["source_node_id"],
            edge["target_node_id"],
            edge["edge_id"],
        )
    )
    page_edges = page_edges[:NEIGHBOR_EDGE_LIMIT]

    center = {
        **{
            name: value
            for name, value in nodes[center_key].items()
            if name not in {"kind", "raw_properties"}
        },
        "degree": len(adjacency.get(center_key, ())),
    }
    return center, neighbors, page_edges, dict(by_kind), dict(by_rel_type)


def _search_snapshot_nodes(
    payload: dict[str, Any],
    *,
    query: str | None,
    node_kinds: Sequence[str],
    field: str | None,
    level: str | None,
    category: str | None,
    alias_ranks: dict[str, int],
    offset: int,
    limit: int,
) -> tuple[list[dict[str, Any]], dict[str, int]]:
    """在一份快照 payload 上重放与实时投影同口径的跨类型搜索。"""
    nodes = _snapshot_node_index(payload)
    _, adjacency = _snapshot_edge_index(payload, nodes)
    scored: list[tuple[int, str, str, str, str]] = []
    for key, node in nodes.items():
        kind = node["kind"]
        if kind not in node_kinds:
            continue
        properties = node["raw_properties"]
        if kind == "Job":
            if category is not None:
                continue
            if field is not None and properties.get("field") != field:
                continue
            if level is not None and properties.get("level") != level:
                continue
            rank, matched_on, sort_key = _rank_snapshot_job(properties, query)
        elif kind == "Field":
            if category is not None or level is not None:
                continue
            if field is not None and node["business_id"] != field:
                continue
            code = node["business_id"].lower()
            rank, matched_on, sort_key = _match_rank(code, query), "code", code
        elif kind == "Skill":
            if field is not None or level is not None:
                continue
            if category is not None and properties.get("category") != category:
                continue
            rank, matched_on, sort_key = _rank_snapshot_skill(
                node["business_id"], properties, query, alias_ranks
            )
        else:
            continue
        if rank is None:
            continue
        scored.append((rank, sort_key, kind, key, matched_on))

    scored.sort(key=lambda item: (item[0], item[1], item[2], item[3]))
    by_kind = Counter(item[2] for item in scored)
    hits = [
        {
            **{
                name: value
                for name, value in nodes[key].items()
                if name not in {"kind", "raw_properties"}
            },
            "degree": len(adjacency.get(key, ())),
            "matched_on": matched_on,
        }
        for _, _, _, key, matched_on in scored[offset : offset + limit]
    ]
    return hits, dict(by_kind)


def _rank_snapshot_job(
    properties: dict[str, Any],
    query: str | None,
) -> tuple[int | None, str, str]:
    normalized = str(properties.get("normalized_name") or "").lower()
    name = str(properties.get("name") or "").lower()
    sort_key = normalized or name
    if query is None:
        return 4, "name", sort_key
    rank = _match_rank(sort_key, query)
    if rank is not None and rank <= 1:
        return rank, "name", sort_key
    if query in f"{normalized} {name}":
        return 2, "name", sort_key
    if query in str(properties.get("definition") or "").lower():
        return 3, "text", sort_key
    return None, "name", sort_key


def _rank_snapshot_skill(
    skill_id: str,
    properties: dict[str, Any],
    query: str | None,
    alias_ranks: dict[str, int],
) -> tuple[int | None, str, str]:
    normalized = str(properties.get("normalized_name") or "").lower()
    name = str(properties.get("name") or "").lower()
    sort_key = normalized or name
    if query is None:
        return 4, "name", sort_key
    alias_rank = alias_ranks.get(skill_id, 9)
    if sort_key == query:
        name_rank = 0
    elif sort_key.startswith(query):
        name_rank = 1
    elif query in f"{normalized} {name}":
        name_rank = 2
    elif query in str(properties.get("description") or "").lower():
        name_rank = 3
    else:
        name_rank = 9
    if alias_rank < name_rank:
        return alias_rank, "alias", sort_key
    if name_rank == 9:
        return None, "name", sort_key
    return name_rank, ("text" if name_rank == 3 else "name"), sort_key


def _as_utc(value: datetime | None) -> datetime | None:
    if value is not None and value.tzinfo is None:
        return value.replace(tzinfo=UTC)
    return value


def _snapshot_stats(snapshot: GraphSnapshot) -> dict[str, int]:
    return {
        "job_count": int(snapshot.job_count or 0),
        "skill_count": int(snapshot.skill_count or 0),
        "field_count": int(snapshot.field_count or 0),
        "evidence_count": int(snapshot.evidence_count or 0),
        "source_count": int(snapshot.source_count or 0),
        "edge_count": int(snapshot.edge_count or 0),
    }


def _snapshot_summary(snapshot: GraphSnapshot) -> SnapshotSummary:
    started_at = _as_utc(snapshot.rebuild_started_at)
    completed_at = _as_utc(snapshot.rebuild_completed_at)
    duration_ms: int | None = None
    if started_at is not None and completed_at is not None:
        duration_ms = max(
            int((completed_at - started_at).total_seconds() * 1000),
            0,
        )
    return SnapshotSummary(
        snapshot_id=snapshot.snapshot_id,
        label=snapshot.label,
        status=snapshot.status,
        created_at=_as_utc(snapshot.created_at),
        rebuild_started_at=started_at,
        rebuild_completed_at=completed_at,
        rebuild_duration_ms=duration_ms,
        rebuild_performed=started_at is not None,
        stats=_snapshot_stats(snapshot),
        # created_by 目前没有落库列，保留字段形状等待快照表补列。
        created_by=getattr(snapshot, "created_by", None),
    )


def _composition_entries(
    values: tuple[str, ...],
) -> tuple[SnapshotCompositionEntry, ...]:
    total = len(values)
    if total == 0:
        return ()
    counts = Counter(values)
    return tuple(
        SnapshotCompositionEntry(
            key=key,
            count=count,
            share=round(count / total, 4),
        )
        # 计数降序、键升序，保证同一份快照的构成输出稳定可比。
        for key, count in sorted(counts.items(), key=lambda item: (-item[1], item[0]))
    )


def sanitize_error_text(
    value: str | None,
    *,
    limit: int = MAX_ERROR_TEXT_CHARS,
) -> str | None:
    """把内部错误文本裁剪成可外发的一行摘要，剥掉堆栈、SQL 与文件路径。"""
    if value is None:
        return None
    text = value.split(_TRACEBACK_MARKER, maxsplit=1)[0]
    text = _SQL_TAIL.sub("", text)
    for line in text.splitlines():
        if line.strip():
            text = line
            break
    else:
        return None
    text = _SOURCE_LOCATION.sub("<redacted>", text)
    text = _PATH_LIKE.sub("<redacted-path>", text)
    text = " ".join(text.split())
    if not text:
        return None
    if len(text) > limit:
        return text[: limit - 1] + "…"
    return text


__all__ = [
    "DEFAULT_SEARCH_NODE_KINDS",
    "FieldGraphNotFoundError",
    "GraphNodeCursorError",
    "GraphNodeNotFoundError",
    "GraphService",
    "GraphSnapshotBuildingError",
    "GraphSnapshotNotFoundError",
    "JobGraphNotFoundError",
    "MAX_ERROR_TEXT_CHARS",
    "ProjectionFailure",
    "ProjectionFreshness",
    "SnapshotBuildResult",
    "SnapshotCompositionEntry",
    "SNAPSHOT_SENSITIVE_FIELDS",
    "GraphSnapshotCursorError",
    "SnapshotDetail",
    "SnapshotExport",
    "SnapshotExportPage",
    "decode_snapshot_cursor",
    "encode_snapshot_cursor",
    "SnapshotPage",
    "SnapshotRef",
    "SnapshotSummary",
    "decode_graph_cursor",
    "encode_graph_cursor",
    "sanitize_error_text",
]
