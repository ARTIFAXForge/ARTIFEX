from __future__ import annotations

import asyncio
from collections import deque
from typing import Any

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


def test_dashboard_graph_is_bounded_deterministic_and_omits_evidence_text() -> None:
    transaction = _Transaction(
        [
            (
                {
                    "job": {
                        "job_id": "job_1",
                        "job_version_id": "jobv_1",
                        "name": "AI Agent 工程师",
                        "normalized_name": "ai agent 工程师",
                        "definition": "不应进入 Dashboard properties",
                        "field": "artificial_intelligence",
                        "level": "senior",
                        "status": "published",
                        "confidence": 0.9,
                    },
                    "field": {"code": "artificial_intelligence"},
                    "relationship": {"job_version_id": "jobv_1"},
                },
                {
                    "job": {
                        "job_id": "job_2",
                        "name": "大模型工程师",
                        "field": "artificial_intelligence",
                        "level": "senior",
                    },
                    "field": {"code": "artificial_intelligence"},
                    "relationship": {},
                },
            ),
            (
                {
                    "job_id": "job_1",
                    "relationship_type": "REQUIRES",
                    "relationship": {
                        "edge_id": "edge_1",
                        "weight": 0.8,
                        "confidence": 0.9,
                        "evidence_ids": ["secret_evidence"],
                        "job_version_id": "jobv_1",
                    },
                    "skill": {
                        "skill_id": "skill_python",
                        "name": "Python",
                        "normalized_name": "python",
                        "category": "software_development",
                        "description": "编程语言",
                        "status": "approved",
                    },
                },
            ),
            ({"job_count": 2},),
            (
                {
                    "skill_count": 5,
                    "skill_edge_count": 5,
                    "required_edge_count": 4,
                    "preferred_edge_count": 1,
                },
            ),
            ({"field_edge_count": 2, "field_count": 1},),
        ]
    )

    graph = asyncio.run(
        Neo4jGraphRepository(transaction).read_dashboard_graph(
            workspace_id="ws_graph",
            field="artificial_intelligence",
            level="senior",
            category=None,
            job_limit=1,
            edge_limit=2,
        )
    )

    assert graph["truncated"] is True
    assert [node["node_id"] for node in graph["nodes"]] == [
        "field:artificial_intelligence",
        "job:job_1",
        "skill:skill_python",
    ]
    # requires 排在 belongs_to_field 之前：语义优先级压过字母序。
    assert [edge["edge_type"] for edge in graph["edges"]] == [
        "requires",
        "belongs_to_field",
    ]
    assert graph["stats"] == {
        "returned_job_count": 1,
        "returned_field_count": 1,
        "returned_skill_count": 1,
        "returned_edge_count": 2,
        "total_job_count": 2,
        "total_skill_count": 5,
        "total_field_count": 1,
        "total_edge_count": 7,
    }
    serialized = str(graph)
    assert "不应进入 Dashboard properties" not in serialized
    assert "secret_evidence" not in serialized
    assert transaction.calls[0][1]["job_fetch_limit"] == 2
    assert transaction.calls[0][1]["job_offset"] == 0
    assert transaction.calls[1][1]["skill_edge_fetch_limit"] == 4
    assert transaction.calls[1][1]["per_job_edge_fetch_limit"] == 4


def test_dashboard_graph_queries_use_workspace_filters_and_hard_limits() -> None:
    jobs = load_cypher_query("read_dashboard_jobs")
    skills = load_cypher_query("read_dashboard_skill_edges")
    counts = load_cypher_query("count_dashboard_skill_edges")

    assert "workspace_id: $workspace_id" in jobs
    assert "LIMIT $job_fetch_limit" in jobs
    assert "LIMIT $skill_edge_fetch_limit" in skills
    assert "Evidence" not in jobs
    assert "Evidence" not in skills
    assert "count(DISTINCT skill)" in counts


def _job_record(index: int) -> dict[str, Any]:
    return {
        "job": {
            "job_id": f"job_{index}",
            "name": f"岗位 {index}",
            "field": "artificial_intelligence",
            "level": "senior",
        },
        "field": {"code": "artificial_intelligence"},
        "relationship": {},
    }


