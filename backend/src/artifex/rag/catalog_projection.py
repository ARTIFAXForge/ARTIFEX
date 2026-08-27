"""Authoritative PostgreSQL snapshots for domain catalog vector projections."""

from __future__ import annotations

from dataclasses import dataclass
from hashlib import sha256

from sqlalchemy import select
from sqlalchemy.orm import selectinload

from artifex.models.enums import ReviewStatus
from artifex.models.job import Job, JobVersion, JobVersionSkill
from artifex.models.skill import Skill
from artifex.storage.postgres import AsyncSessionFactory
from artifex.storage.postgres.workspace_scope import set_workspace_scope
from artifex.storage.qdrant.catalog import (
    CatalogCorpus,
    CatalogDocument,
    CatalogSemanticIndex,
)


_ACTIVE_SKILL_STATUSES = (
    ReviewStatus.DRAFT.value,
    ReviewStatus.NEEDS_REVIEW.value,
    ReviewStatus.PUBLISHED.value,
    ReviewStatus.APPROVED.value,
)


@dataclass(frozen=True, slots=True)
class CatalogProjectionReport:
    workspace_id: str
    jobs_upserted: int
    jobs_skipped: int
    jobs_deleted: int
    skills_upserted: int
    skills_skipped: int
    skills_deleted: int


class CatalogProjectionBuilder:
    """Load immutable DTOs in short sessions, then perform external projection."""

    def __init__(
        self,
        session_factory: AsyncSessionFactory,
        index: CatalogSemanticIndex,
    ) -> None:
        self._session_factory = session_factory
        self._index = index

    async def project_workspace(
        self,
        *,
        workspace_id: str,
    ) -> CatalogProjectionReport:
        """Backfill current catalog snapshots, then remove stale projections."""

        jobs = await self._load_jobs(workspace_id=workspace_id)
        skills = await self._load_skills(workspace_id=workspace_id, skill_ids=None)
        cached_jobs = await self._index.get_vectors(jobs)
        cached_skills = await self._index.get_vectors(skills)
        pending_jobs = tuple(
            item for item in jobs if item.document_id not in cached_jobs
        )
        pending_skills = tuple(
            item for item in skills if item.document_id not in cached_skills
        )
        if pending_jobs:
            await self._index.upsert(pending_jobs)
        if pending_skills:
            await self._index.upsert(pending_skills)
        jobs_deleted = await self._index.delete_stale(
            corpus=CatalogCorpus.JOB,
            workspace_id=workspace_id,
            active_document_ids=tuple(item.document_id for item in jobs),
        )
        skills_deleted = await self._index.delete_stale(
            corpus=CatalogCorpus.SKILL,
            workspace_id=workspace_id,
            active_document_ids=tuple(item.document_id for item in skills),
        )
        return CatalogProjectionReport(
            workspace_id=workspace_id,
            jobs_upserted=len(pending_jobs),
            jobs_skipped=len(cached_jobs),
            jobs_deleted=jobs_deleted,
            skills_upserted=len(pending_skills),
            skills_skipped=len(cached_skills),
            skills_deleted=skills_deleted,
        )

    async def project_job(
        self,
        *,
        workspace_id: str,
        job_id: str,
        expected_version_id: str | None = None,
    ) -> bool:
        document = await self._load_job(
            workspace_id=workspace_id,
            job_id=job_id,
            expected_version_id=expected_version_id,
        )
        if document is None:
            await self._index.delete(
                corpus=CatalogCorpus.JOB,
                workspace_id=workspace_id,
                document_ids=(job_id,),
            )
            return False
        await self._index.upsert((document,))
        return True

    async def project_skills(
        self,
        *,
        workspace_id: str,
        skill_ids: tuple[str, ...],
    ) -> tuple[int, int]:
        normalized = tuple(dict.fromkeys(value for value in skill_ids if value))
        if not normalized:
            return 0, 0
        documents = await self._load_skills(
            workspace_id=workspace_id,
            skill_ids=normalized,
        )
        if documents:
            await self._index.upsert(documents)
        active_ids = {document.document_id for document in documents}
        deleted = tuple(value for value in normalized if value not in active_ids)
        if deleted:
            await self._index.delete(
                corpus=CatalogCorpus.SKILL,
                workspace_id=workspace_id,
                document_ids=deleted,
            )
        return len(documents), len(deleted)

    async def _load_job(
        self,
        *,
        workspace_id: str,
        job_id: str,
        expected_version_id: str | None,
    ) -> CatalogDocument | None:
        documents = await self._load_jobs(
            workspace_id=workspace_id,
            job_ids=(job_id,),
            expected_version_id=expected_version_id,
        )
        return documents[0] if documents else None

    async def _load_jobs(
        self,
        *,
        workspace_id: str,
        job_ids: tuple[str, ...] | None = None,
        expected_version_id: str | None = None,
    ) -> tuple[CatalogDocument, ...]:
        async with self._session_factory() as session:
            set_workspace_scope(session, workspace_id)
            statement = (
                select(Job, JobVersion)
                .join(
                    JobVersion,
                    (JobVersion.job_id == Job.job_id)
                    & (JobVersion.version == Job.published_version),
                )
                .where(
                    Job.workspace_id == workspace_id,
                    JobVersion.workspace_id == workspace_id,
                    Job.status == ReviewStatus.PUBLISHED.value,
                    JobVersion.review_status == ReviewStatus.PUBLISHED.value,
                )
                .options(
                    selectinload(JobVersion.responsibilities),
                    selectinload(JobVersion.scenarios),
                    selectinload(JobVersion.skills)
                    .selectinload(JobVersionSkill.skill)
                    .selectinload(Skill.aliases),
                )
                .order_by(Job.job_id)
            )
            if job_ids is not None:
                statement = statement.where(Job.job_id.in_(job_ids))
            if expected_version_id is not None:
                statement = statement.where(
                    JobVersion.job_version_id == expected_version_id
                )
            rows = (await session.execute(statement)).all()
            return tuple(
                _job_document(workspace_id=workspace_id, job=job, version=version)
                for job, version in rows
            )

    async def _load_skills(
        self,
        *,
        workspace_id: str,
        skill_ids: tuple[str, ...] | None,
    ) -> tuple[CatalogDocument, ...]:
        async with self._session_factory() as session:
            set_workspace_scope(session, workspace_id)
            statement = (
                select(Skill)
                .where(
                    Skill.workspace_id == workspace_id,
                    Skill.status.in_(_ACTIVE_SKILL_STATUSES),
                    Skill.merged_into_skill_id.is_(None),
                )
                .options(selectinload(Skill.aliases))
                .order_by(Skill.skill_id)
            )
            if skill_ids is not None:
                statement = statement.where(Skill.skill_id.in_(skill_ids))
            rows = (await session.scalars(statement)).all()
            documents: list[CatalogDocument] = []
            for skill in rows:
                aliases = sorted(alias.alias for alias in skill.aliases)
                text = "\n".join(
                    value
                    for value in (
                        f"技能：{skill.name}",
                        f"规范名称：{skill.normalized_name}",
                        f"别名：{'；'.join(aliases)}" if aliases else "",
                        f"分类：{skill.category}",
                        f"描述：{skill.description}" if skill.description else "",
                    )
                    if value
                )
                documents.append(
                    CatalogDocument(
                        corpus=CatalogCorpus.SKILL,
                        workspace_id=workspace_id,
                        document_id=skill.skill_id,
                        version_id=None,
                        text=text,
                        content_hash=sha256(text.encode("utf-8")).hexdigest(),
                        metadata={
                            "name": skill.name,
                            "category": skill.category,
                            "status": skill.status,
                        },
                    )
                )
            return tuple(documents)


