from __future__ import annotations

import asyncio
from datetime import UTC, datetime
from unittest.mock import AsyncMock, MagicMock

import pytest

from artifex.models.audit import AuditLog
from artifex.models.enums import ReviewStatus
from artifex.models.job import Job, JobVersion
from artifex.models.occupation_field import OccupationField
from artifex.models.skill import Skill
from artifex.ontology.bulk_review_status import (
    BulkReviewStatusIntegrityError,
    BulkReviewStatusService,
    ReviewResource,
    SetBulkReviewStatusCommand,
)


def make_job() -> Job:
    return Job(
        job_id="job_001",
        job_number="JOB-000001",
        normalized_name="机器学习工程师",
        field="artificial_intelligence",
        level="senior",
        status=ReviewStatus.DRAFT.value,
        current_version=2,
        published_version=None,
    )


def make_version(
    version: int,
    status: ReviewStatus,
) -> JobVersion:
    return JobVersion(
        job_version_id=f"jobv_{version:03d}",
        job_id="job_001",
        version=version,
        job_name="机器学习工程师",
        definition="负责机器学习系统研发。",
        confidence=0.9,
        review_status=status.value,
        published_at=(
            datetime(2026, 7, 20, tzinfo=UTC)
            if status is ReviewStatus.PUBLISHED
            else None
        ),
    )


def make_repository(
    *,
    jobs: list[Job] | None = None,
    versions: list[JobVersion] | None = None,
    skills: list[Skill] | None = None,
    fields: list[OccupationField] | None = None,
) -> MagicMock:
    repository = MagicMock()
    repository.lock_jobs = AsyncMock(return_value=jobs or [])
    repository.lock_job_versions = AsyncMock(return_value=versions or [])
    repository.lock_skills = AsyncMock(return_value=skills or [])
    repository.lock_fields = AsyncMock(return_value=fields or [])
    repository.flush = AsyncMock()
    return repository


def make_audit_repository() -> MagicMock:
    repository = MagicMock()
    repository.record_bulk_review_status_change.return_value = AuditLog(
        audit_id="audit_bulk_001",
        actor_type="offline_tool",
        actor_id=None,
        action="review_status.bulk_set",
        resource_type="review_status",
        resource_id="all",
    )
    return repository


def test_bulk_publish_aligns_current_aggregates_and_preserves_invariants() -> None:
    job = make_job()
    current = make_version(2, ReviewStatus.NEEDS_REVIEW)
    historical = make_version(1, ReviewStatus.PUBLISHED)
    canonical_skill = Skill(
        skill_id="skill_python",
        name="Python",
        normalized_name="python",
        category="software_development",
        status=ReviewStatus.DRAFT.value,
    )
    merged_skill = Skill(
        skill_id="skill_py",
        name="Py",
        normalized_name="py",
        category="software_development",
        status=ReviewStatus.ARCHIVED.value,
        merged_into_skill_id="skill_python",
    )
    field = OccupationField(
        code="artificial_intelligence",
        display_name="人工智能",
        status=ReviewStatus.NEEDS_REVIEW.value,
    )
    repository = make_repository(
        jobs=[job],
        versions=[historical, current],
        skills=[canonical_skill, merged_skill],
        fields=[field],
    )
    audit_repository = make_audit_repository()

    result = asyncio.run(
        BulkReviewStatusService(repository, audit_repository).set_status(
            SetBulkReviewStatusCommand(status=ReviewStatus.PUBLISHED)
        )
    )

    assert job.status == ReviewStatus.PUBLISHED.value
    assert job.published_version == 2
    assert current.review_status == ReviewStatus.PUBLISHED.value
    assert current.published_at is not None
    assert current.reviewer is None
    assert historical.review_status == ReviewStatus.ARCHIVED.value
    assert canonical_skill.status == ReviewStatus.PUBLISHED.value
    assert merged_skill.status == ReviewStatus.ARCHIVED.value
    assert field.status == ReviewStatus.PUBLISHED.value
    assert result.jobs_changed == 1
    assert result.current_job_versions_changed == 1
    assert result.historical_job_versions_archived == 1
    assert result.skills_changed == 1
    assert result.merged_skills_preserved == 1
    assert result.fields_changed == 1
    assert result.audit_id == "audit_bulk_001"
    repository.flush.assert_awaited_once_with()
    repository.commit.assert_not_called()
    audit_repository.record_bulk_review_status_change.assert_called_once()


def test_bulk_non_published_status_clears_current_publication_metadata() -> None:
    job = make_job()
    job.status = ReviewStatus.PUBLISHED.value
    job.published_version = 2
    current = make_version(2, ReviewStatus.PUBLISHED)
    repository = make_repository(jobs=[job], versions=[current])

    result = asyncio.run(
        BulkReviewStatusService(
            repository,
            make_audit_repository(),
        ).set_status(
            SetBulkReviewStatusCommand(
                status=ReviewStatus.REJECTED,
                resources=frozenset({ReviewResource.JOBS}),
                review_note="离线质量检查未通过",
            )
        )
    )

    assert job.status == ReviewStatus.REJECTED.value
    assert job.published_version is None
    assert current.review_status == ReviewStatus.REJECTED.value
    assert current.published_at is None
    assert current.reviewer is None
    assert current.review_note == "离线质量检查未通过"
    assert result.jobs_changed == 1
    assert result.skills_total == 0
    repository.lock_skills.assert_not_awaited()
    repository.lock_fields.assert_not_awaited()


def test_bulk_status_aborts_when_a_job_has_no_current_version() -> None:
    repository = make_repository(jobs=[make_job()], versions=[])
    audit_repository = make_audit_repository()

    with pytest.raises(BulkReviewStatusIntegrityError, match="job_001@2"):
        asyncio.run(
            BulkReviewStatusService(
                repository,
                audit_repository,
            ).set_status(
                SetBulkReviewStatusCommand(
                    status=ReviewStatus.APPROVED,
                    resources=frozenset({ReviewResource.JOBS}),
                )
            )
        )

    audit_repository.record_bulk_review_status_change.assert_not_called()
    repository.flush.assert_not_awaited()


@pytest.mark.parametrize(
    ("actor_id", "review_note", "message"),
    [
        (" ", None, "actor_id"),
        (None, " ", "review_note"),
        ("x" * 201, None, "200"),
    ],
)
def test_bulk_status_command_rejects_invalid_optional_audit_metadata(
    actor_id: str | None,
    review_note: str | None,
    message: str,
) -> None:
    with pytest.raises(ValueError, match=message):
        SetBulkReviewStatusCommand(
            status=ReviewStatus.DRAFT,
            actor_id=actor_id,
            review_note=review_note,
        )
