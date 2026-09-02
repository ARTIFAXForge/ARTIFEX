"""分面计数与技能中心视图（GET /graphs/facets、GET /graphs/skills/{skill_id}）。"""

from __future__ import annotations

import asyncio
from collections import deque
from contextlib import asynccontextmanager
from typing import Any
from unittest.mock import AsyncMock, MagicMock

import pytest

from artifex.api.routers.graphs import get_graph_facets, get_graph_skill_hub
from artifex.api.schemas.graph import GraphFacetsData, SkillHubData
from artifex.ontology.graph_service import (
    GraphService,
    GraphSnapshotNotFoundError,
    SkillHubNotFoundError,
    _confidence_bucket,
    _facet_groups,
    _selected_confidence_buckets,
    _skill_hub_payload,
    _snapshot_facet_counts,
)
from artifex.storage.neo4j.graph import GRAPH_REL_TYPES, Neo4jGraphRepository
from artifex.storage.neo4j.queries import load_cypher_query
from artifex.storage.postgres.graph_skill_hub import (
    MIN_CO_OCCURRENCE,
    GraphSkillHubRepository,
)


class _Result:
    def __init__(self, records: tuple[dict[str, Any], ...]) -> None:
        self._records = records

    def __aiter__(self):
        async def iterate():
            for record in self._records:
                yield record

        return iterate()

    async def single(self) -> dict[str, Any] | None:
        return self._records[0] if self._records else None


class _Transaction:
    def __init__(self, results: list[tuple[dict[str, Any], ...]]) -> None:
        self.results = deque(results)
        self.calls: list[tuple[str, dict[str, Any]]] = []

    async def run(
        self,
        query: str,
        parameters: dict[str, Any],
    ) -> _Result:
        self.calls.append((query, parameters))
        return _Result(self.results.popleft() if self.results else ())


class _Session:
    def __init__(self, transaction: _Transaction) -> None:
        self._transaction = transaction

    async def begin_transaction(self) -> _Transaction:
        return self._transaction


def _neo4j_factory(transaction: _Transaction):
    @asynccontextmanager
    async def factory():
        yield _Session(transaction)

    return factory


def _facet_payload() -> dict[str, Any]:
    """三个岗位横跨两个领域两个级别，两个技能各挂一条边。"""
    return {
        "nodes": [
            {
                "element_id": "n_job_senior_ai",
                "labels": ["Job"],
                "properties": {
                    "job_id": "job_senior_ai",
                    "name": "资深 AI 工程师",
                    "normalized_name": "资深 ai 工程师",
                    "field": "artificial_intelligence",
                    "level": "senior",
                },
            },
            {
                "element_id": "n_job_junior_ai",
                "labels": ["Job"],
                "properties": {
                    "job_id": "job_junior_ai",
                    "name": "初级 AI 工程师",
                    "normalized_name": "初级 ai 工程师",
                    "field": "artificial_intelligence",
                    "level": "junior",
                },
            },
            {
                "element_id": "n_job_senior_data",
                "labels": ["Job"],
                "properties": {
                    "job_id": "job_senior_data",
                    "name": "资深数据工程师",
                    "normalized_name": "资深数据工程师",
                    "field": "data_engineering",
                    "level": "senior",
                },
            },
            {
                "element_id": "n_field_ai",
                "labels": ["Field"],
                "properties": {"code": "artificial_intelligence"},
            },
            {
                "element_id": "n_field_data",
                "labels": ["Field"],
                "properties": {"code": "data_engineering"},
            },
            {
                "element_id": "n_python",
                "labels": ["Skill"],
                "properties": {
                    "skill_id": "skill_python",
                    "name": "Python",
                    "normalized_name": "python",
                    "category": "software_development",
                },
            },
            {
                "element_id": "n_k8s",
                "labels": ["Skill"],
                "properties": {
                    "skill_id": "skill_k8s",
                    "name": "Kubernetes",
                    "normalized_name": "kubernetes",
                    "category": "infrastructure_network",
                },
            },
        ],
        "edges": [
            {
                "source_element_id": "n_job_senior_ai",
                "target_element_id": "n_field_ai",
                "relationship_id": "r_1",
                "rel_type": "BELONGS_TO_FIELD",
                "properties": {},
            },
            {
                "source_element_id": "n_job_junior_ai",
                "target_element_id": "n_field_ai",
                "relationship_id": "r_2",
                "rel_type": "BELONGS_TO_FIELD",
                "properties": {},
            },
            {
                "source_element_id": "n_job_senior_data",
                "target_element_id": "n_field_data",
                "relationship_id": "r_3",
                "rel_type": "BELONGS_TO_FIELD",
                "properties": {},
            },
            {
                "source_element_id": "n_job_senior_ai",
                "target_element_id": "n_python",
                "relationship_id": "r_4",
                "rel_type": "REQUIRES",
                "properties": {"edge_id": "e_4", "weight": 0.9, "confidence": 0.85},
            },
            {
                "source_element_id": "n_job_junior_ai",
                "target_element_id": "n_python",
                "relationship_id": "r_5",
                "rel_type": "REQUIRES",
                "properties": {"edge_id": "e_5", "weight": 0.5, "confidence": 0.6},
            },
            {
                "source_element_id": "n_job_senior_data",
                "target_element_id": "n_k8s",
                "relationship_id": "r_6",
                "rel_type": "PREFERS",
                "properties": {"edge_id": "e_6", "weight": 0.3, "confidence": 0.4},
            },
        ],
    }


