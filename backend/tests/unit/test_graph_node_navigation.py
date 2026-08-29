"""服务端节点搜索与增量邻域展开（GET /graphs/nodes、/graphs/nodes/{id}/neighbors）。"""

from __future__ import annotations

import asyncio
from collections import deque
from typing import Any
from unittest.mock import AsyncMock, MagicMock

import pytest

from artifex.api.routers.graphs import (
    get_graph_node_neighbors,
    search_graph_nodes,
)
from artifex.ontology.graph_service import (
    GraphNodeCursorError,
    GraphNodeNotFoundError,
    GraphSnapshotNotFoundError,
    _neighborhood_payload,
    _search_snapshot_nodes,
    _snapshot_neighborhood,
    decode_graph_cursor,
    encode_graph_cursor,
)
from artifex.storage.neo4j.graph import Neo4jGraphRepository
from artifex.storage.neo4j.queries import load_cypher_query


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
        return _Result(self.results.popleft())


def _snapshot_payload() -> dict[str, Any]:
    """一份最小但完整的快照 payload：一个岗位 + 一个领域 + 三个技能。"""
    return {
        "nodes": [
            {
                "element_id": "n_job",
                "labels": ["Job"],
                "properties": {
                    "job_id": "job_1",
                    "job_version_id": "jobv_1",
                    "name": "AI Agent 工程师",
                    "normalized_name": "ai agent 工程师",
                    "field": "artificial_intelligence",
                    "level": "senior",
                    "definition": "熟悉 python 与分布式训练的岗位定义正文",
                },
            },
            {
                "element_id": "n_field",
                "labels": ["Field"],
                "properties": {"code": "artificial_intelligence"},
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
                "element_id": "n_python_pro",
                "labels": ["Skill"],
                "properties": {
                    "skill_id": "skill_python_pro",
                    "name": "Python 进阶",
                    "normalized_name": "python 进阶",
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
                "source_element_id": "n_job",
                "target_element_id": "n_field",
                "relationship_id": "r_field",
                "rel_type": "BELONGS_TO_FIELD",
                "properties": {"job_version_id": "jobv_1"},
            },
            {
                "source_element_id": "n_job",
                "target_element_id": "n_python",
                "relationship_id": "r_python",
                "rel_type": "REQUIRES",
                "properties": {
                    "edge_id": "edge_python",
                    "weight": 0.9,
                    "confidence": 0.8,
                    "evidence_ids": ["ev_1", "ev_2"],
                },
            },
            {
                "source_element_id": "n_job",
                "target_element_id": "n_python_pro",
                "relationship_id": "r_python_pro",
                "rel_type": "REQUIRES",
                "properties": {
                    "edge_id": "edge_python_pro",
                    "weight": 0.5,
                    "confidence": 0.95,
                    "evidence_ids": [],
                },
            },
            {
                "source_element_id": "n_job",
                "target_element_id": "n_k8s",
                "relationship_id": "r_k8s",
                "rel_type": "PREFERS",
                "properties": {
                    "edge_id": "edge_k8s",
                    "weight": 0.2,
                    "confidence": 0.4,
                },
            },
        ],
    }


def test_snapshot_search_ranks_exact_prefix_then_body_text() -> None:
    hits, by_kind = _search_snapshot_nodes(
        _snapshot_payload(),
        query="python",
        node_kinds=("Job", "Field", "Skill"),
        field=None,
        level=None,
        category=None,
        alias_ranks={},
        offset=0,
        limit=20,
    )

    assert [(hit["node_id"], hit["matched_on"]) for hit in hits] == [
        ("skill:skill_python", "name"),
        ("skill:skill_python_pro", "name"),
        ("job:job_1", "text"),
    ]
    assert by_kind == {"Skill": 2, "Job": 1}
    # 岗位是靠 definition 命中的，但正文本身绝不能跟着结果流出去。
    assert "岗位定义正文" not in str(hits)


def test_snapshot_search_hits_skill_aliases_and_marks_matched_on() -> None:
    hits, by_kind = _search_snapshot_nodes(
        _snapshot_payload(),
        query="k8s",
        node_kinds=("Job", "Field", "Skill"),
        field=None,
        level=None,
        category=None,
        # skill_aliases 里 "k8s" 精确命中 Kubernetes。
        alias_ranks={"skill_k8s": 0},
        offset=0,
        limit=20,
    )

    assert [(hit["node_id"], hit["matched_on"]) for hit in hits] == [
        ("skill:skill_k8s", "alias")
    ]
    assert by_kind == {"Skill": 1}


def test_snapshot_search_scopes_category_to_skills_only() -> None:
    hits, by_kind = _search_snapshot_nodes(
        _snapshot_payload(),
        query=None,
        node_kinds=("Job", "Field", "Skill"),
        field=None,
        level=None,
        category="software_development",
        alias_ranks={},
        offset=0,
        limit=20,
    )

    assert {hit["node_type"] for hit in hits} == {"skill"}
    assert by_kind == {"Skill": 2}


def test_snapshot_neighbors_skip_loaded_nodes_but_keep_their_edges() -> None:
    center, neighbors, edges, by_kind, by_rel_type = _snapshot_neighborhood(
        _snapshot_payload(),
        label="Job",
        business_id="job_1",
        hops=1,
        node_kinds=("Job", "Field", "Skill", "Evidence", "Source"),
        rel_types=("REQUIRES", "PREFERS", "BELONGS_TO_FIELD"),
        min_weight=None,
        min_confidence=None,
        exclude_node_ids=("skill:skill_python",),
        order_by="weight",
        offset=0,
        limit=10,
    )

    assert center["node_id"] == "job:job_1"
    # 前端已加载的 Python 不再重复返回……
    assert [node["node_id"] for node in neighbors] == [
        "skill:skill_python_pro",
        "skill:skill_k8s",
        "field:artificial_intelligence",
    ]
    # ……但连向它的边仍然要给，否则前端拼图会断线。
    assert "skill:skill_python" in {edge["target_node_id"] for edge in edges}
    python_edge = next(
        edge for edge in edges if edge["target_node_id"] == "skill:skill_python"
    )
    assert python_edge["evidence_count"] == 2
    assert "evidence_ids" not in python_edge
    assert by_kind == {"Skill": 3, "Field": 1}
    assert by_rel_type == {"REQUIRES": 2, "PREFERS": 1, "BELONGS_TO_FIELD": 1}


def test_snapshot_neighbors_honour_order_by_and_min_confidence() -> None:
    _, neighbors, _, _, _ = _snapshot_neighborhood(
        _snapshot_payload(),
        label="Job",
        business_id="job_1",
        hops=1,
        node_kinds=("Skill",),
        rel_types=("REQUIRES", "PREFERS"),
        min_weight=None,
        min_confidence=0.5,
        exclude_node_ids=(),
        order_by="confidence",
        offset=0,
        limit=10,
    )

    # confidence=0.4 的 Kubernetes 被阈值挡掉，其余按置信度倒序。
    assert [node["node_id"] for node in neighbors] == [
        "skill:skill_python_pro",
        "skill:skill_python",
    ]


def test_snapshot_neighbors_reject_unknown_center() -> None:
    with pytest.raises(GraphNodeNotFoundError):
        _snapshot_neighborhood(
            _snapshot_payload(),
            label="Job",
            business_id="missing",
            hops=1,
            node_kinds=("Skill",),
            rel_types=("REQUIRES",),
            min_weight=None,
            min_confidence=None,
            exclude_node_ids=(),
            order_by="weight",
            offset=0,
            limit=10,
        )


def test_neighborhood_payload_marks_outer_ring_and_next_cursor() -> None:
    payload = _neighborhood_payload(
        center={
            "node_id": "job:job_1",
            "node_type": "job",
            "label": "AI Agent 工程师",
            "degree": 4,
        },
        neighbors=[
            {
                "node_id": "skill:skill_python",
                "node_type": "skill",
                "label": "Python",
                "sublabel": "software_development",
                "field": None,
                "level": None,
                "category": "software_development",
                "degree": 7,
                "business_id": "skill_python",
                "properties": {"skill_id": "skill_python"},
                "anchor_rel_types": ("REQUIRES",),
            }
        ],
        edges=[
            {
                "edge_id": "edge_python",
                "source_node_id": "job:job_1",
                "target_node_id": "skill:skill_python",
                "edge_type": "requires",
                "weight": 0.9,
                "confidence": 0.8,
                "evidence_count": 2,
            }
        ],
        node_kinds=("Job", "Skill"),
        rel_types=("REQUIRES", "PREFERS"),
        by_kind={"Skill": 9},
        by_rel_type={"REQUIRES": 9},
        offset=0,
        limit=1,
    )

    node = payload["nodes"][0]
    # 度数 7 > 本次返回的 1 条相连边 ⇒ 外面还有没展开的邻居。
    assert node["has_more_neighbors"] is True
    truncation = payload["truncation"]
    assert truncation["returned_node_count"] == 1
    assert truncation["total_neighbor_count"] == 9
    assert truncation["truncated"] is True
    assert decode_graph_cursor(truncation["next_cursor"]) == 1
    assert truncation["by_kind"] == [
        {"kind": "Job", "returned": 0, "total": 0},
        {"kind": "Skill", "returned": 1, "total": 9},
    ]
    assert truncation["by_rel_type"] == [
        {"rel_type": "PREFERS", "returned": 0, "total": 0},
        {"rel_type": "REQUIRES", "returned": 1, "total": 9},
    ]


def test_neighborhood_payload_does_not_claim_more_on_partial_page() -> None:
    payload = _neighborhood_payload(
        center={
            "node_id": "job:job_1",
            "node_type": "job",
            "label": "AI Agent 工程师",
            "degree": 4,
        },
        neighbors=[],
        edges=[],
        node_kinds=("Skill",),
        rel_types=("REQUIRES",),
        # 总量里仍含被 exclude_node_ids 过滤掉的邻居，不能据此说还有下一页。
        by_kind={"Skill": 3},
        by_rel_type={"REQUIRES": 3},
        offset=0,
        limit=10,
    )

    assert payload["truncation"]["truncated"] is False
    assert payload["truncation"]["next_cursor"] is None


def test_graph_cursor_round_trips_and_rejects_garbage() -> None:
    assert decode_graph_cursor(None) == 0
    assert decode_graph_cursor(encode_graph_cursor(120)) == 120
    with pytest.raises(GraphNodeCursorError):
        decode_graph_cursor("not-a-cursor")


def test_node_neighbors_query_binds_workspace_on_both_ends_and_limits_in_cypher() -> (
    None
):
    query = load_cypher_query("read_node_neighbors")

    # 中心节点走带标签的索引锚点。
    assert "MATCH (job:Job {workspace_id: $workspace_id, job_id: $business_id})" in query
    # 路径上每一个节点（含另一端与中间节点）都再校验一次工作区。
    assert "ALL(step IN nodes(path) WHERE step.workspace_id = $workspace_id)" in query
    # 排序与截断必须发生在 Cypher 内。
    assert "SKIP $offset" in query
    assert "LIMIT $limit" in query
    assert "ORDER BY CASE $order_by" in query

    edges_query = load_cypher_query("read_node_neighbor_edges")
    assert "other.workspace_id = $workspace_id" in edges_query
    assert "anchor.workspace_id = $workspace_id" in edges_query
    # 只回计数，不回 evidence_ids 全量数组。
    assert "size(coalesce(edge.evidence_ids, []))" in edges_query


def test_search_query_covers_alias_lookup_and_rank_buckets() -> None:
    query = load_cypher_query("search_graph_nodes")

    assert "skill.skill_id IN $alias_skill_ids" in query
    assert "coalesce($alias_ranks[skill.skill_id], 9) AS alias_rank" in query
    assert "'alias'" in query
    assert "SKIP $offset" in query
    assert "LIMIT $limit" in query


def test_repository_search_nodes_shapes_hits_and_passes_alias_parameters() -> None:
    transaction = _Transaction(
        [
            (
                {
                    "kind": "Skill",
                    "labels": ["Skill"],
                    "properties": {
                        "skill_id": "skill_k8s",
                        "name": "Kubernetes",
                        "normalized_name": "kubernetes",
                        "category": "infrastructure_network",
                    },
                    "rank": 0,
                    "matched_on": "alias",
                    "degree": 12,
                },
            ),
            ({"kind": "Skill", "node_count": 1},),
        ]
    )

    hits, by_kind = asyncio.run(
        Neo4jGraphRepository(transaction).search_nodes(  # type: ignore[arg-type]
            workspace_id="ws_graph",
            query="k8s",
            node_kinds=("Job", "Field", "Skill"),
            field=None,
            level=None,
            category=None,
            alias_ranks={"skill_k8s": 0},
            offset=0,
            limit=20,
        )
    )

    assert by_kind == {"Skill": 1}
    assert hits[0]["node_id"] == "skill:skill_k8s"
    assert hits[0]["matched_on"] == "alias"
    assert hits[0]["degree"] == 12
    search_parameters = transaction.calls[0][1]
    assert search_parameters["alias_skill_ids"] == ["skill_k8s"]
    assert search_parameters["alias_ranks"] == {"skill_k8s": 0}
    assert search_parameters["workspace_id"] == "ws_graph"
    # 计数查询不带分页参数，否则总量会被这一页截断。
    assert "offset" not in transaction.calls[1][1]


def test_repository_neighbors_drop_long_body_properties() -> None:
    transaction = _Transaction(
        [
            (
                {
                    "node_id": "evidence:ev_1",
                    "element_id": "4:abc:1",
                    "labels": ["Evidence"],
                    "properties": {
                        "evidence_id": "ev_1",
                        "text_span": "使用 Kubernetes 部署",
                        "source_text": "不应外泄的证据原文",
                        "confidence": 0.7,
                    },
                    "hop_distance": 2,
                    "anchor_rel_types": ["SUPPORTED_BY"],
                    "degree": 3,
                },
            )
        ]
    )

    neighbors = asyncio.run(
        Neo4jGraphRepository(transaction).read_node_neighbors(  # type: ignore[arg-type]
            workspace_id="ws_graph",
            label="Job",
            business_id="job_1",
            hops=2,
            node_kinds=("Evidence",),
            rel_types=("SUPPORTED_BY",),
            min_weight=None,
            min_confidence=0.5,
            exclude_node_ids=("skill:skill_python",),
            order_by="degree",
            offset=0,
            limit=100,
        )
    )

    assert neighbors[0]["node_id"] == "evidence:ev_1"
    assert neighbors[0]["anchor_rel_types"] == ("SUPPORTED_BY",)
    assert "source_text" not in neighbors[0]["properties"]
    assert "不应外泄的证据原文" not in str(neighbors)
    parameters = transaction.calls[0][1]
    assert parameters["exclude_node_ids"] == ["skill:skill_python"]
    assert parameters["order_by"] == "degree"
    assert parameters["min_confidence"] == 0.5


def test_search_endpoint_maps_missing_snapshot_to_404() -> None:
    service = MagicMock()
    service.search_graph_nodes = AsyncMock(
        side_effect=GraphSnapshotNotFoundError("missing")
    )

    async def run():
        return await search_graph_nodes(
            service=service,
            q="python",
            node_kinds=None,
            field=None,
            level=None,
            category=None,
            snapshot_id="snap_missing",
            page=1,
            page_size=20,
        )

    response = asyncio.run(run())

    assert response.status_code == 404
    assert b"SNAPSHOT_NOT_FOUND" in response.body


def _run_neighbors(service: Any, **overrides: Any):
    arguments: dict[str, Any] = {
        "hops": 1,
        "limit": 100,
        "cursor": None,
        "node_kinds": None,
        "rel_types": None,
        "min_weight": None,
        "min_confidence": None,
        "exclude_node_ids": None,
        "snapshot_id": None,
        "order_by": "weight",
    }
    node_id = overrides.pop("node_id", "job:job_1")
    arguments.update(overrides)

    async def run():
        return await get_graph_node_neighbors(node_id, service=service, **arguments)

    return asyncio.run(run())


def test_neighbors_endpoint_rejects_malformed_node_id() -> None:
    service = MagicMock()
    service.get_node_neighbors = AsyncMock(side_effect=ValueError("Invalid node id"))

    response = _run_neighbors(service, node_id="job_1")

    assert response.status_code == 400
    assert b"INVALID_NODE_ID" in response.body


def test_neighbors_endpoint_rejects_bad_cursor_and_missing_node() -> None:
    service = MagicMock()
    service.get_node_neighbors = AsyncMock(
        side_effect=GraphNodeCursorError("游标不可解析: xx")
    )
    cursor_response = _run_neighbors(service, cursor="xx")
    assert cursor_response.status_code == 400
    assert b"INVALID_CURSOR" in cursor_response.body

    service.get_node_neighbors = AsyncMock(
        side_effect=GraphNodeNotFoundError("图节点不存在")
    )
    missing_response = _run_neighbors(service)
    assert missing_response.status_code == 404
    assert b"GRAPH_NODE_NOT_FOUND" in missing_response.body


def test_neighbors_endpoint_caps_excluded_node_ids() -> None:
    service = MagicMock()
    service.get_node_neighbors = AsyncMock(return_value={})

    response = _run_neighbors(
        service,
        exclude_node_ids=[f"skill:skill_{index}" for index in range(501)],
    )

    assert response.status_code == 400
    assert b"TOO_MANY_EXCLUDED_NODES" in response.body
    service.get_node_neighbors.assert_not_awaited()
