from __future__ import annotations

from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from artifex.models.enums import ReviewStatus
from artifex.models.job import (
    Job,
    JobSkillEvidence,
    JobVersion,
    JobVersionSkill,
)
from artifex.models.skill import Skill, SkillName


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
        inserted_job_id = await self._session.scalar(
            insert(Job)
            .values(
                job_id=job_id,
                normalized_name=normalized_name,
                field=field,
                level=level,
                status=ReviewStatus.DRAFT.value,
                current_version=1,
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
            job.current_version += 1

        version = JobVersion(
            job_version_id=job_version_id,
            job_id=job.job_id,
            version=job.current_version,
            job_name=job_name,
            definition=definition,
            confidence=confidence,
            review_status=ReviewStatus.DRAFT.value,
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
        await self._session.execute(
            insert(Skill)
            .values(
                skill_id=proposed_skill_id,
                name=name,
                normalized_name=normalized_name,
                category=category,
                status=ReviewStatus.DRAFT.value,
            )
            .on_conflict_do_nothing(index_elements=[Skill.skill_id])
        )
        claimed_skill_id = await self._session.scalar(
            insert(SkillName)
            .values(
                normalized_name=normalized_name,
                skill_id=proposed_skill_id,
                display_name=name,
                name_type="canonical",
                source="extraction",
            )
            .on_conflict_do_nothing(
                index_elements=[SkillName.normalized_name],
            )
            .returning(SkillName.skill_id)
        )
        if claimed_skill_id is None:
            name_owner = await self._session.get(SkillName, normalized_name)
            if name_owner is None:
                raise LookupError("技能名称不存在且无法创建")
            claimed_skill_id = name_owner.skill_id

        skill = await self._session.get(Skill, claimed_skill_id)
        if skill is None:
            raise LookupError("技能名称指向的技能不存在")
        return await self._resolve_usable_skill(skill)

    async def _resolve_usable_skill(self, skill: Skill) -> Skill:
        if skill.status != ReviewStatus.ARCHIVED.value:
            return skill
        if skill.merged_into_skill_id is None:
            raise ValueError("抽取技能已归档，不能建立岗位技能关系")

        merged_target = await self._session.get(Skill, skill.merged_into_skill_id)
        if merged_target is None or merged_target.status == ReviewStatus.ARCHIVED.value:
            raise ValueError("抽取技能的合并目标无效")
        return merged_target

    def add_job_version_skills(self, relations: list[JobVersionSkill]) -> None:
        self._session.add_all(relations)

    def add_job_skill_evidences(self, links: list[JobSkillEvidence]) -> None:
        self._session.add_all(links)

    async def flush(self) -> None:
        await self._session.flush()


__all__ = ["JobSkillRepository"]
