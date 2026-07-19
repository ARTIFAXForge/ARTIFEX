from __future__ import annotations

from dataclasses import dataclass

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from artifex.models.enums import JobField, JobLevel, ReviewStatus
from artifex.models.job import Job, JobVersion


@dataclass(frozen=True, slots=True)
class JobSummaryRow:
    job_id: str
    job_name: str
    normalized_name: str
    field: str
    level: str
    status: str
    confidence: float
    updated_at: object | None


class JobRepository:
    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def list(
        self,
        *,
        page: int,
        page_size: int,
        keyword: str | None = None,
        field: JobField | None = None,
        level: JobLevel | None = None,
        status: ReviewStatus | None = None,
    ) -> tuple[list[JobSummaryRow], int]:
        filters = []
        if keyword:
            filters.append(
                JobVersion.job_name.ilike(f"%{keyword}%")
            )
        if field is not None:
            filters.append(Job.field == field.value)
        if level is not None:
            filters.append(Job.level == level.value)
        if status is not None:
            filters.append(Job.status == status.value)

        version_join = JobVersion.job_id == Job.job_id
        version_filter = JobVersion.version == Job.current_version

        stmt_base = (
            select(Job, JobVersion)
            .join(JobVersion, version_join)
            .where(version_filter, *filters)
        )

        total = await self._session.scalar(
            select(func.count()).select_from(stmt_base.subquery())
        )

        result = await self._session.execute(
            stmt_base
            .order_by(Job.updated_at.desc(), Job.job_id.desc())
            .offset((page - 1) * page_size)
            .limit(page_size)
        )

        rows: list[JobSummaryRow] = []
        for job, version in result.all():
            rows.append(
                JobSummaryRow(
                    job_id=job.job_id,
                    job_name=version.job_name,
                    normalized_name=job.normalized_name,
                    field=job.field,
                    level=job.level,
                    status=job.status,
                    confidence=float(version.confidence),
                    updated_at=job.updated_at,
                )
            )

        return rows, int(total or 0)

    async def get_by_id(self, job_id: str) -> Job | None:
        return await self._session.scalar(
            select(Job).where(Job.job_id == job_id)
        )

    async def get_current_version(self, job_id: str) -> JobVersion | None:
        return await self._session.scalar(
            select(JobVersion)
            .join(Job, Job.job_id == JobVersion.job_id)
            .where(
                Job.job_id == job_id,
                JobVersion.version == Job.current_version,
            )
        )

    def add_job(self, job: Job) -> None:
        self._session.add(job)

    def add_version(self, version: JobVersion) -> None:
        self._session.add(version)

    async def flush(self) -> None:
        await self._session.flush()


__all__ = ["JobRepository", "JobSummaryRow"]