def _snapshot_counts(**overrides: Any):
    arguments: dict[str, Any] = {
        "facets": (
            "node_kind",
            "rel_type",
            "field",
            "level",
            "skill_category",
            "confidence_bucket",
        ),
        "query": None,
        "node_kinds": ("Job", "Field", "Skill"),
        "rel_types": (
            "REQUIRES",
            "PREFERS",
            "BELONGS_TO_FIELD",
            "SUPPORTED_BY",
            "FROM_SOURCE",
        ),
        "field": None,
        "level": None,
        "category": None,
        "min_weight": None,
        "min_confidence": None,
        "alias_ranks": {},
    }
    arguments.update(overrides)
    return _snapshot_facet_counts(_facet_payload(), **arguments)


def test_level_facet_keeps_unselected_levels_visible_after_filtering() -> None:
    """OLAP facet 口径：算 level 分面时排除 level 自身，其余条件照常生效。"""
    counts, total_node_count, _ = _snapshot_counts(level="senior")

    # 勾了「高级」之后节点总量只剩两个高级岗位……
    assert total_node_count == 2
    assert counts["node_kind"] == {"Job": 2}
    # ……但 level 分面里「初级」仍然显示真实可选数量，而不是被自己的条件压成 0。
    assert counts["level"] == {"senior": 2, "junior": 1}
    # 其余分面仍然受 level 约束：只有两个高级岗位所在的领域。
    assert counts["field"] == {"artificial_intelligence": 1, "data_engineering": 1}


def test_field_facet_keeps_other_fields_but_respects_level() -> None:
    counts, total_node_count, _ = _snapshot_counts(
        field="artificial_intelligence",
        level="senior",
    )

    assert total_node_count == 1
    assert counts["field"] == {"artificial_intelligence": 1, "data_engineering": 1}
    assert counts["level"] == {"senior": 1, "junior": 1}


def test_skill_category_facet_is_empty_once_a_job_only_dimension_is_set() -> None:
    """level 只作用于 Job，给了它就把节点搜索收敛到岗位——技能分面因此确实为空。"""
    counts, _, _ = _snapshot_counts(level="senior")

    assert counts["skill_category"] == {}

    # 不带 level 时技能重新进入统计范围。
    unfiltered, _, _ = _snapshot_counts()
    assert unfiltered["skill_category"] == {
        "software_development": 1,
        "infrastructure_network": 1,
    }


def test_edge_facets_scope_endpoints_like_the_dashboard_graph() -> None:
    counts, _, total_edge_count = _snapshot_counts(level="senior")

    # 初级岗位那两条边被端点过滤掉。
    assert total_edge_count == 4
    assert counts["rel_type"] == {
        "BELONGS_TO_FIELD": 2,
        "REQUIRES": 1,
        "PREFERS": 1,
    }
    # 没写 confidence 的边落 unknown，不假装成高置信。
    assert counts["confidence_bucket"] == {"unknown": 2, "high": 1, "low": 1}


