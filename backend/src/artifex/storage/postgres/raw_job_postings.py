from __future__ import annotations

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from artifex.models.import_task import TaskStatus
from artifex.models.raw_job_posting import RawJobPosting


class RawJobPostingRepository:
    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    def add(self, raw_posting: RawJobPosting) -> None:
        self._session.add(raw_posting)

    def add_all(self, raw_postings: list[RawJobPosting]) -> None:
        self._session.add_all(raw_postings)

    async def flush(self) -> None:
        await self._session.flush()

    async def get(self, raw_posting_id: str) -> RawJobPosting | None:
        return await self._session.get(RawJobPosting, raw_posting_id)

    async def get_by_source_external_id(
        self,
        *,
        source_id: str,
        external_id: str,
    ) -> RawJobPosting | None:
        return await self._session.scalar(
            select(RawJobPosting).where(
                RawJobPosting.source_id == source_id,
                RawJobPosting.external_id == external_id,
            )
        )

    async def existing_external_ids(
        self,
        *,
        source_id: str,
        external_ids: list[str],
    ) -> set[str]:
        if not external_ids:
            return set()

        result = await self._session.scalars(
            select(RawJobPosting.external_id).where(
                RawJobPosting.source_id == source_id,
                RawJobPosting.external_id.in_(external_ids),
            )
        )
        return set(result.all())

    async def update_processing_status(
        self,
        *,
        raw_posting_id: str,
        status: TaskStatus,
    ) -> RawJobPosting:
        raw_posting = await self.get(raw_posting_id)
        if raw_posting is None:
            raise LookupError("raw job posting does not exist")

        if not isinstance(status, TaskStatus):
            raise TypeError("status must be a TaskStatus")

        raw_posting.processing_status = status.value
        await self._session.flush()
        return raw_posting

    async def list(
        self,
        *,
        page: int,
        page_size: int,
        source_id: str | None = None,
        processing_status: TaskStatus | str | None = None,
    ) -> tuple[list[RawJobPosting], int]:
        filters = []
        if source_id is not None:
            filters.append(RawJobPosting.source_id == source_id)
        if processing_status is not None:
            status_value = (
                processing_status.value
                if isinstance(processing_status, TaskStatus)
                else processing_status
            )
            filters.append(RawJobPosting.processing_status == status_value)

        total = await self._session.scalar(
            select(func.count()).select_from(RawJobPosting).where(*filters)
        )
        result = await self._session.scalars(
            select(RawJobPosting)
            .where(*filters)
            .order_by(
                RawJobPosting.collected_at.desc(),
                RawJobPosting.raw_posting_id.desc(),
            )
            .offset((page - 1) * page_size)
            .limit(page_size)
        )
        return list(result.all()), int(total or 0)


__all__ = ["RawJobPostingRepository"]
