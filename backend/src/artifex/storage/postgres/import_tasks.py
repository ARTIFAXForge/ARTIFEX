from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from artifex.models.data_source import DataSource
from artifex.models.import_task import (
    CleanedJobPosting,
    ImportTask,
    ImportTaskItem,
    RawJobPosting,
)


class ImportTaskRepository:
    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def source_exists(self, source_id: str) -> bool:
        return await self._session.get(DataSource, source_id) is not None

    async def existing_external_ids(
        self,
        source_id: str,
        external_ids: list[str],
    ) -> set[str]:
        result = await self._session.scalars(
            select(RawJobPosting.external_id).where(
                RawJobPosting.source_id == source_id,
                RawJobPosting.external_id.in_(external_ids),
            )
        )
        return set(result.all())

    def add_task(self, task: ImportTask) -> None:
        self._session.add(task)

    def add_raw_postings(self, raw_postings: list[RawJobPosting]) -> None:
        self._session.add_all(raw_postings)

    def add_cleaned_postings(self, cleaned_postings: list[CleanedJobPosting]) -> None:
        self._session.add_all(cleaned_postings)

    def add_task_items(self, task_items: list[ImportTaskItem]) -> None:
        self._session.add_all(task_items)

    async def flush(self) -> None:
        await self._session.flush()

    async def get(self, task_id: str) -> ImportTask | None:
        return await self._session.get(ImportTask, task_id)

    async def list(
        self,
        *,
        page: int,
        page_size: int,
        status: str | None,
        source_id: str | None,
    ) -> tuple[list[ImportTask], int]:
        filters = []
        if status is not None:
            filters.append(ImportTask.status == status)
        if source_id is not None:
            filters.append(ImportTask.source_id == source_id)

        total = await self._session.scalar(
            select(func.count()).select_from(ImportTask).where(*filters)
        )
        result = await self._session.scalars(
            select(ImportTask)
            .where(*filters)
            .order_by(ImportTask.created_at.desc(), ImportTask.task_id.desc())
            .offset((page - 1) * page_size)
            .limit(page_size)
        )
        return list(result.all()), int(total or 0)
