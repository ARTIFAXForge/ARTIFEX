from __future__ import annotations

from collections import Counter
from dataclasses import dataclass
from datetime import UTC, datetime
from enum import StrEnum

from artifex.models.enums import ReviewStatus
from artifex.models.job import JobVersion
from artifex.storage.postgres.audit import AuditLogRepository
from artifex.storage.postgres.bulk_review_status import (
    BulkReviewStatusRepository,
)


class ReviewResource(StrEnum):
    JOBS = "jobs"
    SKILLS = "skills"
    FIELDS = "fields"


ALL_REVIEW_RESOURCES = frozenset(ReviewResource)


class BulkReviewStatusIntegrityError(RuntimeError):
    pass


@dataclass(frozen=True, slots=True)
class SetBulkReviewStatusCommand:
    status: ReviewStatus
    resources: frozenset[ReviewResource] = ALL_REVIEW_RESOURCES
    actor_id: str | None = None
    review_note: str | None = None

    def __post_init__(self) -> None:
        if not self.resources:
            raise ValueError("至少需要选择一种审核资源")
        if self.actor_id is not None and not self.actor_id.strip():
            raise ValueError("actor_id 不能为空白字符串")
        if self.actor_id is not None and len(self.actor_id) > 200:
            raise ValueError("actor_id 不能超过 200 个字符")
        if self.review_note is not None and not self.review_note.strip():
            raise ValueError("review_note 不能为空白字符串")


@dataclass(frozen=True, slots=True)
class BulkReviewStatusResult:
    status: ReviewStatus
    resources: tuple[ReviewResource, ...]
    jobs_total: int
    jobs_changed: int
    current_job_versions_changed: int
    historical_job_versions_archived: int
    skills_total: int
    skills_changed: int
    merged_skills_preserved: int
    fields_total: int
    fields_changed: int
    audit_id: str


