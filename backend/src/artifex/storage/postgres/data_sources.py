from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from artifex.models.data_source import DataSource, SourceType


class DataSourceRepository:
    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    def add(self, data_source: DataSource) -> None:
        self._session.add(data_source)

    async def flush(self) -> None:
        await self._session.flush()

    async def list(
        self,
        *,
        page: int,
        page_size: int,
        source_type: SourceType | None = None,
    ) -> tuple[list[DataSource], int]:
        filters = []
        if source_type is not None:
            filters.append(DataSource.source_type == source_type.value)

        total = await self._session.scalar(
            select(func.count()).select_from(DataSource).where(*filters)
        )
        result = await self._session.scalars(
            select(DataSource)
            .where(*filters)
            .order_by(DataSource.created_at.desc(), DataSource.source_id.desc())
            .offset((page - 1) * page_size)
            .limit(page_size)
        )
        return list(result.all()), int(total or 0)
