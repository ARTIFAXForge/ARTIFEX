from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal

from sqlalchemy import func, select, text
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import joinedload, selectinload

from artifex.models.enums import (
    JobLevel,
    ReviewStatus,
    get_skill_category_display_name,
)
from artifex.models.extraction import Evidence
from artifex.models.job import (
    Job,
    JobResponsibility,
    JobScenario,
    JobSkillEvidence,
    JobVersion,
    JobVersionSkill,
)
from artifex.models.occupation_field import OccupationField
from artifex.models.skill import Skill, SkillAlias
from artifex.storage.postgres.workspace_scope import get_workspace_scope


_LOCK_JOB_ID = text(
    "SELECT pg_advisory_xact_lock(hashtextextended('job-id:' || :job_id, 0))"
)


@dataclass(frozen=True, slots=True)
class JobSummaryRow:
    job_id: str
    job_name: str
    normalized_name: str
    field: str
    level: str
    status: str
    confidence: float
    updated_at: object | None
    job_number: str = ""
    note: str | None = None


@dataclass(frozen=True, slots=True)
class JobDetailRow:
    job: Job
    version: JobVersion


@dataclass(frozen=True, slots=True)
class JobSkillRow:
    skill_id: str
    skill_name: str
    category: str
    category_name: str
    requirement_type: str
    weight: Decimal
    confidence: Decimal
    evidence_ids: list[str]