def test_confidence_bucket_facet_drops_its_own_threshold() -> None:
    counts, _, total_edge_count = _snapshot_counts(min_confidence=0.5)

    # 总量受阈值约束：confidence=0.4 的 PREFERS 被挡掉。
    assert total_edge_count == 5
    # 分面自身排除阈值，低置信桶仍然显示真实数量。
    assert counts["confidence_bucket"] == {"unknown": 3, "high": 1, "medium": 1, "low": 1}
    # rel_type 分面仍然受阈值约束。
    assert counts["rel_type"] == {
        "BELONGS_TO_FIELD": 3,
        "REQUIRES": 2,
    }


def test_rel_type_facet_drops_its_own_selection() -> None:
    counts, _, total_edge_count = _snapshot_counts(rel_types=("REQUIRES",))

    assert total_edge_count == 2
    assert counts["rel_type"] == {
        "BELONGS_TO_FIELD": 3,
        "REQUIRES": 2,
        "PREFERS": 1,
    }
    # confidence_bucket 分面仍然只看被选中的关系类型。
    assert counts["confidence_bucket"] == {"high": 1, "medium": 1}


def test_confidence_buckets_and_threshold_selection() -> None:
    assert _confidence_bucket(None) == "unknown"
    assert _confidence_bucket(0.8) == "high"
    assert _confidence_bucket(0.5) == "medium"
    assert _confidence_bucket(0.49) == "low"

    assert _selected_confidence_buckets(None) == frozenset()
    # 阈值 0.8 时只有整桶都在阈值之上的 high 与按 1.0 处理的 unknown 算被选中。
    assert _selected_confidence_buckets(0.8) == frozenset({"high", "unknown"})


def test_facet_groups_zero_fill_enums_and_label_fields_from_postgres() -> None:
    groups = _facet_groups(
        {
            "node_kind": {"Job": 2},
            "field": {"artificial_intelligence": 1, "data_engineering": 1},
            "level": {"senior": 2, "junior": 1},
        },
        wanted=("node_kind", "field", "level", "skill_category"),
        field=None,
        level="senior",
        category=None,
        selected_node_kinds=(),
        selected_rel_types=(),
        min_confidence=None,
        field_names={"artificial_intelligence": "人工智能"},
    )

    # 未被请求的分面留空数组，键位仍然齐全。
    assert groups["rel_type"] == []
    assert groups["confidence_bucket"] == []
    # 可搜索的三种节点类型零填充，Evidence / Source 不出现在节点分面里。
    assert [bucket["value"] for bucket in groups["node_kind"]] == [
        "Job",
        "Field",
        "Skill",
    ]
    assert groups["node_kind"][1]["count"] == 0
    # 领域 label 来自 PostgreSQL 的 display_name，查不到才退回机器码。
    labels = {bucket["value"]: bucket["label"] for bucket in groups["field"]}
    assert labels == {
        "artificial_intelligence": "人工智能",
        "data_engineering": "data_engineering",
    }
    level_buckets = {bucket["value"]: bucket for bucket in groups["level"]}
    assert level_buckets["senior"]["label"] == "高级"
    assert level_buckets["senior"]["selected"] is True
    assert level_buckets["junior"]["selected"] is False
    assert level_buckets["senior"]["share"] == pytest.approx(2 / 3, abs=1e-4)
    # 未出现在计数里的级别零填充，前端才知道「还能选什么」。
    assert level_buckets["expert"]["count"] == 0
    # 技能分类分面被请求但没有计数：21 个分类全部零填充。
    assert len(groups["skill_category"]) == 21
    assert {bucket["count"] for bucket in groups["skill_category"]} == {0}


def test_node_facet_query_reuses_the_search_predicates() -> None:
    query = load_cypher_query("count_graph_node_facet")
    search = load_cypher_query("search_graph_nodes")

    for predicate in (
        "MATCH (job:Job {workspace_id: $workspace_id})",
        "AND ($field IS NULL OR job.field = $field)",
        "AND ($level IS NULL OR job.level = $level)",
        "AND ($category IS NULL OR skill.category = $category)",
        "OR skill.skill_id IN $alias_skill_ids",
    ):
        assert predicate in query
        assert predicate in search
    # 分组键由 $facet 挑，不给分面就不产出行。
    assert "WHEN 'skill_category' THEN skill.category" in query
    assert "WHERE facet_value IS NOT NULL" in query


