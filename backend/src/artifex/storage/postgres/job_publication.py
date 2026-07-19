from __future__ import annotations

from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from artifex.models.enums import ReviewStatus
from artifex.models.job import Job, JobVersion


class JobPublicationRepository:
    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def get_job_for_update(self, job_id: str) -> Job | None:
        return await self._session.scalar(
            select(Job).where(Job.job_id == job_id).with_for_update()
        )

    async def get_version_for_update(
        self,
        *,
        job_id: str,
        version: int,
    ) -> JobVersion | None:
        return await self._session.scalar(
            select(JobVersion)
            .where(
                JobVersion.job_id == job_id,
                JobVersion.version == version,
            )
            .with_for_update()
        )

    async def archive_other_published_versions(
        self,
        *,
        job_id: str,
        published_job_version_id: str,
    ) -> None:
        await self._session.execute(
            update(JobVersion)
            .where(
                JobVersion.job_id == job_id,
                JobVersion.job_version_id != published_job_version_id,
                JobVersion.review_status == ReviewStatus.PUBLISHED.value,
            )
            .values(review_status=ReviewStatus.ARCHIVED.value)
        )

    async def flush(self) -> None:
        await self._session.flush()


__all__ = ["JobPublicationRepository"]
