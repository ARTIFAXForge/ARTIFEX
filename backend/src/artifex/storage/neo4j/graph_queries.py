from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from neo4j import AsyncTransaction

from artifex.storage.neo4j.queries import load_cypher_query


@dataclass(frozen=True, slots=True)
class GraphQueryResult:
    nodes: list[dict[str, Any]]
    edges: list[dict[str, Any]]
    field: str
    graph_version: str | None = None


class Neo4jGraphQueryRepository:
    """Read graph projections inside a caller-owned transaction."""

    def __init__(self, transaction: AsyncTransaction) -> None:
        self._transaction = transaction

    async def get_job_graph(self, job_id: str) -> GraphQueryResult | None:
        result = await self._transaction.run(
            load_cypher_query("get_job_graph"),
            parameters={"job_id": job_id},
        )
        record = await result.single()
        if record is None:
            return None
        return GraphQueryResult(
            nodes=[dict(record["job_node"]), *map(dict, record["skill_nodes"])],
            edges=[dict(item) for item in record["skill_edges"]],
            field=str(record["field"]),
            graph_version=(
                str(record["graph_version"])
                if record["graph_version"] is not None
                else None
            ),
        )

    async def get_field_graph(
        self,
        field: str,
        *,
        source_ids: list[str] | None = None,
        include_statuses: list[str] | None = None,
    ) -> GraphQueryResult | None:
        result = await self._transaction.run(
            load_cypher_query("get_field_graph"),
            parameters={
                "field": field,
                "source_ids": source_ids or [],
                "include_statuses": include_statuses or [],
            },
        )
        record = await result.single()
        if record is None:
            return None
        return GraphQueryResult(
            nodes=[dict(item) for item in record["nodes"]],
            edges=[dict(item) for item in record["edges"]],
            field=str(record["field"]),
        )


__all__ = ["GraphQueryResult", "Neo4jGraphQueryRepository"]