def test_edge_facet_query_buckets_confidence_and_scopes_endpoints() -> None:
    query = load_cypher_query("count_graph_edge_facet")

    assert "source.workspace_id = $workspace_id" in query
    assert "target.workspace_id = $workspace_id" in query
    assert "type(edge) IN $rel_types" in query
    # 属性缺失按 1.0 处理，与邻域展开的口径一致。
    assert "coalesce(edge.confidence, 1.0) >= $min_confidence" in query
    # 端点按 dashboard 口径收敛：不拥有该维度的节点类型不参与过滤。
    assert "NOT 'Job' IN labels(endpoint)" in query
    assert "NOT 'Skill' IN labels(endpoint)" in query
    assert "WHEN edge.confidence IS NULL THEN 'unknown'" in query


def test_repository_facet_counts_drop_null_groups_and_bind_workspace() -> None:
    transaction = _Transaction(
        [
            (
                {"facet_value": "artificial_intelligence", "facet_count": 3},
                {"facet_value": None, "facet_count": 9},
            ),
        ]
    )

    counts = asyncio.run(
        Neo4jGraphRepository(transaction).count_node_facet(  # type: ignore[arg-type]
            workspace_id="ws_graph",
            facet="field",
            query="ai",
            node_kinds=("Job", "Field", "Skill"),
            field=None,
            level="senior",
            category=None,
            alias_skill_ids=("skill_python",),
        )
    )

    assert counts == {"artificial_intelligence": 3}
    parameters = transaction.calls[0][1]
    assert parameters["workspace_id"] == "ws_graph"
    assert parameters["facet"] == "field"
    assert parameters["field"] is None
    assert parameters["level"] == "senior"
    assert parameters["alias_skill_ids"] == ["skill_python"]


def test_live_facets_exclude_each_facets_own_filter_and_reuse_the_totals_query() -> None:
    """实时投影上每个分面各发一条查询，且只把自己的过滤条件放开。

    六个分面 + 两条总量查询本该是八次往返，实际只发七条，逐条对应：

    1. 节点总量：facet=node_kind，带调用方选中的 node_kinds/field/level/category
    2. 边总量：facet=rel_type，带调用方选中的 rel_types 与 min_confidence
    3. field 分面：放开 field
    4. level 分面：放开 level
    5. skill_category 分面：放开 category
    6. rel_type 分面：放开 rel_types，改扫 GRAPH_REL_TYPES 全量关系类型
    7. confidence_bucket 分面：放开 min_confidence

    node_kind 分面没有单独的第 8 条：它「放开自身过滤」之后要扫的
    FACET_NODE_KINDS 恰好等于本用例选中的 node_kinds，参数与第 1 条完全一致，
    被服务内的缓存命中省掉一次往返。rel_type 分面则不能这样复用第 2 条——
    它必须扫全量关系类型，否则未被选中的关系类型永远显示 0，用户点不回来。
    """
    transaction = _Transaction(
        [
            ({"facet_value": "Job", "facet_count": 2},),  # 1 节点总量
            ({"facet_value": "REQUIRES", "facet_count": 4},),  # 2 边总量
            (
                {"facet_value": "artificial_intelligence", "facet_count": 1},
            ),  # 3 field
            ({"facet_value": "junior", "facet_count": 1},),  # 4 level
            (
                {"facet_value": "software_development", "facet_count": 2},
            ),  # 5 skill_category
            (
                {"facet_value": "REQUIRES", "facet_count": 4},
                {"facet_value": "BELONGS_TO_FIELD", "facet_count": 3},
            ),  # 6 rel_type 分面：能看见未被选中的关系类型
            ({"facet_value": "high", "facet_count": 4},),  # 7 confidence_bucket
        ]
    )
    service = GraphService(
        postgres_session_factory=MagicMock(),
        neo4j_session_factory=_neo4j_factory(transaction),
        workspace_id="ws_graph",
    )

    counts, total_node_count, total_edge_count = asyncio.run(
        service._live_facet_counts(
            facets=(
                "node_kind",
                "rel_type",
                "field",
                "level",
                "skill_category",
                "confidence_bucket",
            ),
            query=None,
            node_kinds=("Job", "Field", "Skill"),
            rel_types=("REQUIRES", "PREFERS"),
            field="artificial_intelligence",
            level="senior",
            category="software_development",
            min_weight=None,
            min_confidence=0.5,
            alias_skill_ids=(),
        )
    )

    assert total_node_count == 2
    assert total_edge_count == 4
    # 七条查询，顺序即上面 docstring 的 1..7；node_kind 分面被缓存吃掉。
    assert [parameters["facet"] for _, parameters in transaction.calls] == [
        "node_kind",
        "rel_type",
        "field",
        "level",
        "skill_category",
        "rel_type",
        "confidence_bucket",
    ]
    # node_kind 分面直接复用节点总量那一条的结果。
    assert counts["node_kind"] == {"Job": 2}
    assert counts["rel_type"] == {"REQUIRES": 4, "BELONGS_TO_FIELD": 3}

    # facet 名唯一的四条按名字取；rel_type 有两条，按位置取。
    by_facet = {
        parameters["facet"]: parameters
        for _, parameters in transaction.calls
        if parameters["facet"] != "rel_type"
    }
    assert by_facet["field"]["field"] is None
    assert by_facet["field"]["level"] == "senior"
    assert by_facet["level"]["level"] is None
    assert by_facet["level"]["field"] == "artificial_intelligence"
    assert by_facet["skill_category"]["category"] is None
    assert by_facet["confidence_bucket"]["min_confidence"] is None
    # node_kind 那一条同时是节点总量：带着调用方选中的三个维度过滤。
    assert by_facet["node_kind"]["node_kinds"] == ["Job", "Field", "Skill"]
    assert by_facet["node_kind"]["field"] == "artificial_intelligence"
    # 第 2 条是边总量：仍然带着调用方选中的关系类型与阈值。
    totals_edge = transaction.calls[1][1]
    assert totals_edge["rel_types"] == ["REQUIRES", "PREFERS"]
    assert totals_edge["min_confidence"] == 0.5
    # 第 6 条是 rel_type 分面：放开自身选择扫全量类型，其余过滤原样保留。
    rel_type_facet = transaction.calls[5][1]
    assert rel_type_facet["rel_types"] == list(GRAPH_REL_TYPES)
    assert rel_type_facet["min_confidence"] == 0.5
    # confidence_bucket 反过来：只放开阈值，关系类型仍是调用方选中的那两个。
    assert by_facet["confidence_bucket"]["rel_types"] == ["REQUIRES", "PREFERS"]


