from __future__ import annotations

from collections.abc import Sequence

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from artifex.models.job import Job, JobVersion
from artifex.models.occupation_field import OccupationField
from artifex.models.skill import Skill


class BulkReviewStatusRepository:
    """Lock reviewable rows for one caller-owned bulk transaction."""

    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def lock_jobs(self) -> list[Job]:
        result = await self._session.scalars(
            select(Job).order_by(Job.job_id).with_for_update()
        )
        return list(result.all())

    async def lock_job_versions(
        self,
        job_ids: Sequence[str],
    ) -> list[JobVersion]:
        if not job_ids:
            return []
        result = await self._session.scalars(
            select(JobVersion)
            .where(JobVersion.job_id.in_(job_ids))
            .order_by(JobVersion.job_id, JobVersion.version)
            .with_for_update()
        )
        return list(result.all())

    async def lock_skills(self) -> list[Skill]:
        result = await self._session.scalars(
            select(Skill).order_by(Skill.skill_id).with_for_update()
        )
        return list(result.all())

    async def lock_fields(self) -> list[OccupationField]:
        result = await self._session.scalars(
            select(OccupationField)
            .order_by(OccupationField.code)
            .with_for_update()
        )
        return list(result.all())

    async def flush(self) -> None:
        await self._session.flush()


__all__ = ["BulkReviewStatusRepository"]
