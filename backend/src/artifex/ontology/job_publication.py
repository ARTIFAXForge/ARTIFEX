from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, datetime

from artifex.models.enums import ReviewStatus
from artifex.storage.postgres.job_publication import JobPublicationRepository
from artifex.storage.postgres.outbox import OutboxRepository


class JobNotFoundError(LookupError):
    pass


class JobVersionNotFoundError(LookupError):
    pass


class JobPublicationConflictError(ValueError):
    pass


@dataclass(frozen=True, slots=True)
class PublishJobCommand:
    job_id: str
    version: int
    reviewer: str
    review_note: str | None


@dataclass(frozen=True, slots=True)
class PublishJobResult:
    job_id: str
    status: str
    published_version: int


class JobPublicationService:
    """Publish a PostgreSQL job version and enqueue its graph projection atomically."""

    def __init__(
        self,
        repository: JobPublicationRepository,
        outbox_repository: OutboxRepository,
    ) -> None:
        self._repository = repository
        self._outbox_repository = outbox_repository

    async def publish(self, command: PublishJobCommand) -> PublishJobResult:
        job = await self._repository.get_job_for_update(command.job_id)
        if job is None:
            raise JobNotFoundError(command.job_id)
        version = await self._repository.get_version_for_update(
            job_id=command.job_id,
            version=command.version,
        )
        if version is None:
            raise JobVersionNotFoundError(
                f"{command.job_id}@{command.version}"
            )
        if command.version != job.current_version:
            raise JobPublicationConflictError(
                "只能发布岗位当前的最新版本"
            )
        if version.review_status == ReviewStatus.PUBLISHED.value:
            return PublishJobResult(
                job_id=job.job_id,
                status=ReviewStatus.PUBLISHED.value,
                published_version=version.version,
            )
        if version.review_status in {
            ReviewStatus.ARCHIVED.value,
            ReviewStatus.REJECTED.value,
        }:
            raise JobPublicationConflictError(
                f"状态为 {version.review_status!r} 的岗位版本不能发布"
            )

        published_at = datetime.now(UTC)
        await self._repository.archive_other_published_versions(
            job_id=job.job_id,
            published_job_version_id=version.job_version_id,
        )
        version.review_status = ReviewStatus.PUBLISHED.value
        version.reviewer = command.reviewer
        version.review_note = command.review_note
        version.published_at = published_at
        job.status = ReviewStatus.PUBLISHED.value
        job.updated_at = published_at
        self._outbox_repository.enqueue_job_published(version.job_version_id)
        await self._repository.flush()

        return PublishJobResult(
            job_id=job.job_id,
            status=job.status,
            published_version=version.version,
        )


__all__ = [
    "JobNotFoundError",
    "JobPublicationConflictError",
    "JobPublicationService",
    "JobVersionNotFoundError",
    "PublishJobCommand",
    "PublishJobResult",
]
