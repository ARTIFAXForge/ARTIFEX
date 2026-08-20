from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import TypeGuard

from sqlalchemy import and_, delete, func, or_, select, update
from sqlalchemy.dialects.postgresql import insert as postgresql_insert
from sqlalchemy.ext.asyncio import AsyncSession

from artifex.models.resume import (
    Resume,
    ResumeJobSkillMapping,
    ResumeParseRun,
    ResumeParseStatus,
    ResumeRunSkill,
    ResumeSkill,
    ResumeSkillAlias,
    ResumeSkillRelation,
    ResumeSkillReviewCandidate,
)
from artifex.storage.postgres.workspace_scope import get_workspace_scope
from artifex.models.base import DEFAULT_WORKSPACE_ID
from artifex.ontology.resume_skill import (
    ResumeSkillCatalogEntry,
    ResumeSkillRelationEntry,
)


@dataclass(frozen=True, slots=True)
class ResumeParseClaim:
    parse_run_id: str
    resume_id: str
    attempt_count: int
    object_key: str
    file_name: str
    media_type: str
    workspace_id: str = DEFAULT_WORKSPACE_ID


@dataclass(frozen=True, slots=True)
class ResumeSkillReviewCandidateState:
    candidate_id: str
    status: str
    approved_resume_skill_id: str | None


@dataclass(frozen=True, slots=True)
class ResumeSkillReviewCandidateRow:
    candidate: ResumeSkillReviewCandidate
    occurrence_count: int


@dataclass(frozen=True, slots=True)
class ResumeSkillCandidateEvidenceRow:
    run_skill: ResumeRunSkill
    parse_run: ResumeParseRun


