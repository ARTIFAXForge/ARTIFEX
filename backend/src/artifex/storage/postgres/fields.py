from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from artifex.models.enums import ReviewStatus
from artifex.models.occupation_field import OccupationField


class OccupationFieldRepository:
    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    def add(self, field: OccupationField) -> None:
        self._session.add(field)

    async def flush(self) -> None:
        await self._session.flush()

    async def get(self, code: str) -> OccupationField | None:
        return await self._session.get(OccupationField, code)

    async def get_for_update(self, code: str) -> OccupationField | None:
        return await self._session.scalar(
            select(OccupationField)
            .where(OccupationField.code == code)
            .with_for_update()
        )

    async def list(
        self,
        *,
        page: int,
        page_size: int,
        status: ReviewStatus | None,
    ) -> tuple[list[OccupationField], int]:
        filters = []
        if status is not None:
            filters.append(OccupationField.status == status.value)

        total = await self._session.scalar(
            select(func.count()).select_from(OccupationField).where(*filters)
        )
        result = await self._session.scalars(
            select(OccupationField)
            .where(*filters)
            .order_by(OccupationField.code)
            .offset((page - 1) * page_size)
            .limit(page_size)
        )
        return list(result.all()), int(total or 0)

    async def list_published(self) -> tuple[OccupationField, ...]:
        result = await self._session.scalars(
            select(OccupationField)
            .where(OccupationField.status == ReviewStatus.PUBLISHED.value)
            .order_by(OccupationField.code)
        )
        return tuple(result.all())


__all__ = ["OccupationFieldRepository"]
