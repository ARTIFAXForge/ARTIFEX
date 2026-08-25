from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any
from uuid import uuid4

from artifex.dashboard.cache import DashboardCache, DashboardCacheBlock
from artifex.models.graph_snapshot import GraphSnapshot
from artifex.storage.neo4j import Neo4jSessionFactory
from artifex.storage.neo4j.graph import (
    FieldGraphNotFoundError,
    JobGraphNotFoundError,
    Neo4jGraphRepository,
)
from artifex.storage.postgres import AsyncSessionFactory
from artifex.storage.postgres.graph_snapshots import (
    GraphSnapshotNotFoundError,
    GraphSnapshotRepository,
)
from artifex.models.base import DEFAULT_WORKSPACE_ID
from artifex.storage.postgres.workspace_scope import set_workspace_scope


@dataclass(frozen=True, slots=True)
class SnapshotBuildResult:
    snapshot_id: str
    job_count: int
    skill_count: int
    field_count: int
    evidence_count: int
    source_count: int
    edge_count: int
    created_at: datetime
    rebuild_performed: bool


@dataclass(frozen=True, slots=True)
class SnapshotExport:
    snapshot_id: str
    label: str | None
    created_at: datetime
    nodes: list[dict[str, Any]]
    edges: list[dict[str, Any]]
    stats: dict[str, int]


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
    ) -> dict[str, Any]:
        async def load() -> dict[str, Any]:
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
                )
            return {
                "as_of": as_of,
                "field": field,
                "level": level,
                "category": category,
                "job_limit": job_limit,
                "edge_limit": edge_limit,
                **graph,
            }

        if self._dashboard_cache is None:
            return await load()
        return await self._dashboard_cache.get_or_load(
            workspace_id=self._workspace_id,
            block=DashboardCacheBlock.GRAPH,
            parameters=(field, level, category, job_limit, edge_limit),
            loader=load,
        )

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
            job_count=stats["job_count"],
            skill_count=stats["skill_count"],
            field_count=stats["field_count"],
            evidence_count=stats["evidence_count"],
            source_count=stats["source_count"],
            edge_count=edge_count,
            created_at=completed_at,
            rebuild_performed=rebuild,
        )

    async def export_snapshot(self, snapshot_id: str) -> SnapshotExport:
        async with self._postgres_session_factory() as pg_session:
            set_workspace_scope(pg_session, self._workspace_id)
            repository = GraphSnapshotRepository(pg_session)
            snapshot = await repository.get(snapshot_id)
            payload = snapshot.payload or {}
            created_at = snapshot.created_at
            if created_at is not None and created_at.tzinfo is None:
                created_at = created_at.replace(tzinfo=UTC)
            return SnapshotExport(
                snapshot_id=snapshot.snapshot_id,
                label=snapshot.label,
                created_at=created_at,
                nodes=list(payload.get("nodes", [])),
                edges=list(payload.get("edges", [])),
                stats={
                    "job_count": snapshot.job_count,
                    "skill_count": snapshot.skill_count,
                    "field_count": snapshot.field_count,
                    "evidence_count": snapshot.evidence_count,
                    "source_count": snapshot.source_count,
                    "edge_count": snapshot.edge_count,
                },
            )


__all__ = [
    "FieldGraphNotFoundError",
    "GraphService",
    "GraphSnapshotNotFoundError",
    "JobGraphNotFoundError",
    "SnapshotBuildResult",
    "SnapshotExport",
]