class ResumeRepository:
    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    def add_resume(self, resume: Resume) -> None:
        self._session.add(resume)

    def add_parse_run(self, run: ResumeParseRun) -> None:
        self._session.add(run)

    def add_run_skills(self, skills: list[ResumeRunSkill]) -> None:
        self._session.add_all(skills)

    async def flush(self) -> None:
        await self._session.flush()

    async def get_active(self, resume_id: str) -> Resume | None:
        return await self._session.scalar(
            select(Resume).where(
                Resume.resume_id == resume_id,
                Resume.deleted_at.is_(None),
            )
        )

    async def get_for_update(self, resume_id: str) -> Resume | None:
        return await self._session.scalar(
            select(Resume)
            .where(Resume.resume_id == resume_id)
            .with_for_update()
        )

    async def get_latest_run(self, resume_id: str) -> ResumeParseRun | None:
        return await self._session.scalar(
            select(ResumeParseRun)
            .where(ResumeParseRun.resume_id == resume_id)
            .order_by(ResumeParseRun.run_no.desc())
            .limit(1)
        )

    async def list_run_skills(self, parse_run_id: str) -> list[ResumeRunSkill]:
        values = await self._session.scalars(
            select(ResumeRunSkill)
            .where(ResumeRunSkill.parse_run_id == parse_run_id)
            .order_by(ResumeRunSkill.source_skill_index)
        )
        return list(values)

    async def list_mappings(
        self, resume_skill_ids: list[str]
    ) -> list[ResumeJobSkillMapping]:
        if not resume_skill_ids:
            return []
        values = await self._session.scalars(
            select(ResumeJobSkillMapping).where(
                ResumeJobSkillMapping.resume_skill_id.in_(resume_skill_ids),
                ResumeJobSkillMapping.is_active.is_(True),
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

    async def upsert_review_candidate(
        self,
        *,
        candidate_id: str,
        proposed_name: str,
        normalized_name: str,
        proposed_category: str | None,
        confidence: float,
    ) -> ResumeSkillReviewCandidateState:
        workspace_id = get_workspace_scope(self._session)
        insert_statement = postgresql_insert(ResumeSkillReviewCandidate).values(
            candidate_id=candidate_id,
            workspace_id=workspace_id,
            proposed_name=proposed_name,
            normalized_name=normalized_name,
            proposed_category=proposed_category,
            confidence=confidence,
            status="pending",
        )
        statement = insert_statement.on_conflict_do_update(
            index_elements=[
                ResumeSkillReviewCandidate.workspace_id,
                ResumeSkillReviewCandidate.normalized_name,
            ],
            set_={
                "proposed_category": func.coalesce(
                    ResumeSkillReviewCandidate.proposed_category,
                    insert_statement.excluded.proposed_category,
                ),
                "confidence": func.greatest(
                    ResumeSkillReviewCandidate.confidence,
                    insert_statement.excluded.confidence,
                ),
                "updated_at": func.now(),
            },
        ).returning(
            ResumeSkillReviewCandidate.candidate_id,
            ResumeSkillReviewCandidate.status,
            ResumeSkillReviewCandidate.approved_resume_skill_id,
        )
        row = (await self._session.execute(statement)).one()
        return ResumeSkillReviewCandidateState(
            candidate_id=row.candidate_id,
            status=row.status,
            approved_resume_skill_id=row.approved_resume_skill_id,
        )

    async def list_review_candidates(
        self,
        *,
        page: int,
        page_size: int,
        status: str | None,
    ) -> tuple[list[ResumeSkillReviewCandidateRow], int]:
        filters = []
        if status is not None:
            filters.append(ResumeSkillReviewCandidate.status == status)
        occurrence_count = (
            select(func.count(ResumeRunSkill.resume_run_skill_id))
            .where(
                ResumeRunSkill.review_candidate_id
                == ResumeSkillReviewCandidate.candidate_id
            )
            .correlate(ResumeSkillReviewCandidate)
            .scalar_subquery()
        )
        total = await self._session.scalar(
            select(func.count()).select_from(ResumeSkillReviewCandidate).where(*filters)
        )
        rows = (
            await self._session.execute(
                select(
                    ResumeSkillReviewCandidate,
                    occurrence_count.label("occurrence_count"),
                )
                .where(*filters)
                .order_by(
                    ResumeSkillReviewCandidate.created_at.desc(),
                    ResumeSkillReviewCandidate.candidate_id,
                )
                .offset((page - 1) * page_size)
                .limit(page_size)
            )
        ).all()
        return (
            [
                ResumeSkillReviewCandidateRow(
                    candidate=candidate,
                    occurrence_count=int(count or 0),
                )
                for candidate, count in rows
            ],
            int(total or 0),
        )

    async def list_candidate_evidence(
        self,
        candidate_id: str,
        *,
        limit: int = 5,
    ) -> list[ResumeSkillCandidateEvidenceRow]:
        rows = (
            await self._session.execute(
                select(ResumeRunSkill, ResumeParseRun)
                .join(
                    ResumeParseRun,
                    ResumeParseRun.parse_run_id == ResumeRunSkill.parse_run_id,
                )
                .where(ResumeRunSkill.review_candidate_id == candidate_id)
                .order_by(
                    ResumeRunSkill.created_at.desc(),
                    ResumeRunSkill.resume_run_skill_id,
                )
                .limit(limit)
            )
        ).all()
        return [
            ResumeSkillCandidateEvidenceRow(run_skill=run_skill, parse_run=parse_run)
            for run_skill, parse_run in rows
        ]

    async def count_candidate_occurrences(self, candidate_id: str) -> int:
        value = await self._session.scalar(
            select(func.count(ResumeRunSkill.resume_run_skill_id)).where(
                ResumeRunSkill.review_candidate_id == candidate_id
            )
        )
        return int(value or 0)

    async def get_review_candidate_for_update(
        self, candidate_id: str
    ) -> ResumeSkillReviewCandidate | None:
        return await self._session.scalar(
            select(ResumeSkillReviewCandidate)
            .where(ResumeSkillReviewCandidate.candidate_id == candidate_id)
            .with_for_update()
        )

    async def get_skill_by_normalized_name(
        self, normalized_name: str
    ) -> ResumeSkill | None:
        return await self._session.scalar(
            select(ResumeSkill).where(ResumeSkill.normalized_name == normalized_name)
        )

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
        insert_statement = (
            postgresql_insert(ResumeSkill)
            .values(
                resume_skill_id=resume_skill_id,
                name=name,
                normalized_name=normalized_name,
                category=category,
                source="resume_extraction_auto",
                is_active=True,
            )
            .on_conflict_do_nothing(
                index_elements=[
                    ResumeSkill.workspace_id,
                    ResumeSkill.normalized_name,
                ]
            )
            .returning(ResumeSkill.resume_skill_id)
        )
        created_id = await self._session.scalar(insert_statement)
        lookup = (
            ResumeSkill.resume_skill_id == created_id
            if created_id is not None
            else ResumeSkill.normalized_name == normalized_name
        )
        skill = await self._session.scalar(
            select(ResumeSkill).where(lookup).with_for_update()
        )
        if skill is None:
            raise RuntimeError(
                "自动创建简历技能后无法读取技能记录: " f"{normalized_name}"
            )
        return skill

    def add_skill(self, skill: ResumeSkill) -> None:
        self._session.add(skill)

    def add_skill_aliases(self, aliases: list[ResumeSkillAlias]) -> None:
        self._session.add_all(aliases)

    async def resolve_review_candidate_occurrences(
        self,
        *,
        candidate_id: str,
        resume_skill_id: str,
        category: str,
    ) -> int:
        result = await self._session.execute(
            update(ResumeRunSkill)
            .where(ResumeRunSkill.review_candidate_id == candidate_id)
            .values(
                resume_skill_id=resume_skill_id,
                extracted_category=category,
                resolution_status="resolved",
                resolution_method="manual_review",
            )
        )
        return int(result.rowcount or 0)

    async def reject_review_candidate_occurrences(self, candidate_id: str) -> int:
        result = await self._session.execute(
            update(ResumeRunSkill)
            .where(ResumeRunSkill.review_candidate_id == candidate_id)
            .values(
                resume_skill_id=None,
                resolution_status="unresolved",
                resolution_method=None,
            )
        )
        return int(result.rowcount or 0)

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
                            ResumeParseRun.locked_until < now,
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
        run.status = ResumeParseStatus.RUNNING.value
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
            object_key=resume.object_key,
            file_name=resume.original_file_name,
            media_type=resume.detected_content_type,
            workspace_id=resume.workspace_id or DEFAULT_WORKSPACE_ID,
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

    async def resolve_skill(
        self, normalized_name: str
    ) -> tuple[ResumeSkill | None, str | None, bool]:
        exact = await self._session.scalar(
            select(ResumeSkill).where(
                ResumeSkill.normalized_name == normalized_name,
                ResumeSkill.is_active.is_(True),
            )
        )
        if exact is not None:
            return exact, "exact_name", False

        aliases = list(
            await self._session.scalars(
                select(ResumeSkill)
                .join(
                    ResumeSkillAlias,
                    ResumeSkillAlias.resume_skill_id == ResumeSkill.resume_skill_id,
                )
                .where(
                    ResumeSkillAlias.normalized_alias == normalized_name,
                    ResumeSkill.is_active.is_(True),
                )
                .order_by(ResumeSkill.resume_skill_id)
            )
        )
        unique = {skill.resume_skill_id: skill for skill in aliases}
        if len(unique) == 1:
            return next(iter(unique.values())), "alias", False
        return None, None, len(unique) > 1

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
    "ResumeParseClaim",
    "ResumeRepository",
    "ResumeSkillCandidateEvidenceRow",
    "_owns_claim",
]
