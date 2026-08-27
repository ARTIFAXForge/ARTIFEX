from sqlalchemy import case, func, literal, or_, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import aliased

from artifex.models.enums import ReviewStatus
from artifex.models.occupation_field import OccupationField
from artifex.storage.postgres.workspace_scope import SKIP_WORKSPACE_SCOPE


class OccupationFieldRepository:
    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    def add(self, field: OccupationField) -> None:
        self._session.add(field)

    async def flush(self) -> None:
        await self._session.flush()

    async def get(self, code: str) -> OccupationField | None:
        return await self._session.scalar(
            select(OccupationField).where(OccupationField.code == code)
        )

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
        keyword: str | None = None,
    ) -> tuple[list[OccupationField], int]:
        filters = []
        if status is not None:
            filters.append(OccupationField.status == status.value)
        if keyword is not None:
            pattern = f"%{keyword}%"
            filters.append(
                or_(
                    OccupationField.code.ilike(pattern),
                    OccupationField.display_name.ilike(pattern),
                )
            )

        total = await self._session.scalar(
            select(func.count()).select_from(OccupationField).where(*filters)
        )
        result = await self._session.scalars(
            select(OccupationField)
            .where(*filters)
            .order_by(
                case(
                    (
                        OccupationField.status
                        == ReviewStatus.ARCHIVED.value,
                        1,
                    ),
                    else_=0,
                ),
                OccupationField.code,
            )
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

    async def clone_published_catalog(
        self,
        *,
        source_workspace_id: str,
        target_workspace_id: str,
    ) -> int:
        """Clone the published catalog for a newly created workspace."""

        source_field = aliased(OccupationField, name="source_field")
        statement = (
            insert(OccupationField)
            .from_select(
                [
                    OccupationField.workspace_id,
                    OccupationField.code,
                    OccupationField.display_name,
                    OccupationField.description,
                    OccupationField.status,
                ],
                select(
                    literal(target_workspace_id),
                    source_field.code,
                    source_field.display_name,
                    source_field.description,
                    source_field.status,
                ).where(
                    source_field.workspace_id == source_workspace_id,
                    source_field.status == ReviewStatus.PUBLISHED.value,
                ),
            )
            .on_conflict_do_nothing(
                index_elements=[
                    OccupationField.workspace_id,
                    OccupationField.code,
                ]
            )
            .returning(OccupationField.code)
            .execution_options(**{SKIP_WORKSPACE_SCOPE: True})
        )
        result = await self._session.scalars(statement)
        return len(tuple(result))


__all__ = ["OccupationFieldRepository"]
