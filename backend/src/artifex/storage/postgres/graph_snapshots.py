from sqlalchemy.ext.asyncio import AsyncSession

from artifex.models.graph_snapshot import GraphSnapshot


class GraphSnapshotRepository:
    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    def add(self, snapshot: GraphSnapshot) -> None:
        self._session.add(snapshot)

    async def flush(self) -> None:
        await self._session.flush()

    async def get(self, snapshot_id: str) -> GraphSnapshot | None:
        return await self._session.get(GraphSnapshot, snapshot_id)


__all__ = ["GraphSnapshotRepository"]
