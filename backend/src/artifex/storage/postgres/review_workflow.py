from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from typing import Any

from sqlalchemy import and_, func, literal, or_, select, union_all, update
from sqlalchemy.ext.asyncio import AsyncSession

from artifex.models.enums import ReviewResourceType, ReviewStatus
from artifex.models.job import Job, JobVersion
from artifex.models.occupation_field import OccupationField
from artifex.models.skill import Skill


@dataclass(frozen=True, slots=True)
class ReviewItemRow:
    resource_type: str
    resource_id: str
    title: str
    status: str
    created_at: datetime


class ReviewWorkflowRepository:
    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def list_items(
        self,
        *,
        page: int,
        page_size: int,
        resource_type: ReviewResourceType | None,
        status: ReviewStatus | None,
    ) -> tuple[list[ReviewItemRow], int]:
        statements: list[Any] = []
        status_value = status.value if status is not None else None

        if resource_type in {None, ReviewResourceType.JOB_VERSION}:
            statement = (
                select(
                    literal(ReviewResourceType.JOB_VERSION.value).label(
                        "resource_type"
                    ),
                    JobVersion.job_version_id.label("resource_id"),
                    JobVersion.job_name.label("title"),
                    JobVersion.review_status.label("status"),
                    JobVersion.created_at.label("created_at"),
                )
                .join(Job, Job.job_id == JobVersion.job_id)
                .where(
                    Job.current_extraction_revision_id.is_(None),
                    or_(
                        JobVersion.version == Job.current_version,
                        and_(
                            JobVersion.review_status
                            == ReviewStatus.PUBLISHED.value,
                            JobVersion.version == Job.published_version,
                        ),
                    )
                )
            )
            if status_value is not None:
                statement = statement.where(
                    JobVersion.review_status == status_value
                )
            statements.append(statement)

        if resource_type in {None, ReviewResourceType.SKILL}:
            statement = select(
                literal(ReviewResourceType.SKILL.value).label(
                    "resource_type"
                ),
                Skill.skill_id.label("resource_id"),
                Skill.name.label("title"),
                Skill.status.label("status"),
                Skill.created_at.label("created_at"),
            )
            if status_value is not None:
                statement = statement.where(Skill.status == status_value)
            statements.append(statement)

        if resource_type in {None, ReviewResourceType.OCCUPATION_FIELD}:
            statement = select(
                literal(ReviewResourceType.OCCUPATION_FIELD.value).label(
                    "resource_type"
                ),
                OccupationField.code.label("resource_id"),
                OccupationField.display_name.label("title"),
                OccupationField.status.label("status"),
                OccupationField.created_at.label("created_at"),
            )
            if status_value is not None:
                statement = statement.where(
                    OccupationField.status == status_value
                )
            statements.append(statement)

        combined = (
            union_all(*statements).subquery()
            if len(statements) > 1
            else statements[0].subquery()
        )
        total = await self._session.scalar(
            select(func.count()).select_from(combined)
        )
        rows = (
            await self._session.execute(
                select(
                    combined.c.resource_type,
                    combined.c.resource_id,
                    combined.c.title,
                    combined.c.status,
                    combined.c.created_at,
                )
                .order_by(
                    combined.c.created_at.desc(),
                    combined.c.resource_type,
                    combined.c.resource_id,
                )
                .offset((page - 1) * page_size)
                .limit(page_size)
            )
        ).mappings()
        return (
            [
                ReviewItemRow(
                    resource_type=str(row["resource_type"]),
                    resource_id=str(row["resource_id"]),
                    title=str(row["title"]),
                    status=str(row["status"]),
                    created_at=row["created_at"],
                )
                for row in rows.all()
            ],
            int(total or 0),
        )

    async def get_job_version_for_update(
        self,
        job_version_id: str,
    ) -> tuple[JobVersion, Job] | None:
        row = (
            await self._session.execute(
                select(JobVersion, Job)
                .join(Job, Job.job_id == JobVersion.job_id)
                .where(
                    JobVersion.job_version_id == job_version_id,
                    Job.current_extraction_revision_id.is_(None),
                )
                .with_for_update()
            )
        ).one_or_none()
        if row is None:
            return None
        version, job = row
        return version, job

    async def get_skill_for_update(self, skill_id: str) -> Skill | None:
        return await self._session.scalar(
            select(Skill).where(Skill.skill_id == skill_id).with_for_update()
        )

    async def get_field_for_update(
        self,
        code: str,
    ) -> OccupationField | None:
        return await self._session.scalar(
            select(OccupationField)
            .where(OccupationField.code == code)
            .with_for_update()
        )

    async def archive_other_published_job_versions(
        self,
        *,
        job_id: str,
        published_job_version_id: str,
    ) -> tuple[str, ...]:
        result = await self._session.scalars(
            update(JobVersion)
            .where(
                JobVersion.job_id == job_id,
                JobVersion.job_version_id != published_job_version_id,
                JobVersion.review_status == ReviewStatus.PUBLISHED.value,
            )
            .values(review_status=ReviewStatus.ARCHIVED.value)
            .returning(JobVersion.job_version_id)
        )
        return tuple(result.all())

    async def flush(self) -> None:
        await self._session.flush()


__all__ = ["ReviewItemRow", "ReviewWorkflowRepository"]