def _skill_edge_record(job_index: int, relationship_type: str) -> dict[str, Any]:
    kind = relationship_type.lower()
    return {
        "job_id": f"job_{job_index}",
        "relationship_type": relationship_type,
        "relationship": {
            "edge_id": f"{kind}:job_{job_index}",
            "weight": 0.95,
            "confidence": 0.95,
        },
        "skill": {
            "skill_id": f"skill_{kind}_{job_index}",
            "name": f"{kind} skill {job_index}",
            "category": "software_development",
        },
        "job_skill_edge_total": 2,
    }


def _four_job_transaction() -> _Transaction:
    # 4 个岗位，每个 1 条 requires + 1 条 prefers + 1 条 belongs_to_field。
    return _Transaction(
        [
            tuple(_job_record(index) for index in range(1, 5)),
            tuple(
                _skill_edge_record(index, relationship_type)
                for index in range(1, 5)
                for relationship_type in ("REQUIRES", "PREFERS")
            ),
            ({"job_count": 4},),
            (
                {
                    "skill_count": 8,
                    "skill_edge_count": 8,
                    "required_edge_count": 4,
                    "preferred_edge_count": 4,
                },
            ),
            ({"field_edge_count": 4, "field_count": 1},),
        ]
    )


def test_edge_truncation_keeps_required_skills_instead_of_alphabetical_order() -> None:
    """
    回归：字母序 belongs_to_field < prefers < requires 会把最重要的 requires 边排到
    最后并整体截成 0，技能节点连带消失，前端因此拿到一张「这些岗位没有硬技能要求」
    的假图。
    """
    graph = asyncio.run(
        Neo4jGraphRepository(_four_job_transaction()).read_dashboard_graph(
            workspace_id="ws_graph",
            job_limit=4,
            edge_limit=4,
        )
    )

    edge_types = [edge["edge_type"] for edge in graph["edges"]]

    assert edge_types == ["requires"] * 4
    assert [
        node["node_id"] for node in graph["nodes"] if node["node_type"] == "skill"
    ] == [f"skill:skill_requires_{index}" for index in range(1, 5)]
    assert graph["truncation"]["edges"]["by_edge_type"] == [
        {"edge_type": "requires", "returned": 4, "total": 4},
        {"edge_type": "belongs_to_field", "returned": 0, "total": 4},
        {"edge_type": "prefers", "returned": 0, "total": 4},
    ]


def test_per_job_edge_floor_gives_every_returned_job_a_skill_edge() -> None:
    """保底额度存在时，排序靠后的岗位也必须拿到自己的技能边。"""
    graph = asyncio.run(
        Neo4jGraphRepository(_four_job_transaction()).read_dashboard_graph(
            workspace_id="ws_graph",
            job_limit=4,
            edge_limit=8,
            per_job_edge_floor=2,
        )
    )

    skill_edge_sources = {
        edge["source_node_id"]
        for edge in graph["edges"]
        if edge["target_node_id"].startswith("skill:")
    }

    assert skill_edge_sources == {f"job:job_{index}" for index in range(1, 5)}
    assert len(graph["edges"]) == 8


def test_edge_priority_weight_mode_ignores_semantic_rank() -> None:
    transaction = _Transaction(
        [
            (_job_record(1),),
            (
                {
                    "job_id": "job_1",
                    "relationship_type": "PREFERS",
                    "relationship": {
                        "edge_id": "prefers:job_1",
                        "weight": 0.99,
                        "confidence": 0.99,
                    },
                    "skill": {"skill_id": "skill_strong", "name": "强加分技能"},
                    "job_skill_edge_total": 2,
                },
                {
                    "job_id": "job_1",
                    "relationship_type": "REQUIRES",
                    "relationship": {
                        "edge_id": "requires:job_1",
                        "weight": 0.10,
                        "confidence": 0.10,
                    },
                    "skill": {"skill_id": "skill_weak", "name": "弱必备技能"},
                    "job_skill_edge_total": 2,
                },
            ),
            ({"job_count": 1},),
            (
                {
                    "skill_count": 2,
                    "skill_edge_count": 2,
                    "required_edge_count": 1,
                    "preferred_edge_count": 1,
                },
            ),
            ({"field_edge_count": 1, "field_count": 1},),
        ]
    )

    graph = asyncio.run(
        Neo4jGraphRepository(transaction).read_dashboard_graph(
            workspace_id="ws_graph",
            job_limit=1,
            edge_limit=1,
            edge_priority="weight",
            per_job_edge_floor=0,
        )
    )

    assert [edge["edge_id"] for edge in graph["edges"]] == ["prefers:job_1"]


