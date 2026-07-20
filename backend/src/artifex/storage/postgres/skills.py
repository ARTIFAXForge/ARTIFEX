from __future__ import annotations

from collections import defaultdict
from collections.abc import Sequence

from sqlalchemy import delete, func, literal, select, update
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from artifex.models.enums import ReviewStatus
from artifex.models.job import JobSkillEvidence, JobVersionSkill
from artifex.models.skill import Skill, SkillAlias, SkillName


class SkillRepository:
    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    def add(self, skill: Skill) -> None:
        self._session.add(skill)

    def add_aliases(self, aliases: Sequence[SkillAlias]) -> None:
        self._session.add_all(list(aliases))

    def add_names(self, names: Sequence[SkillName]) -> None:
        self._session.add_all(list(names))

    async def flush(self) -> None:
        await self._session.flush()

    async def list(
        self,
        *,
        page: int,
        page_size: int,
        keyword: str | None = None,
        category: str | None = None,
        status: str | None = None,
    ) -> tuple[list[Skill], dict[str, list[str]], int]:
        filters = []
        if keyword is not None:
            pattern = f"%{keyword}%"
            filters.append(
                Skill.skill_id.in_(
                    select(Skill.skill_id)
                    .outerjoin(SkillAlias, SkillAlias.skill_id == Skill.skill_id)
                    .where(
                        Skill.name.ilike(pattern)
                        | Skill.normalized_name.ilike(pattern)
                        | SkillAlias.alias.ilike(pattern)
                        | SkillAlias.normalized_alias.ilike(pattern)
                    )
                )
            )
        if category is not None:
            filters.append(Skill.category == category)
        if status is not None:
            filters.append(Skill.status == status)

        total = await self._session.scalar(
            select(func.count()).select_from(Skill).where(*filters)
        )
        result = await self._session.scalars(
            select(Skill)
            .where(*filters)
            .order_by(Skill.updated_at.desc(), Skill.skill_id.desc())
            .offset((page - 1) * page_size)
            .limit(page_size)
        )
        items = list(result.all())
        aliases = await self.list_aliases([item.skill_id for item in items])
        return items, aliases, int(total or 0)

    async def list_aliases(self, skill_ids: Sequence[str]) -> dict[str, list[str]]:
        if not skill_ids:
            return {}
        result = await self._session.execute(
            select(SkillAlias.skill_id, SkillAlias.alias)
            .where(SkillAlias.skill_id.in_(skill_ids))
            .order_by(SkillAlias.alias_id)
        )
        aliases: dict[str, list[str]] = defaultdict(list)
        for skill_id, alias in result.all():
            aliases[str(skill_id)].append(str(alias))
        return dict(aliases)

    async def get_by_normalized_name(self, normalized_name: str) -> Skill | None:
        return await self._session.scalar(
            select(Skill).where(Skill.normalized_name == normalized_name)
        )

    async def get_alias_owner(self, normalized_alias: str) -> SkillAlias | None:
        return await self._session.scalar(
            select(SkillAlias).where(SkillAlias.normalized_alias == normalized_alias)
        )

    async def get_name_owner(self, normalized_name: str) -> SkillName | None:
        return await self._session.scalar(
            select(SkillName).where(SkillName.normalized_name == normalized_name)
        )

    async def get_skills_for_update(self, skill_ids: Sequence[str]) -> list[Skill]:
        if not skill_ids:
            return []
        result = await self._session.scalars(
            select(Skill)
            .where(Skill.skill_id.in_(skill_ids))
            .with_for_update()
        )
        return list(result.all())

    async def migrate_aliases_to_target(
        self,
        *,
        target_skill_id: str,
        source_skill_ids: Sequence[str],
    ) -> int:
        source_ids = list(source_skill_ids)
        if not source_ids:
            return 0
        result = await self._session.execute(
            update(SkillAlias)
            .where(SkillAlias.skill_id.in_(source_ids))
            .values(skill_id=target_skill_id)
        )
        return int(result.rowcount or 0)

    async def migrate_names_to_target(
        self,
        *,
        target_skill_id: str,
        source_skill_ids: Sequence[str],
    ) -> int:
        source_ids = list(source_skill_ids)
        if not source_ids:
            return 0
        result = await self._session.execute(
            update(SkillName)
            .where(SkillName.skill_id.in_(source_ids))
            .values(
                skill_id=target_skill_id,
                name_type="alias",
                source="merge",
            )
        )
        return int(result.rowcount or 0)

    async def insert_alias_if_absent(
        self,
        *,
        skill_id: str,
        alias: str,
        normalized_alias: str,
        source: str,
    ) -> int:
        result = await self._session.execute(
            insert(SkillAlias)
            .values(
                skill_id=skill_id,
                alias=alias,
                normalized_alias=normalized_alias,
                source=source,
            )
            .on_conflict_do_nothing(
                index_elements=[SkillAlias.normalized_alias],
            )
        )
        return int(result.rowcount or 0)

    async def insert_name_if_absent(
        self,
        *,
        skill_id: str,
        display_name: str,
        normalized_name: str,
        name_type: str,
        source: str,
    ) -> int:
        result = await self._session.execute(
            insert(SkillName)
            .values(
                skill_id=skill_id,
                display_name=display_name,
                normalized_name=normalized_name,
                name_type=name_type,
                source=source,
            )
            .on_conflict_do_nothing(
                index_elements=[SkillName.normalized_name],
            )
        )
        return int(result.rowcount or 0)

    async def list_relations_for_skills(
        self,
        skill_ids: Sequence[str],
    ) -> list[JobVersionSkill]:
        if not skill_ids:
            return []
        result = await self._session.scalars(
            select(JobVersionSkill)
            .where(JobVersionSkill.skill_id.in_(skill_ids))
            .with_for_update()
        )
        return list(result.all())

    async def get_target_relation(
        self,
        *,
        job_version_id: str,
        target_skill_id: str,
    ) -> JobVersionSkill | None:
        return await self._session.scalar(
            select(JobVersionSkill)
            .where(
                JobVersionSkill.job_version_id == job_version_id,
                JobVersionSkill.skill_id == target_skill_id,
            )
            .with_for_update()
        )

    async def migrate_relation_evidences(
        self,
        *,
        source_relation_id: str,
        target_relation_id: str,
    ) -> int:
        result = await self._session.execute(
            insert(JobSkillEvidence)
            .from_select(
                ["job_version_skill_id", "evidence_id"],
                select(
                    literal(target_relation_id).cast(
                        JobSkillEvidence.job_version_skill_id.type
                    ),
                    JobSkillEvidence.evidence_id,
                ).where(JobSkillEvidence.job_version_skill_id == source_relation_id),
            )
            .on_conflict_do_nothing()
        )
        return int(result.rowcount or 0)

    async def delete_relation(self, relation_id: str) -> int:
        result = await self._session.execute(
            delete(JobVersionSkill).where(
                JobVersionSkill.job_version_skill_id == relation_id
            )
        )
        return int(result.rowcount or 0)

    async def update_relation_skill(
        self,
        *,
        relation_id: str,
        target_skill_id: str,
    ) -> int:
        result = await self._session.execute(
            update(JobVersionSkill)
            .where(JobVersionSkill.job_version_skill_id == relation_id)
            .values(skill_id=target_skill_id)
        )
        return int(result.rowcount or 0)

    @staticmethod
    def merge_relation_attributes(
        *,
        target_relation: JobVersionSkill,
        source_relation: JobVersionSkill,
    ) -> None:
        if source_relation.requirement_type == "required":
            target_relation.requirement_type = "required"
        target_relation.weight = max(target_relation.weight, source_relation.weight)
        target_relation.confidence = max(
            target_relation.confidence,
            source_relation.confidence,
        )

    @staticmethod
    def archive_skill(skill: Skill, *, target_skill_id: str) -> None:
        skill.status = ReviewStatus.ARCHIVED.value
        skill.merged_into_skill_id = target_skill_id


__all__ = ["SkillRepository"]