def _job_document(
    *,
    workspace_id: str,
    job: Job,
    version: JobVersion,
) -> CatalogDocument:
    skills = sorted(
        (
            item.skill.name,
            item.requirement_type,
            float(item.weight),
        )
        for item in version.skills
        if item.skill is not None
        and item.skill.status == ReviewStatus.PUBLISHED.value
        and item.skill.merged_into_skill_id is None
    )
    text = "\n".join(
        value
        for value in (
            f"岗位：{version.job_name}",
            f"规范名称：{job.normalized_name}",
            f"职业领域：{job.field}",
            f"级别：{job.level}",
            f"岗位定义：{version.definition}",
            "核心职责："
            + "；".join(item.content for item in version.responsibilities),
            "应用场景：" + "；".join(item.content for item in version.scenarios),
            "技能要求："
            + "；".join(
                f"{name}({requirement},{weight:.2f})"
                for name, requirement, weight in skills
            ),
        )
        if value.rstrip("：").strip()
    )
    return CatalogDocument(
        corpus=CatalogCorpus.JOB,
        workspace_id=workspace_id,
        document_id=job.job_id,
        version_id=version.job_version_id,
        text=text,
        content_hash=sha256(text.encode("utf-8")).hexdigest(),
        metadata={
            "job_name": version.job_name,
            "field": job.field,
            "level": job.level,
        },
    )


__all__ = ["CatalogProjectionBuilder", "CatalogProjectionReport"]