class JobRepository:
    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def list(
        self,
        *,
        page: int,
        page_size: int,
        keyword: str | None = None,
        field: str | None = None,
        level: JobLevel | None = None,
        status: ReviewStatus | None = None,
    ) -> tuple[list[JobSummaryRow], int]:
        filters = []
        if keyword:
            filters.append(
                JobVersion.job_name.ilike(f"%{keyword}%")
            )
        if field is not None:
            filters.append(Job.field == field)
        if level is not None:
            filters.append(Job.level == level.value)
        if status is not None:
            filters.append(Job.status == status.value)

        version_join = JobVersion.job_id == Job.job_id
        version_filter = JobVersion.version == Job.current_version

        stmt_base = (
            select(Job, JobVersion)
            .join(JobVersion, version_join)
            .where(version_filter, *filters)
        )

        total = await self._session.scalar(
            select(func.count()).select_from(stmt_base.subquery())
        )

        result = await self._session.execute(
            stmt_base
            .order_by(Job.updated_at.desc(), Job.job_id.desc())
            .offset((page - 1) * page_size)
            .limit(page_size)
        )

        rows: list[JobSummaryRow] = []
        for job, version in result.all():
            rows.append(
                JobSummaryRow(
                    job_id=job.job_id,
                    job_number=job.job_number,
                    note=job.note,
                    job_name=version.job_name,
                    normalized_name=job.normalized_name,
                    field=job.field,
                    level=job.level,
                    status=job.status,
                    confidence=float(version.confidence),
                    updated_at=job.updated_at,
                )
            )

        return rows, int(total or 0)

    async def lock_job_identity(self, job_id: str) -> None:
        """Serialize creation/versioning for one workspace-scoped Job identity."""
        workspace_id = get_workspace_scope(self._session)
        await self._session.execute(
            _LOCK_JOB_ID,
            {"job_id": f"{workspace_id}:{job_id}"},
        )

    async def get_by_id(self, job_id: str) -> Job | None:
        return await self._session.scalar(
            select(Job).where(Job.job_id == job_id)
        )

    async def get_by_id_for_update(self, job_id: str) -> Job | None:
        return await self._session.scalar(
            select(Job)
            .where(Job.job_id == job_id)
            .with_for_update()
        )

    async def get_current_version(self, job_id: str) -> JobVersion | None:
        return await self._session.scalar(
            select(JobVersion)
            .join(Job, Job.job_id == JobVersion.job_id)
            .where(
                Job.job_id == job_id,
                JobVersion.version == Job.current_version,
            )
        )

    async def get_by_id_with_version(self, job_id: str) -> JobDetailRow | None:
        result = await self._session.execute(
            self._version_detail_statement(include_context=True).where(
                Job.job_id == job_id,
                JobVersion.version == Job.current_version,
            )
        )
        row = result.first()
        if row is None:
            return None
        job, version = row
        return JobDetailRow(job=job, version=version)

    async def get_published_version_detail(
        self,
        job_id: str,
        *,
        for_update: bool = False,
    ) -> JobDetailRow | None:
        """Load the exact published JobVersion selected by the Job head."""

        statement = self._version_detail_statement(include_context=False).where(
            Job.job_id == job_id,
            Job.published_version.is_not(None),
            JobVersion.version == Job.published_version,
            JobVersion.review_status == ReviewStatus.PUBLISHED.value,
        )
        if for_update:
            statement = statement.with_for_update(of=(Job, JobVersion))
        row = (await self._session.execute(statement)).first()
        if row is None:
            return None
        job, version = row
        return JobDetailRow(job=job, version=version)

    async def get_exact_version_detail(
        self,
        job_id: str,
        job_version_id: str,
        *,
        for_update: bool = False,
    ) -> JobDetailRow | None:
        """Load one immutable JobVersion without falling back to a newer head."""

        statement = self._version_detail_statement(include_context=False).where(
            Job.job_id == job_id,
            JobVersion.job_id == job_id,
            JobVersion.job_version_id == job_version_id,
        )
        if for_update:
            statement = statement.with_for_update(of=(Job, JobVersion))
        row = (await self._session.execute(statement)).first()
        if row is None:
            return None
        job, version = row
        return JobDetailRow(job=job, version=version)

    @staticmethod
    def _version_detail_statement(*, include_context: bool):
        options = [
            selectinload(JobVersion.skills).selectinload(JobVersionSkill.skill),
            selectinload(JobVersion.skills).selectinload(JobVersionSkill.evidences),
        ]
        if include_context:
            options.extend(
                (
                    joinedload(Job.occupation_field),
                    selectinload(JobVersion.responsibilities),
                    selectinload(JobVersion.scenarios),
                )
            )
        return (
            select(Job, JobVersion)
            .join(JobVersion, JobVersion.job_id == Job.job_id)
            .options(*options)
        )

    async def get_skill_by_id(self, skill_id: str) -> Skill | None:
        return await self._session.scalar(
            select(Skill).where(Skill.skill_id == skill_id)
        )

    async def get_skills_by_ids(self, skill_ids: list[str]) -> list[Skill]:
        if not skill_ids:
            return []
        result = await self._session.scalars(
            select(Skill).where(Skill.skill_id.in_(skill_ids))
        )
        return list(result.all())

    async def get_skills_by_normalized_names(
        self,
        normalized_names: list[str],
    ) -> dict[str, Skill]:
        if not normalized_names:
            return {}
        active_skill = Skill.status != ReviewStatus.ARCHIVED.value
        canonical = (
            await self._session.scalars(
                select(Skill).where(
                    Skill.normalized_name.in_(normalized_names),
                    active_skill,
                )
            )
        ).all()
        resolved = {skill.normalized_name: skill for skill in canonical}
        alias_rows = (
            await self._session.execute(
                select(SkillAlias.normalized_alias, Skill)
                .join(Skill, Skill.skill_id == SkillAlias.skill_id)
                .where(
                    SkillAlias.normalized_alias.in_(normalized_names),
                    active_skill,
                )
            )
        ).all()
        for normalized_alias, skill in alias_rows:
            resolved.setdefault(normalized_alias, skill)
        return resolved

    async def check_skills_exist(self, skill_ids: list[str]) -> list[str]:
        if not skill_ids:
            return []
        result = await self._session.scalars(
            select(Skill.skill_id).where(
                Skill.skill_id.in_(skill_ids),
                Skill.status != ReviewStatus.ARCHIVED.value,
            ).with_for_update()
        )
        return list(result.all())

    async def check_field_is_active(self, field_code: str) -> bool:
        result = await self._session.scalar(
            select(OccupationField.code)
            .where(
                OccupationField.code == field_code,
                OccupationField.status == ReviewStatus.PUBLISHED.value,
            )
            .with_for_update()
        )
        return result is not None

    async def check_evidences_exist(self, evidence_ids: list[str]) -> list[str]:
        if not evidence_ids:
            return []
        result = await self._session.scalars(
            select(Evidence.evidence_id).where(Evidence.evidence_id.in_(evidence_ids))
        )
        return list(result.all())

    async def get_version_skills(self, job_version_id: str) -> list[JobSkillRow]:
        stmt = (
            select(JobVersionSkill)
            .where(JobVersionSkill.job_version_id == job_version_id)
            .options(
                selectinload(JobVersionSkill.skill),
                selectinload(JobVersionSkill.evidences),
            )
            .order_by(JobVersionSkill.created_at.asc())
        )
        result = await self._session.scalars(stmt)
        rows: list[JobSkillRow] = []
        for jvs in result.all():
            evidence_ids = [e.evidence_id for e in jvs.evidences]
            rows.append(
                JobSkillRow(
                    skill_id=jvs.skill_id,
                    skill_name=jvs.skill.name if jvs.skill else "",
                    category=jvs.skill.category if jvs.skill else "",
                    category_name=(
                        get_skill_category_display_name(jvs.skill.category)
                        if jvs.skill
                        else ""
                    ),
                    requirement_type=jvs.requirement_type,
                    weight=jvs.weight,
                    confidence=jvs.confidence,
                    evidence_ids=evidence_ids,
                )
            )
        return rows

    async def get_responsibilities(self, job_version_id: str) -> list[str]:
        result = await self._session.scalars(
            select(JobResponsibility.content)
            .where(JobResponsibility.job_version_id == job_version_id)
            .order_by(JobResponsibility.sort_order.asc())
        )
        return list(result.all())

    async def get_scenarios(self, job_version_id: str) -> list[str]:
        result = await self._session.scalars(
            select(JobScenario.content)
            .where(JobScenario.job_version_id == job_version_id)
            .order_by(JobScenario.sort_order.asc())
        )
        return list(result.all())

    def add_job(self, job: Job) -> None:
        self._session.add(job)

    def add_version(self, version: JobVersion) -> None:
        self._session.add(version)

    def add_skill(self, skill: JobVersionSkill) -> None:
        self._session.add(skill)

    def add_skill_evidence(self, skill_evidence: JobSkillEvidence) -> None:
        self._session.add(skill_evidence)

    def add_responsibility(self, responsibility: JobResponsibility) -> None:
        self._session.add(responsibility)

    def add_scenario(self, scenario: JobScenario) -> None:
        self._session.add(scenario)

    async def flush(self) -> None:
        await self._session.flush()


__all__ = ["JobDetailRow", "JobRepository", "JobSkillRow", "JobSummaryRow"]
