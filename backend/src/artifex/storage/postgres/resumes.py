from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from typing import TypeGuard

from sqlalchemy import and_, delete, func, or_, select
from sqlalchemy.dialects.postgresql import insert as postgresql_insert
from sqlalchemy.dialects.mysql import insert as mysql_insert
from sqlalchemy.ext.asyncio import AsyncSession

from artifex.models.resume import (
    RESUME_PARSE_PROCESSING_STAGES,
    WORKBENCH_VISIBLE_DISPOSITIONS,
    Resume,
    ResumeJobSkillMapping,
    ResumeParseRun,
    ResumeParseStage,
    ResumeParseStatus,
    ResumeReview,
    ResumeReviewStatus,
    ResumeRunSkill,
    ResumeSkill,
    ResumeSkillAlias,
    ResumeSkillRelation,
    transition_resume_parse_run,
)
from artifex.models.base import DEFAULT_WORKSPACE_ID
from artifex.models.enums import ReviewStatus
from artifex.models.matching_evidence import (
    CandidateCapabilityClaim,
    CandidateEvidenceBuildRun,
    CandidateExperienceEpisode,
)
from artifex.models.skill import Skill, SkillAlias
from artifex.ontology.resume_skill import (
    ResumeSkillCatalogEntry,
    ResumeSkillRelationEntry,
)
from artifex.storage.postgres.sql_dialect import is_mysql
from artifex.storage.postgres.workspace_scope import get_workspace_scope


_RESUME_PROCESSING_STAGE_INDEX = {
    stage: index for index, stage in enumerate(RESUME_PARSE_PROCESSING_STAGES)
}


@dataclass(frozen=True, slots=True)
class ResumeParseClaim:
    parse_run_id: str
    resume_id: str
    attempt_count: int
    object_key: str
    file_name: str
    media_type: str
    workspace_id: str = DEFAULT_WORKSPACE_ID
    target_job_id: str | None = None
    normalize_skills: bool = True
    hallucination_guard: bool = True
    request_variant: str = ""
    file_sha256: str = ""
    file_size: int = 0


@dataclass(frozen=True, slots=True)
class ResumeAutoSkillProposal:
    resume_skill_id: str
    name: str
    normalized_name: str
    category: str


@dataclass(frozen=True, slots=True)
class ResumeSummaryRow:
    resume_id: str
    file_name: str
    parse_status: str
    created_at: datetime
    updated_at: datetime
    #: 归档时间；未归档为 None。归档走软删除，所以就是 deleted_at。
    archived_at: datetime | None = None


