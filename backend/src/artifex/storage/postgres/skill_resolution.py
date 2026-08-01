from __future__ import annotations

from collections import defaultdict
from collections.abc import Sequence

from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncSession

from artifex.models.job import Job, JobSkillEvidence, JobVersion, JobVersionSkill
from artifex.models.skill import Skill
from artifex.ontology.skill_resolver import SkillObservation, SkillProfile


_ACTIVE_SKILL_STATUSES = ("draft", "needs_review", "approved", "published")
_ACTIVE_JOB_STATUSES = ("draft", "needs_review", "approved", "published")
_TRY_LOCK_SKILL_RESOLUTION_RUN = text(
    "SELECT pg_try_advisory_xact_lock("
    "hashtextextended('skill-resolution-run', 0))"
)


class SkillResolutionRepository:
    """Load a bounded, current-version snapshot for offline skill resolution."""

    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def try_lock_run(self) -> bool:
        """Hold the cross-process run lock until this transaction ends."""
        return bool(await self._session.scalar(_TRY_LOCK_SKILL_RESOLUTION_RUN))

    async def load_profiles(
        self,
        skill_ids: Sequence[str] | None = None,
    ) -> tuple[SkillProfile, ...]:
        skill_query = (
            select(Skill)
            .where(Skill.status.in_(_ACTIVE_SKILL_STATUSES))
            .order_by(Skill.normalized_name, Skill.skill_id)
        )
        if skill_ids is not None:
            if not skill_ids:
                return ()
            skill_query = skill_query.where(Skill.skill_id.in_(set(skill_ids)))

        skills = tuple((await self._session.scalars(skill_query)).all())
        if not skills:
            return ()

        skill_id_set = {skill.skill_id for skill in skills}
        rows = (
            await self._session.execute(
                select(
                    JobVersionSkill.job_version_skill_id,
                    JobVersionSkill.skill_id,
                    JobVersionSkill.job_version_id,
                    Job.field,
                    JobVersion.job_name,
                    JobSkillEvidence.evidence_id,
                )
                .join(
                    JobVersion,
                    JobVersion.job_version_id == JobVersionSkill.job_version_id,
                )
                .join(Job, Job.job_id == JobVersion.job_id)
                .outerjoin(
                    JobSkillEvidence,
                    JobSkillEvidence.job_version_skill_id
                    == JobVersionSkill.job_version_skill_id,
                )
                .where(
                    JobVersionSkill.skill_id.in_(skill_id_set),
                    JobVersion.version == Job.current_version,
                    Job.status.in_(_ACTIVE_JOB_STATUSES),
                    JobVersion.review_status.in_(_ACTIVE_JOB_STATUSES),
                )
                .order_by(
                    JobVersionSkill.skill_id,
                    JobVersionSkill.job_version_id,
                    JobSkillEvidence.evidence_id,
                )
            )
        ).all()

        relation_data: dict[str, tuple[str, str, str, str]] = {}
        evidence_by_relation: dict[str, set[str]] = defaultdict(set)
        for (
            relation_id,
            skill_id,
            job_version_id,
            field_name,
            title,
            evidence_id,
        ) in rows:
            relation_key = str(relation_id)
            relation_data[relation_key] = (
                str(skill_id),
                str(job_version_id),
                str(field_name),
                str(title),
            )
            if evidence_id is not None:
                evidence_by_relation[relation_key].add(str(evidence_id))

        observations_by_skill: dict[str, list[SkillObservation]] = defaultdict(list)
        for relation_id, (
            skill_id,
            job_version_id,
            field_name,
            title,
        ) in sorted(relation_data.items()):
            observations_by_skill[skill_id].append(
                SkillObservation(
                    job_version_id=job_version_id,
                    field_name=field_name,
                    title=title,
                    evidence_ids=frozenset(evidence_by_relation[relation_id]),
                )
            )

        return tuple(
            SkillProfile(
                skill_id=skill.skill_id,
                name=skill.name,
                normalized_name=skill.normalized_name,
                category=skill.category,
                status=skill.status,
                observations=tuple(observations_by_skill.get(skill.skill_id, ())),
            )
            for skill in skills
        )


__all__ = ["SkillResolutionRepository"]