def test_facets_endpoint_maps_missing_snapshot_to_404() -> None:
    service = MagicMock()
    service.get_graph_facets = AsyncMock(
        side_effect=GraphSnapshotNotFoundError("missing")
    )

    async def run():
        return await get_graph_facets(
            service=service,
            q=None,
            node_kinds=None,
            rel_types=None,
            field=None,
            level=None,
            category=None,
            min_weight=None,
            min_confidence=None,
            snapshot_id="snap_missing",
            facets=None,
        )

    response = asyncio.run(run())

    assert response.status_code == 404
    assert b"SNAPSHOT_NOT_FOUND" in response.body


def test_facets_endpoint_echoes_the_effective_filters() -> None:
    payload = {
        "as_of": "2026-08-29T00:00:00+00:00",
        "applied_filters": {
            "snapshot_id": None,
            "q": None,
            "field": None,
            "level": "senior",
            "category": None,
            "node_kinds": ["Job", "Field", "Skill"],
            "rel_types": [
                "REQUIRES",
                "PREFERS",
                "BELONGS_TO_FIELD",
                "SUPPORTED_BY",
                "FROM_SOURCE",
            ],
            "min_weight": None,
            "min_confidence": None,
            "facets": ["level"],
        },
        "total_node_count": 2,
        "total_edge_count": 4,
        "facets": {
            "node_kind": [],
            "rel_type": [],
            "field": [],
            "level": [
                {
                    "value": "senior",
                    "label": "高级",
                    "count": 2,
                    "share": 0.6667,
                    "selected": True,
                }
            ],
            "skill_category": [],
            "confidence_bucket": [],
        },
    }
    service = MagicMock()
    service.get_graph_facets = AsyncMock(return_value=payload)

    async def run():
        return await get_graph_facets(
            service=service,
            q=None,
            node_kinds=None,
            rel_types=None,
            field=None,
            level=None,
            category=None,
            min_weight=None,
            min_confidence=None,
            snapshot_id=None,
            facets=["level"],
        )

    body = asyncio.run(run())

    data = GraphFacetsData.model_validate(body["data"])
    assert data.applied_filters.level == "senior"
    assert data.applied_filters.node_kinds == ["Job", "Field", "Skill"]
    assert data.facets.level[0].selected is True
    assert data.facets.node_kind == []


