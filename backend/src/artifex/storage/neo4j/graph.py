from __future__ import annotations

from collections.abc import Sequence

from neo4j import AsyncTransaction

from artifex.graph.projection import JobGraphProjection
from artifex.storage.neo4j.migrations import MIGRATION_LABEL
from artifex.storage.neo4j.queries import load_cypher_query


class Neo4jGraphRepository:
    """Write idempotent PostgreSQL projections inside a caller-owned transaction."""

    def __init__(self, transaction: AsyncTransaction) -> None:
        self._transaction = transaction

    async def replace_job_projection(
        self,
        projection: JobGraphProjection,
    ) -> None:
        result = await self._transaction.run(
            load_cypher_query("replace_job_projection"),
            parameters=projection.to_cypher_parameters(),
        )
        await result.consume()

    async def delete_merged_skills(self, skill_ids: Sequence[str]) -> None:
        if not skill_ids:
            return
        result = await self._transaction.run(
            load_cypher_query("delete_merged_skills"),
            parameters={"skill_ids": sorted(set(skill_ids))},
        )
        await result.consume()

    async def delete_job_projection(self, job_id: str) -> None:
        result = await self._transaction.run(
            load_cypher_query("delete_job_projection"),
            parameters={"job_id": job_id},
        )
        await result.consume()

    async def clear_business_graph(self) -> None:
        result = await self._transaction.run(
            load_cypher_query("clear_business_graph"),
            parameters={"migration_label": MIGRATION_LABEL},
        )
        await result.consume()


__all__ = ["Neo4jGraphRepository"]
