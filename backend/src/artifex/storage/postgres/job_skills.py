from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass

from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.dialects.mysql import insert as mysql_insert
from sqlalchemy.ext.asyncio import AsyncSession

from artifex.models.enums import ReviewStatus
from artifex.models.job import (
    JobResponsibility,
    JobScenario,
    JobSkillEvidence,
    JobVersionSkill,
    JobVersionSource,
)
from artifex.models.skill import Skill, SkillAlias
from artifex.storage.postgres.skill_names import lock_skill_names
from artifex.storage.postgres.sql_dialect import is_mysql
from artifex.storage.postgres.workspace_scope import get_workspace_scope


@dataclass(frozen=True, slots=True)
class SkillProposal:
    proposed_skill_id: str
    name: str
    normalized_name: str
    category: str


class JobSkillRepository:
    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def ensure_skill(
        self,
        *,
        proposed_skill_id: str,
        name: str,
        normalized_name: str,
        category: str,
    ) -> Skill:
        resolved = await self.ensure_skills(
            (
                SkillProposal(
                    proposed_skill_id=proposed_skill_id,
                    name=name,
                    normalized_name=normalized_name,
                    category=category,
                ),
            )
        )
        return resolved[normalized_name]

    async def ensure_skills(
        self,
        proposals: Sequence[SkillProposal],
    ) -> dict[str, Skill]:
        proposals_by_name: dict[str, SkillProposal] = {}
        for proposal in proposals:
            proposals_by_name.setdefault(proposal.normalized_name, proposal)
        if not proposals_by_name:
            return {}

        workspace_id = get_workspace_scope(self._session)
        normalized_names = tuple(sorted(proposals_by_name))
        await lock_skill_names(self._session, normalized_names)

        direct_skills = (
            await self._session.scalars(
                select(Skill).where(Skill.normalized_name.in_(normalized_names))
            )
        ).all()
        skills_by_name = {skill.normalized_name: skill for skill in direct_skills}

        missing_names = tuple(
            name for name in normalized_names if name not in skills_by_name
        )
        if missing_names:
            alias_rows = (
                await self._session.execute(
                    select(SkillAlias.normalized_alias, Skill)
                    .join(Skill, Skill.skill_id == SkillAlias.skill_id)
                    .where(SkillAlias.normalized_alias.in_(missing_names))
                )
            ).all()
            skills_by_name.update(
                (str(normalized_alias), skill) for normalized_alias, skill in alias_rows
            )

        missing_names = tuple(
            name for name in normalized_names if name not in skills_by_name
        )
        if missing_names:
            skill_values = [
                {
                    "skill_id": proposals_by_name[name].proposed_skill_id,
                    "workspace_id": workspace_id,
                    "name": proposals_by_name[name].name,
                    "normalized_name": name,
                    "category": proposals_by_name[name].category,
                    "status": ReviewStatus.PUBLISHED.value,
                }
                for name in missing_names
            ]
            if is_mysql(self._session):
                await self._session.execute(
                    mysql_insert(Skill)
                    .prefix_with("IGNORE")
                    .values(skill_values)
                )
            else:
                await self._session.execute(
                    insert(Skill)
                    .values(skill_values)
                    .on_conflict_do_nothing()
                )
            created_skills = (
                await self._session.scalars(
                    select(Skill).where(Skill.normalized_name.in_(missing_names))
                )
            ).all()
            skills_by_name.update(
                {skill.normalized_name: skill for skill in created_skills}
            )

        unresolved_names = tuple(
            name for name in normalized_names if name not in skills_by_name
        )
        if unresolved_names:
            raise LookupError("技能不存在且无法创建: " + ", ".join(unresolved_names))

        resolved_by_skill_id = await self._resolve_usable_skills(
            tuple({skill.skill_id: skill for skill in skills_by_name.values()}.values())
        )
        resolved_by_name: dict[str, Skill] = {}
        for normalized_name in normalized_names:
            skill = skills_by_name[normalized_name]
            resolved_by_name[normalized_name] = resolved_by_skill_id[skill.skill_id]
        return resolved_by_name

    async def _resolve_usable_skills(
        self,
        skills: Sequence[Skill],
    ) -> dict[str, Skill]:
        """Resolve archived merge chains with one query per chain depth."""

        current_by_origin = {skill.skill_id: skill for skill in skills}
        loaded_by_id = dict(current_by_origin)
        visited_by_origin = {skill_id: set() for skill_id in current_by_origin}

        while True:
            archived = {
                origin_id: skill
                for origin_id, skill in current_by_origin.items()
                if skill.status == ReviewStatus.ARCHIVED.value
            }
            if not archived:
                break

            missing_target_ids: set[str] = set()
            for origin_id, skill in archived.items():
                visited = visited_by_origin[origin_id]
                if skill.skill_id in visited:
                    raise ValueError("抽取技能的合并链存在循环")
                visited.add(skill.skill_id)
                if skill.merged_into_skill_id is None:
                    raise ValueError("抽取技能已归档，不能建立岗位技能关系")
                if skill.merged_into_skill_id not in loaded_by_id:
                    missing_target_ids.add(skill.merged_into_skill_id)

            if missing_target_ids:
                targets = (
                    await self._session.scalars(
                        select(Skill).where(
                            Skill.skill_id.in_(tuple(sorted(missing_target_ids)))
                        )
                    )
                ).all()
                loaded_by_id.update({target.skill_id: target for target in targets})
                if missing_target_ids - loaded_by_id.keys():
                    raise ValueError("抽取技能的合并目标无效")

            current_by_origin.update(
                {
                    origin_id: loaded_by_id[skill.merged_into_skill_id]
                    for origin_id, skill in archived.items()
                    if skill.merged_into_skill_id is not None
                }
            )

        for skill in current_by_origin.values():
            if skill.status != ReviewStatus.PUBLISHED.value:
                skill.status = ReviewStatus.PUBLISHED.value
        return current_by_origin

    async def add_job_version_source(
        self,
        *,
        job_version_id: str,
        raw_posting_id: str,
        contribution_weight: float | None = None,
    ) -> None:
        workspace_id = get_workspace_scope(self._session)
        source_values = {
            "job_version_id": job_version_id,
            "raw_posting_id": raw_posting_id,
            "workspace_id": workspace_id,
            "contribution_weight": contribution_weight,
        }
        if is_mysql(self._session):
            await self._session.execute(
                mysql_insert(JobVersionSource)
                .prefix_with("IGNORE")
                .values(**source_values)
            )
            return
        await self._session.execute(
            insert(JobVersionSource)
            .values(**source_values)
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


__all__ = ["JobSkillRepository", "SkillProposal"]