def _skill_hub_arguments(**overrides: Any) -> dict[str, Any]:
    arguments: dict[str, Any] = {
        "skill": {
            "skill_id": "skill_python",
            "name": "Python",
            "normalized_name": "python",
            "category": "software_development",
            "description": "通用编程语言",
            "status": "published",
            "merged_into_skill_id": None,
        },
        "aliases": ["Py", "python3"],
        "demand": {
            "demand_job_count": 6,
            "demand_field_count": 2,
            "required_job_count": 4,
            "preferred_job_count": 2,
            "avg_weight": 0.755,
            "avg_confidence": 0.82,
        },
        "total_job_count": 20,
        "by_field": [("artificial_intelligence", 4), ("data_engineering", 2)],
        "by_level": [("senior", 4), ("junior", 2)],
        "jobs": [
            {
                "job_id": "job_1",
                "job_name": "资深 ai 工程师",
                "field": "artificial_intelligence",
                "level": "senior",
                "requirement": "required",
                "weight": 0.9,
                "confidence": 0.85,
                "evidence_count": 3,
            }
        ],
        "co_rows": [
            {
                "skill_id": "skill_pytorch",
                "name": "PyTorch",
                "category": "data_ai",
                "co_occurrence_count": 3,
                "skill_job_count": 5,
            }
        ],
        "evidence": [],
        "include_evidence": False,
        "field_names": {"artificial_intelligence": "人工智能"},
    }
    arguments.update(overrides)
    return arguments


def test_skill_hub_payload_reports_coverage_with_its_denominator() -> None:
    payload = _skill_hub_payload(**_skill_hub_arguments())

    demand = payload["demand"]
    assert demand["coverage_rate"] == pytest.approx(6 / 20)
    # 比率必须和分母一起给，否则 30% 无法判断是 6/20 还是 3/10。
    assert demand["total_job_count"] == 20
    assert demand["required_job_count"] + demand["preferred_job_count"] == 6
    assert payload["skill"]["category_label"] == "软件研发"
    assert payload["skill"]["aliases"] == ["Py", "python3"]
    assert payload["skill"]["merged_into_skill_id"] is None
    # job_limit 截断时 total 仍然是真实需求岗位数。
    assert payload["jobs"] == {
        "items": [
            {
                "job_id": "job_1",
                "job_name": "资深 ai 工程师",
                "field": "artificial_intelligence",
                "field_name": "人工智能",
                "level": "senior",
                "requirement": "required",
                "weight": 0.9,
                "confidence": 0.85,
                "evidence_count": 3,
            }
        ],
        "returned": 1,
        "total": 6,
        "truncated": True,
    }
    assert payload["by_field"][0]["field_name"] == "人工智能"
    assert payload["by_field"][1]["field_name"] == "data_engineering"
    assert payload["by_level"][0]["level_label"] == "高级"
    assert payload["by_level"][0]["share"] == pytest.approx(4 / 6, abs=1e-4)


def test_skill_hub_co_occurrence_math_and_zero_denominators() -> None:
    payload = _skill_hub_payload(**_skill_hub_arguments())

    partner = payload["co_occurring_skills"][0]
    # jaccard = 3 / (6 + 5 - 3)；lift = 3 * 20 / (6 * 5)。
    assert partner["jaccard"] == pytest.approx(3 / 8, abs=1e-4)
    assert partner["lift"] == pytest.approx(2.0, abs=1e-4)

    empty = _skill_hub_payload(
        **_skill_hub_arguments(
            demand={
                "demand_job_count": 0,
                "demand_field_count": 0,
                "required_job_count": 0,
                "preferred_job_count": 0,
                "avg_weight": None,
                "avg_confidence": None,
            },
            total_job_count=0,
            by_field=[],
            by_level=[],
            jobs=[],
            co_rows=[],
        )
    )
    # 分母为 0 时退化成 0，不抛 ZeroDivisionError 也不冒出无穷大。
    assert empty["demand"]["coverage_rate"] == 0.0
    assert empty["demand"]["avg_weight"] is None
    assert empty["jobs"]["truncated"] is False


