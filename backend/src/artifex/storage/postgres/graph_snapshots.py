from __future__ import annotations

from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from artifex.models.graph_snapshot import GraphSnapshot


class GraphSnapshotNotFoundError(LookupError):
    pass


class GraphSnapshotRepository:
    """Persist and retrieve graph snapshots in PostgreSQL."""

    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def create(
        self,
        snapshot: GraphSnapshot,
    ) -> GraphSnapshot:
        self._session.add(snapshot)
        await self._session.flush()
        return snapshot

    async def get(self, snapshot_id: str) -> GraphSnapshot:
        result = await self._session.execute(
            select(GraphSnapshot).where(
                GraphSnapshot.snapshot_id == snapshot_id
            )
        )
        snapshot = result.scalar_one_or_none()
        if snapshot is None:
            raise GraphSnapshotNotFoundError(f"图谱快照不存在: {snapshot_id}")
        return snapshot


__all__ = [
    "GraphSnapshotNotFoundError",
    "GraphSnapshotRepository",
]
