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
            ({"skill_count": 5, "skill_edge_count": 5},),
            ({"field_edge_count": 2},),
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
    assert [edge["edge_type"] for edge in graph["edges"]] == [
        "belongs_to_field",
        "requires",
    ]
    assert graph["stats"] == {
        "returned_job_count": 1,
        "returned_field_count": 1,
        "returned_skill_count": 1,
        "returned_edge_count": 2,
        "total_job_count": 2,
        "total_skill_count": 5,
        "total_edge_count": 7,
    }
    serialized = str(graph)
    assert "不应进入 Dashboard properties" not in serialized
    assert "secret_evidence" not in serialized
    assert transaction.calls[0][1]["job_fetch_limit"] == 2
    assert transaction.calls[1][1]["skill_edge_fetch_limit"] == 4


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