def test_skill_hub_evidence_preview_is_opt_in_and_hides_source_text() -> None:
    without = _skill_hub_payload(**_skill_hub_arguments())
    assert without["evidence_preview"] is None

    with_evidence = _skill_hub_payload(
        **_skill_hub_arguments(
            include_evidence=True,
            evidence=[
                {
                    "evidence_id": "ev_1",
                    "job_id": "job_1",
                    "job_name": "资深 ai 工程师",
                    "text_span": "精通 Python",
                    "confidence": 0.9,
                }
            ],
        )
    )

    assert with_evidence["evidence_preview"] == [
        {
            "evidence_id": "ev_1",
            "job_id": "job_1",
            "job_name": "资深 ai 工程师",
            "text_span": "精通 Python",
            "confidence": 0.9,
        }
    ]
    assert "source_text" not in str(with_evidence)


def test_co_occurrence_runs_one_self_join_group_by_with_a_long_tail_cutoff() -> None:
    repository = GraphSkillHubRepository(MagicMock(), "ws_graph")

    statement = repository.co_occurrence_query(
        skill_id="skill_python",
        requirement="required",
        field="artificial_intelligence",
        level=None,
        limit=20,
    )
    sql = str(statement.compile(compile_kwargs={"literal_binds": True}))

    # 一次自连接：scope × anchor，共现计数与长尾阈值都留在 SQL 里。
    assert "JOIN skill_hub_anchor" in sql
    assert "GROUP BY" in sql
    assert "LIMIT 20" in sql
    # 长尾阈值必须由 SQL 的 HAVING 掐掉（而不是回到 Python 里过滤），阈值取
    # MIN_CO_OCCURRENCE。这里只断言子句的语义构件，不锁 SQLAlchemy 对
    # count(DISTINCT x) 的渲染形态——它渲染成 count(distinct(x))，
    # 换个 SQLAlchemy 版本还可能变，锁字面量属于脆性断言。
    normalized = " ".join(sql.split()).lower()
    assert normalized.count(" having ") == 1
    having_clause = normalized.split(" having ", 1)[1].split(" order by ", 1)[0]
    assert "count(" in having_clause
    assert "distinct" in having_clause
    assert "skill_hub_scope.job_id" in having_clause
    assert f">= {MIN_CO_OCCURRENCE}" in having_clause
    # 工作区隔离显式写死，不依赖会话级 loader criteria 穿透 CTE。
    assert sql.count("ws_graph") >= 2
    # requirement 只收敛锚定集合，不去过滤伙伴技能自身的必备/加分属性。
    assert sql.count("requirement_type = 'required'") == 1


def test_skill_hub_scan_keeps_the_published_latest_version_scope() -> None:
    repository = GraphSkillHubRepository(MagicMock(), "ws_graph")

    sql = str(
        repository._scan(
            skill_id="skill_python",
            requirement="any",
            field=None,
            level="senior",
        )[0].compile(compile_kwargs={"literal_binds": True})
    )

    assert "ORDER BY job_versions_1.version DESC" in sql
    assert "LIMIT 1" in sql
    assert "jobs.level = 'senior'" in sql
    # requirement='any' 不该冒出 requirement_type 过滤。
    assert "requirement_type =" not in sql


def test_skill_hub_endpoint_maps_missing_skill_to_404() -> None:
    service = MagicMock()
    service.get_skill_hub = AsyncMock(
        side_effect=SkillHubNotFoundError("技能不存在: skill_missing")
    )

    async def run():
        return await get_graph_skill_hub(
            "skill_missing",
            service=service,
            requirement="any",
            field=None,
            level=None,
            job_limit=50,
            co_occurrence_limit=20,
            include_evidence=False,
        )

    response = asyncio.run(run())

    assert response.status_code == 404
    assert b"SKILL_NOT_FOUND" in response.body


def test_skill_hub_endpoint_serialises_the_contract_shape() -> None:
    service = MagicMock()
    service.get_skill_hub = AsyncMock(
        return_value=_skill_hub_payload(**_skill_hub_arguments())
    )

    async def run():
        return await get_graph_skill_hub(
            "skill_python",
            service=service,
            requirement="required",
            field=None,
            level=None,
            job_limit=1,
            co_occurrence_limit=20,
            include_evidence=False,
        )

    body = asyncio.run(run())

    data = SkillHubData.model_validate(body["data"])
    assert data.demand.total_job_count == 20
    assert data.jobs.truncated is True
    assert data.co_occurring_skills[0].co_occurrence_count == 3
    assert data.evidence_preview is None
    service.get_skill_hub.assert_awaited_once_with(
        skill_id="skill_python",
        requirement="required",
        field=None,
        level=None,
        job_limit=1,
        co_occurrence_limit=20,
        include_evidence=False,
    )
