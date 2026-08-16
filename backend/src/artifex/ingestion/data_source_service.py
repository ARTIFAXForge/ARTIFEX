from __future__ import annotations

from dataclasses import dataclass
from uuid import uuid4

from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from artifex.models.data_source import (
    DataSource,
    DataSourceStatus,
    SourceType,
    TrustLevel,
)
from artifex.storage.postgres.data_sources import DataSourceRepository


class DataSourceAlreadyExistsError(Exception):
    pass


@dataclass(frozen=True, slots=True)
class CreateDataSourceCommand:
    name: str
    source_type: SourceType
    base_url: str | None
    license: str | None
    trust_level: TrustLevel
    description: str | None


@dataclass(frozen=True, slots=True)
class DataSourceResult:
    source_id: str
    name: str
    source_type: str
    base_url: str | None
    license: str | None
    trust_level: str
    description: str | None
    status: str


@dataclass(frozen=True, slots=True)
class DataSourcePageResult:
    items: list[DataSourceResult]
    page: int
    page_size: int
    total: int
    has_next: bool


class DataSourceService:
    def __init__(
        self,
        repository: DataSourceRepository,
        session: AsyncSession,
    ) -> None:
        self._repository = repository
        self._session = session

    @staticmethod
    def _result(item: DataSource) -> DataSourceResult:
        return DataSourceResult(
            source_id=item.source_id,
            name=item.name,
            source_type=item.source_type,
            base_url=item.base_url,
            license=item.license,
            trust_level=item.trust_level,
            description=item.description,
            status=item.status,
        )

    async def create(self, command: CreateDataSourceCommand) -> DataSourceResult:
        try:
            return await self.create_in_transaction(command)
        except IntegrityError as error:
            await self._session.rollback()
            raise DataSourceAlreadyExistsError from error

    async def create_in_transaction(
        self,
        command: CreateDataSourceCommand,
    ) -> DataSourceResult:
        """Create without owning rollback so a caller can compose one transaction."""

        item = DataSource(
            source_id=f"src_{uuid4().hex}",
            name=command.name,
            source_type=command.source_type.value,
            base_url=command.base_url,
            license=command.license,
            trust_level=command.trust_level.value,
            description=command.description,
            status=DataSourceStatus.ACTIVE.value,
        )
        self._repository.add(item)
        await self._repository.flush()
        return self._result(item)

    async def list(
        self,
        *,
        page: int,
        page_size: int,
        source_type: SourceType | None,
    ) -> DataSourcePageResult:
        items, total = await self._repository.list(
            page=page,
            page_size=page_size,
            source_type=source_type,
        )
        return DataSourcePageResult(
            items=[self._result(item) for item in items],
            page=page,
            page_size=page_size,
            total=total,
            has_next=page * page_size < total,
        )