class BulkReviewStatusService:
    """Force review aggregates to one status while preserving DB invariants."""

    def __init__(
        self,
        repository: BulkReviewStatusRepository,
        audit_repository: AuditLogRepository,
    ) -> None:
        self._repository = repository
        self._audit_repository = audit_repository

    async def set_status(
        self,
        command: SetBulkReviewStatusCommand,
    ) -> BulkReviewStatusResult:
        target = command.status.value
        changed_at = datetime.now(UTC)
        resources = tuple(sorted(command.resources, key=lambda item: item.value))

        before_status_counts: dict[str, dict[str, int]] = {}
        jobs_total = 0
        jobs_changed = 0
        current_job_versions_changed = 0
        historical_job_versions_archived = 0
        skills_total = 0
        skills_changed = 0
        merged_skills_preserved = 0
        fields_total = 0
        fields_changed = 0

        if ReviewResource.JOBS in command.resources:
            jobs = await self._repository.lock_jobs()
            versions = await self._repository.lock_job_versions(
                [job.job_id for job in jobs]
            )
            version_by_key = {
                (version.job_id, version.version): version for version in versions
            }
            missing_current_versions = [
                f"{job.job_id}@{job.current_version}"
                for job in jobs
                if (job.job_id, job.current_version) not in version_by_key
            ]
            if missing_current_versions:
                missing = ", ".join(missing_current_versions)
                raise BulkReviewStatusIntegrityError(
                    f"岗位缺少当前版本，批量修改已中止: {missing}"
                )

            before_status_counts[ReviewResource.JOBS.value] = dict(
                sorted(Counter(job.status for job in jobs).items())
            )
            before_status_counts["current_job_versions"] = dict(
                sorted(
                    Counter(
                        version_by_key[(job.job_id, job.current_version)].review_status
                        for job in jobs
                    ).items()
                )
            )
            jobs_total = len(jobs)

            current_version_ids = {
                version_by_key[(job.job_id, job.current_version)].job_version_id
                for job in jobs
            }
            for version in versions:
                if (
                    version.job_version_id not in current_version_ids
                    and version.review_status == ReviewStatus.PUBLISHED.value
                ):
                    version.review_status = ReviewStatus.ARCHIVED.value
                    historical_job_versions_archived += 1

            for job in jobs:
                current_version = version_by_key[
                    (job.job_id, job.current_version)
                ]
                version_changed = self._set_current_job_version_status(
                    current_version,
                    command=command,
                    changed_at=changed_at,
                )
                desired_published_version = (
                    current_version.version
                    if command.status is ReviewStatus.PUBLISHED
                    else None
                )
                job_changed = version_changed
                if job.status != target:
                    job.status = target
                    job_changed = True
                if job.published_version != desired_published_version:
                    job.published_version = desired_published_version
                    job_changed = True
                if job_changed:
                    job.updated_at = changed_at
                    jobs_changed += 1
                if version_changed:
                    current_job_versions_changed += 1

        if ReviewResource.SKILLS in command.resources:
            skills = await self._repository.lock_skills()
            before_status_counts[ReviewResource.SKILLS.value] = dict(
                sorted(Counter(skill.status for skill in skills).items())
            )
            skills_total = len(skills)
            for skill in skills:
                if skill.merged_into_skill_id is not None:
                    merged_skills_preserved += 1
                    continue
                if skill.status == target:
                    continue
                skill.status = target
                skill.updated_at = changed_at
                skills_changed += 1

        if ReviewResource.FIELDS in command.resources:
            fields = await self._repository.lock_fields()
            before_status_counts[ReviewResource.FIELDS.value] = dict(
                sorted(Counter(field.status for field in fields).items())
            )
            fields_total = len(fields)
            for field in fields:
                if field.status == target:
                    continue
                field.status = target
                field.updated_at = changed_at
                fields_changed += 1

        audit_log = self._audit_repository.record_bulk_review_status_change(
            target_status=target,
            resources=[resource.value for resource in resources],
            actor_id=command.actor_id,
            before_status_counts=before_status_counts,
            result_counts={
                "jobs_total": jobs_total,
                "jobs_changed": jobs_changed,
                "current_job_versions_changed": current_job_versions_changed,
                "historical_job_versions_archived": (
                    historical_job_versions_archived
                ),
                "skills_total": skills_total,
                "skills_changed": skills_changed,
                "merged_skills_preserved": merged_skills_preserved,
                "fields_total": fields_total,
                "fields_changed": fields_changed,
            },
        )
        await self._repository.flush()

        return BulkReviewStatusResult(
            status=command.status,
            resources=resources,
            jobs_total=jobs_total,
            jobs_changed=jobs_changed,
            current_job_versions_changed=current_job_versions_changed,
            historical_job_versions_archived=historical_job_versions_archived,
            skills_total=skills_total,
            skills_changed=skills_changed,
            merged_skills_preserved=merged_skills_preserved,
            fields_total=fields_total,
            fields_changed=fields_changed,
            audit_id=audit_log.audit_id,
        )

    @staticmethod
    def _set_current_job_version_status(
        version: JobVersion,
        *,
        command: SetBulkReviewStatusCommand,
        changed_at: datetime,
    ) -> bool:
        target = command.status.value
        changed = False
        status_changed = version.review_status != target
        if status_changed:
            version.review_status = target
            version.reviewer = command.actor_id
            version.review_note = command.review_note
            changed = True

        if command.status is ReviewStatus.PUBLISHED:
            if version.published_at is None:
                version.published_at = changed_at
                changed = True
        elif version.published_at is not None:
            version.published_at = None
            changed = True

        return changed


__all__ = [
    "ALL_REVIEW_RESOURCES",
    "BulkReviewStatusIntegrityError",
    "BulkReviewStatusResult",
    "BulkReviewStatusService",
    "ReviewResource",
    "SetBulkReviewStatusCommand",
]