class ResumeRepository:
    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    def add_resume(self, resume: Resume) -> None:
        self._session.add(resume)

    def add_parse_run(self, run: ResumeParseRun) -> None:
        self._session.add(run)

    def add_run_skills(self, skills: list[ResumeRunSkill]) -> None:
        self._session.add_all(skills)

    async def add_candidate_evidence(
        self,
        run: CandidateEvidenceBuildRun,
        episodes: list[CandidateExperienceEpisode],
        claims: list[CandidateCapabilityClaim],
    ) -> None:
        self._session.add(run)
        await self._session.flush()
        self._session.add_all(episodes)
        if episodes:
            await self._session.flush()
        self._session.add_all(claims)

    async def flush(self) -> None:
        await self._session.flush()

    async def list(
        self,
        *,
        page: int,
        page_size: int,
        resume_id: str | None = None,
        keyword: str | None = None,
        status: ResumeParseStatus | None = None,
        archived: bool = False,
    ) -> tuple[list[ResumeSummaryRow], int]:
        """列出简历摘要。

        ``archived`` 决定看的是哪一侧：归档走的是软删除（``deleted_at``），
        默认只列未归档的，解析记录的档案视图则显式要已归档的那一批。此前这里
        写死 ``deleted_at IS NULL``，归档之后简历在任何列表里都查不到，只能凭
        已知 ID 直接访问。
        """

        latest_status = (
            select(ResumeParseRun.status)
            .where(ResumeParseRun.resume_id == Resume.resume_id)
            .order_by(ResumeParseRun.run_no.desc())
            .limit(1)
            .scalar_subquery()
        )
        latest_file_name = (
            select(ResumeParseRun.source_file_name)
            .where(ResumeParseRun.resume_id == Resume.resume_id)
            .order_by(ResumeParseRun.run_no.desc())
            .limit(1)
            .scalar_subquery()
        )
        filters = [
            Resume.deleted_at.is_not(None) if archived else Resume.deleted_at.is_(None),
            Resume.workflow_disposition.in_(WORKBENCH_VISIBLE_DISPOSITIONS),
            latest_status.is_not(None),
        ]
        if resume_id is not None:
            filters.append(Resume.resume_id == resume_id)
        if keyword:
            escaped = (
                keyword.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
            )
            pattern = f"%{escaped}%"
            filters.append(
                or_(
                    Resume.resume_id.ilike(pattern, escape="\\"),
                    Resume.original_file_name.ilike(pattern, escape="\\"),
                    latest_file_name.ilike(pattern, escape="\\"),
                )
            )
        if status is not None:
            filters.append(latest_status == status.value)

        statement = select(
            Resume,
            latest_status.label("parse_status"),
            latest_file_name.label("latest_file_name"),
        ).where(*filters)
        total = await self._session.scalar(
            select(func.count()).select_from(statement.subquery())
        )
        result = await self._session.execute(
            statement.order_by(Resume.updated_at.desc(), Resume.resume_id.desc())
            .offset((page - 1) * page_size)
            .limit(page_size)
        )
        rows = [
            ResumeSummaryRow(
                resume_id=resume.resume_id,
                file_name=latest_name or resume.original_file_name,
                parse_status=parse_status,
                created_at=resume.created_at,
                updated_at=resume.updated_at,
                archived_at=resume.deleted_at,
            )
            for resume, parse_status, latest_name in result.all()
        ]
        return rows, int(total or 0)

    async def get_active(self, resume_id: str) -> Resume | None:
        return await self._session.scalar(
            select(Resume).where(
                Resume.resume_id == resume_id,
                Resume.deleted_at.is_(None),
            )
        )

    async def get_readable(self, resume_id: str) -> Resume | None:
        """按 ID 取简历，含已归档的。

        归档是软删除：记录还在，只是退出了解析工作台。档案视图要能打开它的详情
        与历史版本，所以读路径不能沿用 ``get_active``——那会把已归档的简历一律
        当成不存在。写路径仍然走 ``get_active``，归档后不可再改。

        工作区隔离由会话级 scope 负责，这里不重复过滤。
        """

        return await self._session.scalar(
            select(Resume).where(Resume.resume_id == resume_id)
        )

    async def get_for_update(self, resume_id: str) -> Resume | None:
        return await self._session.scalar(
            select(Resume).where(Resume.resume_id == resume_id).with_for_update()
        )

    async def get_latest_run(
        self,
        resume_id: str,
        *,
        for_update: bool = False,
    ) -> ResumeParseRun | None:
        statement = (
            select(ResumeParseRun)
            .where(ResumeParseRun.resume_id == resume_id)
            .order_by(ResumeParseRun.run_no.desc())
            .limit(1)
        )
        if for_update:
            statement = statement.with_for_update()
        return await self._session.scalar(statement)

    async def get_latest_succeeded_run(
        self,
        resume_id: str,
        *,
        for_update: bool = False,
    ) -> ResumeParseRun | None:
        statement = (
            select(ResumeParseRun)
            .join(Resume, Resume.resume_id == ResumeParseRun.resume_id)
            .where(
                Resume.resume_id == resume_id,
                Resume.deleted_at.is_(None),
                ResumeParseRun.status == ResumeParseStatus.SUCCEEDED.value,
            )
            .order_by(ResumeParseRun.run_no.desc())
            .limit(1)
        )
        if for_update:
            statement = statement.with_for_update(of=ResumeParseRun)
        return await self._session.scalar(statement)

    async def get_latest_confirmed_run(
        self,
        resume_id: str,
        *,
        for_update: bool = False,
    ) -> ResumeParseRun | None:
        """Load the newest successful run whose review is still confirmed."""

        statement = (
            select(ResumeParseRun)
            .join(Resume, Resume.resume_id == ResumeParseRun.resume_id)
            .join(
                ResumeReview,
                ResumeReview.parse_run_id == ResumeParseRun.parse_run_id,
            )
            .where(
                Resume.resume_id == resume_id,
                Resume.deleted_at.is_(None),
                Resume.workflow_disposition.in_(WORKBENCH_VISIBLE_DISPOSITIONS),
                ResumeParseRun.status == ResumeParseStatus.SUCCEEDED.value,
                ResumeReview.status == ResumeReviewStatus.CONFIRMED.value,
            )
            .order_by(ResumeParseRun.run_no.desc())
            .limit(1)
        )
        if for_update:
            statement = statement.with_for_update(of=ResumeParseRun)
        return await self._session.scalar(statement)

    async def get_confirmed_run(
        self,
        resume_id: str,
        parse_run_id: str,
        *,
        for_update: bool = False,
    ) -> ResumeParseRun | None:
        """Load one exact successful run only while its review is confirmed."""

        statement = (
            select(ResumeParseRun)
            .join(Resume, Resume.resume_id == ResumeParseRun.resume_id)
            .join(
                ResumeReview,
                ResumeReview.parse_run_id == ResumeParseRun.parse_run_id,
            )
            .where(
                Resume.resume_id == resume_id,
                Resume.deleted_at.is_(None),
                Resume.workflow_disposition.in_(WORKBENCH_VISIBLE_DISPOSITIONS),
                ResumeParseRun.parse_run_id == parse_run_id,
                ResumeParseRun.status == ResumeParseStatus.SUCCEEDED.value,
                ResumeReview.status == ResumeReviewStatus.CONFIRMED.value,
            )
            .limit(1)
        )
        if for_update:
            statement = statement.with_for_update(of=ResumeParseRun)
        return await self._session.scalar(statement)

    async def get_review(self, parse_run_id: str) -> ResumeReview | None:
        return await self._session.scalar(
            select(ResumeReview).where(ResumeReview.parse_run_id == parse_run_id)
        )

    async def get_succeeded_run(
        self,
        resume_id: str,
        parse_run_id: str,
        *,
        for_update: bool = False,
    ) -> ResumeParseRun | None:
        """Load one exact successful parse run without selecting a newer run."""

        statement = (
            select(ResumeParseRun)
            .join(Resume, Resume.resume_id == ResumeParseRun.resume_id)
            .where(
                Resume.resume_id == resume_id,
                Resume.deleted_at.is_(None),
                ResumeParseRun.resume_id == resume_id,
                ResumeParseRun.parse_run_id == parse_run_id,
                ResumeParseRun.status == ResumeParseStatus.SUCCEEDED.value,
            )
        )
        if for_update:
            statement = statement.with_for_update(of=ResumeParseRun)
        return await self._session.scalar(statement)

    async def list_run_skills(self, parse_run_id: str) -> list[ResumeRunSkill]:
        values = await self._session.scalars(
            select(ResumeRunSkill)
            .where(ResumeRunSkill.parse_run_id == parse_run_id)
            .order_by(ResumeRunSkill.source_skill_index)
        )
        return list(values)

    async def resolve_canonical_skills(
        self, normalized_names: list[str]
    ) -> dict[str, Skill]:
        if not normalized_names:
            return {}
        active = Skill.status != ReviewStatus.ARCHIVED.value
        canonical = (
            await self._session.scalars(
                select(Skill).where(Skill.normalized_name.in_(normalized_names), active)
            )
        ).all()
        resolved = {skill.normalized_name: skill for skill in canonical}
        aliases = (
            await self._session.execute(
                select(SkillAlias.normalized_alias, Skill)
                .join(Skill, Skill.skill_id == SkillAlias.skill_id)
                .where(SkillAlias.normalized_alias.in_(normalized_names), active)
            )
        ).all()
        for normalized_alias, skill in aliases:
            resolved.setdefault(normalized_alias, skill)
        return resolved

    async def get_candidate_evidence_run(
        self,
        parse_run_id: str,
        *,
        builder_version: str,
    ) -> CandidateEvidenceBuildRun | None:
        return await self._session.scalar(
            select(CandidateEvidenceBuildRun).where(
                CandidateEvidenceBuildRun.resume_parse_run_id == parse_run_id,
                CandidateEvidenceBuildRun.builder_version == builder_version,
            )
        )

    async def list_mappings(
        self, resume_skill_ids: list[str]
    ) -> list[ResumeJobSkillMapping]:
        if not resume_skill_ids:
            return []
        values = await self._session.scalars(
            select(ResumeJobSkillMapping)
            .where(
                ResumeJobSkillMapping.resume_skill_id.in_(resume_skill_ids),
                ResumeJobSkillMapping.is_active.is_(True),
            )
            .order_by(
                ResumeJobSkillMapping.resume_skill_id,
                ResumeJobSkillMapping.job_skill_id,
            )
        )
        return list(values)

    async def list_skill_catalog(self) -> list[ResumeSkillCatalogEntry]:
        rows = (
            await self._session.execute(
                select(ResumeSkill, ResumeSkillAlias)
                .outerjoin(
                    ResumeSkillAlias,
                    ResumeSkillAlias.resume_skill_id == ResumeSkill.resume_skill_id,
                )
                .where(ResumeSkill.is_active.is_(True))
                .order_by(ResumeSkill.resume_skill_id, ResumeSkillAlias.alias_id)
            )
        ).all()
        skills_by_id: dict[str, ResumeSkill] = {}
        aliases_by_id: dict[str, list[tuple[str, str]]] = {}
        for skill, alias in rows:
            skills_by_id[skill.resume_skill_id] = skill
            aliases = aliases_by_id.setdefault(skill.resume_skill_id, [])
            if alias is not None:
                aliases.append((alias.alias, alias.normalized_alias))
        return [
            ResumeSkillCatalogEntry(
                resume_skill_id=skill_id,
                name=skill.name,
                normalized_name=skill.normalized_name,
                category=skill.category,
                aliases=tuple(aliases_by_id[skill_id]),
            )
            for skill_id, skill in skills_by_id.items()
        ]

    async def list_skill_relations(self) -> list[ResumeSkillRelationEntry]:
        values = await self._session.scalars(
            select(ResumeSkillRelation)
            .where(ResumeSkillRelation.is_active.is_(True))
            .order_by(
                ResumeSkillRelation.source_skill_id,
                ResumeSkillRelation.target_skill_id,
                ResumeSkillRelation.relation_type,
            )
        )
        return [
            ResumeSkillRelationEntry(
                source_skill_id=value.source_skill_id,
                target_skill_id=value.target_skill_id,
                relation_type=value.relation_type,
            )
            for value in values
        ]

    async def get_resume_skill_for_update(
        self, resume_skill_id: str
    ) -> ResumeSkill | None:
        return await self._session.scalar(
            select(ResumeSkill)
            .where(ResumeSkill.resume_skill_id == resume_skill_id)
            .with_for_update()
        )

    async def get_or_create_auto_skill(
        self,
        *,
        resume_skill_id: str,
        name: str,
        normalized_name: str,
        category: str,
    ) -> ResumeSkill:
        skills = await self.get_or_create_auto_skills(
            (
                ResumeAutoSkillProposal(
                    resume_skill_id=resume_skill_id,
                    name=name,
                    normalized_name=normalized_name,
                    category=category,
                ),
            )
        )
        return skills[normalized_name]

    async def get_or_create_auto_skills(
        self,
        proposals: Sequence[ResumeAutoSkillProposal],
    ) -> dict[str, ResumeSkill]:
        proposals_by_name: dict[str, ResumeAutoSkillProposal] = {}
        for proposal in proposals:
            proposals_by_name.setdefault(proposal.normalized_name, proposal)
        if not proposals_by_name:
            return {}

        workspace_id = get_workspace_scope(self._session)
        normalized_names = tuple(sorted(proposals_by_name))
        proposal_values = [
            {
                "resume_skill_id": proposal.resume_skill_id,
                "workspace_id": workspace_id,
                "name": proposal.name,
                "normalized_name": proposal.normalized_name,
                "category": proposal.category,
                "source": "resume_extraction_auto",
                "is_active": True,
            }
            for proposal in (
                proposals_by_name[name] for name in normalized_names
            )
        ]
        if is_mysql(self._session):
            await self._session.execute(
                mysql_insert(ResumeSkill)
                .prefix_with("IGNORE")
                .values(proposal_values)
            )
        else:
            await self._session.execute(
                postgresql_insert(ResumeSkill)
                .values(proposal_values)
                .on_conflict_do_nothing(
                    index_elements=[
                        ResumeSkill.workspace_id,
                        ResumeSkill.normalized_name,
                    ]
                )
            )
        skill_rows = (
            await self._session.scalars(
                select(ResumeSkill)
                .where(ResumeSkill.normalized_name.in_(normalized_names))
                .with_for_update()
            )
        ).all()
        skills_by_name = {skill.normalized_name: skill for skill in skill_rows}
        missing_names = tuple(
            name for name in normalized_names if name not in skills_by_name
        )
        if missing_names:
            raise RuntimeError(
                "自动创建简历技能后无法读取技能记录: " + ", ".join(missing_names)
            )
        return skills_by_name

    async def hard_delete(self, resume: Resume) -> None:
        await self._session.delete(resume)
        await self._session.flush()

    async def claim_next(
        self, *, worker_id: str, lease_seconds: float
    ) -> ResumeParseClaim | None:
        now = datetime.now(UTC)
        row = (
            await self._session.execute(
                select(ResumeParseRun, Resume)
                .join(Resume, Resume.resume_id == ResumeParseRun.resume_id)
                .where(
                    Resume.deleted_at.is_(None),
                    or_(
                        ResumeParseRun.status == ResumeParseStatus.PENDING.value,
                        and_(
                            ResumeParseRun.status == ResumeParseStatus.RUNNING.value,
                            or_(
                                ResumeParseRun.locked_until.is_(None),
                                ResumeParseRun.locked_until <= now,
                            ),
                        ),
                    ),
                )
                .order_by(ResumeParseRun.created_at, ResumeParseRun.parse_run_id)
                .with_for_update(skip_locked=True, of=ResumeParseRun)
                .limit(1)
            )
        ).first()
        if row is None:
            return None
        run, resume = row
        transition_resume_parse_run(
            run,
            status=ResumeParseStatus.RUNNING,
            stage=ResumeParseStage.SOURCE_LOADING,
            progress=Decimal("0.0500"),
            completed_stages=[ResumeParseStage.QUEUED.value],
            changed_at=now,
        )
        run.attempt_count += 1
        run.locked_by = worker_id
        run.locked_until = now + timedelta(seconds=lease_seconds)
        run.started_at = run.started_at or now
        run.error_code = None
        run.error_message = None
        await self._session.flush()
        return ResumeParseClaim(
            parse_run_id=run.parse_run_id,
            resume_id=resume.resume_id,
            attempt_count=run.attempt_count,
            object_key=run.source_object_key,
            file_name=run.source_file_name,
            media_type=run.source_content_type,
            workspace_id=run.workspace_id or DEFAULT_WORKSPACE_ID,
            target_job_id=getattr(run, "target_job_id", None),
            normalize_skills=(getattr(run, "normalize_skills", None) is not False),
            hallucination_guard=(
                getattr(run, "hallucination_guard", None) is not False
            ),
            request_variant=getattr(run, "request_variant", None) or "",
            file_sha256=run.source_file_sha256,
            file_size=run.source_file_size,
        )

    async def lock_claim(self, parse_run_id: str) -> ResumeParseRun | None:
        return await self._session.scalar(
            select(ResumeParseRun)
            .where(ResumeParseRun.parse_run_id == parse_run_id)
            .with_for_update()
        )

    async def renew_claim(
        self,
        *,
        parse_run_id: str,
        worker_id: str,
        attempt_count: int,
        lease_seconds: float,
    ) -> bool:
        run = await self.lock_claim(parse_run_id)
        if not _owns_claim(run, worker_id, attempt_count):
            return False
        run.locked_until = datetime.now(UTC) + timedelta(seconds=lease_seconds)
        await self._session.flush()
        return True

    async def advance_claim_stage(
        self,
        *,
        parse_run_id: str,
        worker_id: str,
        attempt_count: int,
        stage: ResumeParseStage,
        progress: Decimal,
        completed_stages: Sequence[str],
    ) -> bool:
        """Persist one monotonic processing-stage update owned by this claim.

        A row lock serializes this update with lease recovery, archival and terminal
        writes.  ``False`` means the caller no longer owns the claim or attempted
        to move the same claim backwards; no state is changed in either case.
        """

        run = await self.lock_claim(parse_run_id)
        if not _owns_claim(run, worker_id, attempt_count):
            return False

        target_index = _RESUME_PROCESSING_STAGE_INDEX.get(stage.value)
        current_index = _RESUME_PROCESSING_STAGE_INDEX.get(run.stage)
        if target_index is None or current_index is None:
            return False

        expected_completed = list(RESUME_PARSE_PROCESSING_STAGES[:target_index])
        requested_completed = list(completed_stages)
        current_completed = list(run.completed_stages or [])
        if (
            target_index < current_index
            or progress < run.progress
            or requested_completed != expected_completed
            or not set(current_completed).issubset(requested_completed)
        ):
            return False

        if (
            target_index == current_index
            and progress == run.progress
            and requested_completed == current_completed
        ):
            return True

        transition_resume_parse_run(
            run,
            status=ResumeParseStatus.RUNNING,
            stage=stage,
            progress=progress,
            completed_stages=requested_completed,
        )
        await self._session.flush()
        return True

    async def delete_run_skills(self, parse_run_id: str) -> None:
        await self._session.execute(
            delete(ResumeRunSkill).where(ResumeRunSkill.parse_run_id == parse_run_id)
        )


def _owns_claim(
    run: ResumeParseRun | None,
    worker_id: str,
    attempt_count: int,
) -> TypeGuard[ResumeParseRun]:
    return bool(
        run is not None
        and run.status == ResumeParseStatus.RUNNING.value
        and run.locked_by == worker_id
        and run.attempt_count == attempt_count
    )


__all__ = [
    "ResumeAutoSkillProposal",
    "ResumeParseClaim",
    "ResumeRepository",
    "ResumeSummaryRow",
    "_owns_claim",
]
