from __future__ import annotations

from dataclasses import dataclass

from neo4j import AsyncTransaction

from artifex.graph.projection import JobGraphProjection
from artifex.storage.neo4j import Neo4jSessionFactory
from artifex.storage.neo4j.graph import Neo4jGraphRepository
from artifex.storage.postgres import AsyncSessionFactory
from artifex.storage.postgres.graph_projection import GraphProjectionRepository


@dataclass(frozen=True, slots=True)
class GraphRebuildResult:
    discovered_jobs: int
    projected_jobs: int
    replaced_graph: bool


class GraphRebuilder:
    def __init__(
        self,
        postgres_session_factory: AsyncSessionFactory,
        neo4j_session_factory: Neo4jSessionFactory,
    ) -> None:
        self._postgres_session_factory = postgres_session_factory
        self._neo4j_session_factory = neo4j_session_factory

    async def rebuild(self, *, replace: bool = False) -> GraphRebuildResult:
        async with self._postgres_session_factory() as postgres_session:
            projection_repository = GraphProjectionRepository(postgres_session)
            version_ids = (
                await projection_repository.list_latest_published_job_version_ids()
            )
            projection_items: list[JobGraphProjection] = []
            for version_id in version_ids:
                projection_items.append(
                    await projection_repository.get_published_job_projection(
                        version_id
                    )
                )
            projections = tuple(projection_items)

        async with self._neo4j_session_factory() as neo4j_session:
            await neo4j_session.execute_write(
                self._rebuild_graph,
                projections,
                replace,
            )

        return GraphRebuildResult(
            discovered_jobs=len(version_ids),
            projected_jobs=len(projections),
            replaced_graph=replace,
        )

    @staticmethod
    async def _rebuild_graph(
        transaction: AsyncTransaction,
        projections: tuple[JobGraphProjection, ...],
        replace: bool,
    ) -> None:
        graph_repository = Neo4jGraphRepository(transaction)
        if replace:
            await graph_repository.clear_business_graph()
        for projection in projections:
            await graph_repository.replace_job_projection(projection)


__all__ = ["GraphRebuilder", "GraphRebuildResult"]
