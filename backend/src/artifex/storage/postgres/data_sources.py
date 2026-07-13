from uuid import uuid4

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from artifex.api.schemas.data_source import CreateDataSourceRequest
from artifex.models.data_source import DataSource, DataSourceStatus, SourceType


class DataSourceRepository:
    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def create(self, payload: CreateDataSourceRequest) -> DataSource:
        data_source = DataSource(
            source_id=f"src_{uuid4().hex}",
            name=payload.name,
            source_type=payload.source_type.value,
            base_url=str(payload.base_url) if payload.base_url is not None else None,
            license=payload.license,
            trust_level=payload.trust_level.value,
            description=payload.description,
            status=DataSourceStatus.ACTIVE.value,
        )
        self._session.add(data_source)
        await self._session.flush()
        return data_source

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
