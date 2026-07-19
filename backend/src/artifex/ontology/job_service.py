from __future__ import annotations

import re
from dataclasses import dataclass
from uuid import uuid4

from sqlalchemy.ext.asyncio import AsyncSession

from artifex.models.enums import JobField, JobLevel, ReviewStatus
from artifex.models.job import Job, JobVersion
from artifex.storage.postgres.jobs import JobRepository, JobSummaryRow


@dataclass(frozen=True, slots=True)
class JobSummaryResult:
    job_id: str
    job_name: str
    normalized_name: str
    field: str
    level: str
    status: str
    confidence: float
    updated_at: object | None


@dataclass(frozen=True, slots=True)
class JobPageResult:
    items: list[JobSummaryResult]
    page: int
    page_size: int
    total: int
    has_next: bool


@dataclass(frozen=True, slots=True)
class JobDetailResult:
    job_id: str
    job_name: str
    normalized_name: str
    field: str
    level: str
    status: str
    version: int
    definition: str
    confidence: float
    review_status: str
    change_reason: str | None
    core_responsibilities: list[str] | None
    application_scenarios: list[str] | None
    required_skills: list[dict]
    preferred_skills: list[dict]
    created_at: object
    updated_at: object


@dataclass(frozen=True, slots=True)
class JobMutationResult:
    job_id: str
    status: str
    version: int
    change_log_id: str


class JobNotFoundError(LookupError):
    pass


class JobConflictError(ValueError):
    pass


class JobService:
    def __init__(
        self,
        repository: JobRepository,
        session: AsyncSession,
    ) -> None:
        self._repository = repository
        self._session = session

    @staticmethod
    def _summary_result(row: JobSummaryRow) -> JobSummaryResult:
        return JobSummaryResult(
            job_id=row.job_id,
            job_name=row.job_name,
            normalized_name=row.normalized_name,
            field=row.field,
            level=row.level,
            status=row.status,
            confidence=row.confidence,
            updated_at=row.updated_at,
        )

    async def list(
        self,
        *,
        page: int,
        page_size: int,
        keyword: str | None = None,
        field: JobField | None = None,
        level: JobLevel | None = None,
        status: ReviewStatus | None = None,
    ) -> JobPageResult:
        rows, total = await self._repository.list(
            page=page,
            page_size=page_size,
            keyword=keyword,
            field=field,
            level=level,
            status=status,
        )
        return JobPageResult(
            items=[self._summary_result(row) for row in rows],
            page=page,
            page_size=page_size,
            total=total,
            has_next=page * page_size < total,
        )

    async def get_detail(self, job_id: str) -> JobDetailResult:
        job = await self._repository.get_by_id(job_id)
        if job is None:
            raise JobNotFoundError(job_id)

        version = await self._repository.get_current_version(job_id)
        if version is None:
            raise JobNotFoundError(job_id)

        return JobDetailResult(
            job_id=job.job_id,
            job_name=version.job_name,
            normalized_name=job.normalized_name,
            field=job.field,
            level=job.level,
            status=job.status,
            version=version.version,
            definition=version.definition,
            confidence=float(version.confidence),
            review_status=version.review_status,
            change_reason=version.change_reason,
            core_responsibilities=None,
            application_scenarios=None,
            required_skills=[],
            preferred_skills=[],
            created_at=job.created_at,
            updated_at=job.updated_at,
        )

    async def create_draft(
        self,
        *,
        job_name: str,
        field: JobField,
        level: JobLevel | None = None,
        definition: str,
        required_skills: list[dict],
        preferred_skills: list[dict],
        core_responsibilities: list[str],
        application_scenarios: list[str],
    ) -> JobMutationResult:
        normalized_name = self._normalize_name(job_name)
        job_id = f"job_{normalized_name}_{uuid4().hex[:8]}"
        change_log_id = f"cl_{uuid4().hex}"
        level_value = level.value if level is not None else JobLevel.INTERMEDIATE.value

        job = Job(
            job_id=job_id,
            normalized_name=normalized_name,
            field=field.value,
            level=level_value,
            status=ReviewStatus.DRAFT.value,
            current_version=1,
        )

        version = JobVersion(
            job_version_id=f"jv_{uuid4().hex}",
            job_id=job_id,
            version=1,
            job_name=job_name,
            definition=definition,
            confidence=1.0,
            review_status=ReviewStatus.DRAFT.value,
            change_reason="初始创建",
        )

        self._repository.add_job(job)
        self._repository.add_version(version)
        await self._repository.flush()

        return JobMutationResult(
            job_id=job.job_id,
            status=job.status,
            version=1,
            change_log_id=change_log_id,
        )

    async def update_job(
        self,
        *,
        job_id: str,
        definition: str | None = None,
        change_reason: str,
        required_skills: list[dict] | None = None,
        preferred_skills: list[dict] | None = None,
        core_responsibilities: list[str] | None = None,
        application_scenarios: list[str] | None = None,
    ) -> JobMutationResult:
        job = await self._repository.get_by_id(job_id)
        if job is None:
            raise JobNotFoundError(job_id)

        if job.status not in {
            ReviewStatus.DRAFT.value,
            ReviewStatus.NEEDS_REVIEW.value,
            ReviewStatus.REJECTED.value,
        }:
            raise JobConflictError(
                f"状态为 {job.status!r} 的岗位不能编辑"
            )

        current_version = await self._repository.get_current_version(job_id)
        if current_version is None:
            raise JobNotFoundError(job_id)

        change_log_id = f"cl_{uuid4().hex}"
        new_version_num = job.current_version + 1
        new_version = JobVersion(
            job_version_id=f"jv_{uuid4().hex}",
            job_id=job_id,
            version=new_version_num,
            job_name=current_version.job_name,
            definition=definition if definition is not None else current_version.definition,
            confidence=float(current_version.confidence),
            review_status=ReviewStatus.DRAFT.value,
            change_reason=change_reason,
        )

        job.current_version = new_version_num
        job.status = ReviewStatus.DRAFT.value

        self._repository.add_version(new_version)
        await self._repository.flush()

        return JobMutationResult(
            job_id=job.job_id,
            status=job.status,
            version=new_version_num,
            change_log_id=change_log_id,
        )

    @staticmethod
    def _normalize_name(name: str) -> str:
        result = name.lower().strip()
        result = re.sub(r"[^\w\s]", "", result)
        result = re.sub(r"\s+", "_", result)
        return result


__all__ = [
    "JobConflictError",
    "JobDetailResult",
    "JobMutationResult",
    "JobNotFoundError",
    "JobPageResult",
    "JobService",
    "JobSummaryResult",
]