def test_isolated_jobs_stay_on_the_graph_with_a_truncated_edge_badge() -> None:
    """
    孤立岗位不隐藏：隐藏会读成「这个领域没有这些岗位」。节点上必须挂出还差多少条边。
    """
    graph = asyncio.run(
        Neo4jGraphRepository(_four_job_transaction()).read_dashboard_graph(
            workspace_id="ws_graph",
            job_limit=4,
            edge_limit=4,
            per_job_edge_floor=0,
        )
    )

    job_nodes = {
        node["node_id"]: node for node in graph["nodes"] if node["node_type"] == "job"
    }

    assert set(job_nodes) == {f"job:job_{index}" for index in range(1, 5)}
    assert all(node["has_more_neighbors"] for node in job_nodes.values())
    # 每个岗位共 3 条边（requires + prefers + belongs_to_field），本次只画出 1 条。
    assert all(node["truncated_edge_count"] == 2 for node in job_nodes.values())


def test_job_offset_pages_the_job_window_instead_of_hard_truncating() -> None:
    transaction = _four_job_transaction()

    asyncio.run(
        Neo4jGraphRepository(transaction).read_dashboard_graph(
            workspace_id="ws_graph",
            job_limit=2,
            edge_limit=8,
            job_offset=2,
        )
    )

    assert transaction.calls[0][1]["job_offset"] == 2
    assert "SKIP $job_offset" in load_cypher_query("read_dashboard_jobs")


def test_truncation_structure_reports_every_dimension() -> None:
    graph = asyncio.run(
        Neo4jGraphRepository(_four_job_transaction()).read_dashboard_graph(
            workspace_id="ws_graph",
            job_limit=4,
            edge_limit=4,
        )
    )

    truncation = graph["truncation"]

    assert truncation["jobs"] == {
        "returned": 4,
        "total": 4,
        "truncated": False,
        "offset": 0,
    }
    assert truncation["edges"]["returned"] == 4
    assert truncation["edges"]["total"] == 12
    assert truncation["edges"]["truncated"] is True
    assert truncation["skills"]["total"] == 8
    assert truncation["fields"] == {"returned": 1, "total": 1, "truncated": False}
    assert graph["stats"]["total_field_count"] == 1


def test_per_job_subquery_and_type_breakdown_live_in_cypher() -> None:
    skills = load_cypher_query("read_dashboard_skill_edges")
    counts = load_cypher_query("count_dashboard_skill_edges")
    field_counts = load_cypher_query("count_dashboard_field_edges")

    assert "LIMIT $per_job_edge_fetch_limit" in skills
    assert "LIMIT $skill_edge_fetch_limit" in skills
    assert "job_skill_edge_total" in skills
    assert "required_edge_count" in counts
    assert "preferred_edge_count" in counts
    assert "count(DISTINCT field_node) AS field_count" in field_counts


def test_dashboard_skill_query_does_not_call_type_on_projected_map() -> None:
    skills = load_cypher_query("read_dashboard_skill_edges")

    # RETURN 把 properties(relationship) 投影回 relationship；最终 ORDER BY
    # 必须使用同时投影出的字符串 relationship_type，不能再调用 type(Map)。
    outer_order_by = skills.rsplit("ORDER BY", maxsplit=1)[1]

    assert "CASE relationship_type" in outer_order_by
    assert "type(relationship)" not in outer_order_by


