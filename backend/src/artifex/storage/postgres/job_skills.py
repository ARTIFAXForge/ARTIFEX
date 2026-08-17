from __future__ import annotations

from datetime import UTC, datetime

from sqlalchemy import select, text
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from artifex.models.enums import ReviewStatus
from artifex.models.job import (
    Job,
    JobResponsibility,
    JobScenario,
    JobSkillEvidence,
    JobVersion,
    JobVersionSkill,
    JobVersionSource,
)
from artifex.models.skill import Skill, SkillAlias
from artifex.storage.postgres.skill_names import lock_skill_names
from artifex.storage.postgres.workspace_scope import get_workspace_scope


_LOCK_JOB_ID = text(
    "SELECT pg_advisory_xact_lock(hashtextextended('job-id:' || :job_id, 0))"
)


class JobSkillRepository:
    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def create_extracted_job_version(
        self,
        *,
        job_id: str,
        job_version_id: str,
        normalized_name: str,
        field: str,
        level: str,
        job_name: str,
        definition: str,
        confidence: float,
    ) -> JobVersion:
        workspace_id = get_workspace_scope(self._session)
        await self._session.execute(
            _LOCK_JOB_ID,
            {"job_id": f"{workspace_id}:{job_id}"},
        )
        inserted_job_id = await self._session.scalar(
            insert(Job)
            .values(
                job_id=job_id,
                workspace_id=workspace_id,
                identity_type="source_posting",
                normalized_name=normalized_name,
                field=field,
                level=level,
                status=ReviewStatus.PUBLISHED.value,
                current_version=1,
                published_version=1,
            )
            .on_conflict_do_nothing(index_elements=[Job.job_id])
            .returning(Job.job_id)
        )
        job = await self._session.scalar(
            select(Job).where(Job.job_id == job_id).with_for_update()
        )
        if job is None:
            raise LookupError("岗位不存在且无法创建")
        if inserted_job_id is None:
            if job.identity_type != "source_posting":
                raise ValueError(f"岗位 ID {job_id} 已被非导入岗位占用")
            job.current_version += 1
            job.published_version = job.current_version
            job.normalized_name = normalized_name
            job.field = field
            job.level = level
            job.status = ReviewStatus.PUBLISHED.value

        version = JobVersion(
            job_version_id=job_version_id,
            job_id=job.job_id,
            version=job.current_version,
            job_name=job_name,
            definition=definition,
            confidence=confidence,
            review_status=ReviewStatus.PUBLISHED.value,
            published_at=datetime.now(UTC),
        )
        self._session.add(version)
        await self._session.flush()
        return version

    async def ensure_skill(
        self,
        *,
        proposed_skill_id: str,
        name: str,
        normalized_name: str,
        category: str,
    ) -> Skill:
        workspace_id = get_workspace_scope(self._session)
        await lock_skill_names(self._session, [normalized_name])
        skill = await self._session.scalar(
            select(Skill).where(Skill.normalized_name == normalized_name)
        )
        if skill is not None:
            return await self._resolve_usable_skill(skill)

        alias_target = await self._session.scalar(
            select(Skill)
            .join(SkillAlias, SkillAlias.skill_id == Skill.skill_id)
            .where(SkillAlias.normalized_alias == normalized_name)
        )
        if alias_target is not None:
            return await self._resolve_usable_skill(alias_target)

        await self._session.execute(
            insert(Skill)
            .values(
                skill_id=proposed_skill_id,
                workspace_id=workspace_id,
                name=name,
                normalized_name=normalized_name,
                category=category,
                status=ReviewStatus.PUBLISHED.value,
            )
            .on_conflict_do_nothing()
        )
        skill = await self._session.scalar(
            select(Skill).where(Skill.normalized_name == normalized_name)
        )
        if skill is None:
            raise LookupError("技能不存在且无法创建")
        return await self._resolve_usable_skill(skill)

    async def _resolve_usable_skill(self, skill: Skill) -> Skill:
        visited: set[str] = set()
        while skill.status == ReviewStatus.ARCHIVED.value:
            if skill.skill_id in visited:
                raise ValueError("抽取技能的合并链存在循环")
            visited.add(skill.skill_id)
            if skill.merged_into_skill_id is None:
                raise ValueError("抽取技能已归档，不能建立岗位技能关系")
            merged_target = await self._session.get(
                Skill,
                skill.merged_into_skill_id,
            )
            if merged_target is None:
                raise ValueError("抽取技能的合并目标无效")
            skill = merged_target
        if skill.status != ReviewStatus.PUBLISHED.value:
            skill.status = ReviewStatus.PUBLISHED.value
        return skill

    async def add_job_version_source(
        self,
        *,
        job_version_id: str,
        raw_posting_id: str,
        contribution_weight: float | None = None,
    ) -> None:
        workspace_id = get_workspace_scope(self._session)
        await self._session.execute(
            insert(JobVersionSource)
            .values(
                job_version_id=job_version_id,
                raw_posting_id=raw_posting_id,
                workspace_id=workspace_id,
                contribution_weight=contribution_weight,
            )
            .on_conflict_do_nothing()
        )

    def add_responsibilities(self, responsibilities: list[JobResponsibility]) -> None:
        self._session.add_all(responsibilities)

    def add_scenarios(self, scenarios: list[JobScenario]) -> None:
        self._session.add_all(scenarios)

    def add_job_version_skills(self, relations: list[JobVersionSkill]) -> None:
        self._session.add_all(relations)

    def add_job_skill_evidences(self, links: list[JobSkillEvidence]) -> None:
        self._session.add_all(links)

    async def flush(self) -> None:
        await self._session.flush()


__all__ = ["JobSkillRepository"]