def _service_graph(*, truncated: bool = True) -> dict[str, Any]:
    return {
        "truncated": truncated,
        "nodes": [
            {
                "node_id": "job:job_1",
                "node_type": "job",
                "label": "岗位 1",
                "field": "artificial_intelligence",
                "level": "senior",
                "category": None,
                "truncated_edge_count": 2,
                "has_more_neighbors": True,
                "properties": {"job_id": "job_1"},
            },
            {
                "node_id": "skill:skill_1",
                "node_type": "skill",
                "label": "Python",
                "field": None,
                "level": None,
                "category": "software_development",
                "truncated_edge_count": 0,
                "has_more_neighbors": False,
                "properties": {"skill_id": "skill_1"},
            },
        ],
        "edges": [],
        "truncation": {
            "jobs": {
                "returned": 1,
                "total": 9,
                "truncated": truncated,
                "offset": 0,
            },
            "edges": {
                "returned": 0,
                "total": 0,
                "truncated": False,
                "by_edge_type": [],
            },
            "skills": {"returned": 1, "total": 1, "truncated": False},
            "fields": {"returned": 0, "total": 0, "truncated": False},
        },
        "stats": {
            "returned_job_count": 1,
            "returned_field_count": 0,
            "returned_skill_count": 1,
            "returned_edge_count": 0,
            "total_job_count": 9,
            "total_skill_count": 1,
            "total_field_count": 0,
            "total_edge_count": 0,
        },
    }


def _dashboard_service(graph: dict[str, Any], cache: Any = None) -> Any:
    from unittest.mock import AsyncMock, MagicMock

    from artifex.ontology.graph_service import GraphService

    neo4j_factory = MagicMock()
    session = MagicMock()
    session.begin_transaction = AsyncMock(return_value=MagicMock())
    neo4j_factory.return_value.__aenter__ = AsyncMock(return_value=session)
    neo4j_factory.return_value.__aexit__ = AsyncMock(return_value=False)
    service = GraphService(
        postgres_session_factory=MagicMock(),
        neo4j_session_factory=neo4j_factory,
        dashboard_cache=cache,
    )
    repository = MagicMock()
    repository.read_dashboard_graph = AsyncMock(return_value=graph)
    service._field_display_names = AsyncMock(  # type: ignore[method-assign]
        return_value={"artificial_intelligence": "人工智能"}
    )
    return service, repository


def test_cache_block_tells_the_client_whether_as_of_is_stale() -> None:
    from unittest.mock import patch

    from artifex.dashboard.cache import DashboardCache

    cache = DashboardCache(ttl_seconds=300.0)
    service, repository = _dashboard_service(_service_graph(), cache=cache)

    with patch(
        "artifex.ontology.graph_service.Neo4jGraphRepository",
        return_value=repository,
    ):
        first = asyncio.run(service.get_dashboard_graph())
        second = asyncio.run(service.get_dashboard_graph())

    assert first["cache"]["hit"] is False
    assert first["cache"]["ttl_seconds"] == 300.0
    # 第二次命中缓存：as_of 是旧值，前端必须能分辨。
    assert second["cache"]["hit"] is True
    assert second["as_of"] == first["as_of"]
    assert repository.read_dashboard_graph.await_count == 1


def test_suggested_filters_only_appear_when_the_graph_is_truncated() -> None:
    from unittest.mock import patch

    service, repository = _dashboard_service(_service_graph())
    with patch(
        "artifex.ontology.graph_service.Neo4jGraphRepository",
        return_value=repository,
    ):
        truncated = asyncio.run(service.get_dashboard_graph())

    service, repository = _dashboard_service(_service_graph(truncated=False))
    with patch(
        "artifex.ontology.graph_service.Neo4jGraphRepository",
        return_value=repository,
    ):
        complete = asyncio.run(service.get_dashboard_graph())

    assert complete["suggested_filters"] == []
    dimensions = {item["dimension"] for item in truncated["suggested_filters"]}
    assert dimensions == {"field", "level", "skill_category"}
    field_suggestion = next(
        item for item in truncated["suggested_filters"] if item["dimension"] == "field"
    )
    # 领域用 PostgreSQL 的展示名，不是机器码。
    assert field_suggestion["label"] == "人工智能"
    assert field_suggestion["value"] == "artificial_intelligence"
