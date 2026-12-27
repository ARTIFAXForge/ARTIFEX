from __future__ import annotations

from dataclasses import dataclass, field
from decimal import Decimal
import re

from sqlalchemy import and_, case, func, or_, select, text, tuple_
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import joinedload, selectinload

from artifex.models.data_source import DataSource
from artifex.models.enums import (
    JobLevel,
    RequirementType,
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
    JobVersionSource,
)
from artifex.models.graph_projection import (
    GraphProjectionState,
    GraphProjectionStatus,
)
from artifex.models.occupation_field import OccupationField
from artifex.models.raw_job_posting import RawJobPosting
from artifex.models.skill import Skill, SkillAlias
from artifex.storage.postgres.sql_dialect import acquire_transaction_locks, is_mysql
from artifex.storage.postgres.workspace_scope import get_workspace_scope


_LOCK_JOB_ID = text(
    "SELECT pg_advisory_xact_lock(hashtextextended('job-id:' || :job_id, 0))"
)
_JOB_SEARCH_TERM = re.compile(r"[a-z0-9][a-z0-9.+#_-]*|[\u3400-\u9fff]+", re.I)
_MAX_JOB_SEARCH_TERMS = 8


def _display_published_at_expression():
    """Return the JD publication date exposed by the jobs read model.

    Imported jobs have a source publication date on ``raw_job_postings``.
    ``job_versions.published_at`` is the internal version-publication time, so
    it must remain separate from the date shown to users.
    """

    source_published_at = (
        select(func.max(RawJobPosting.published_at))
        .select_from(JobVersionSource)
        .join(
            RawJobPosting,
            RawJobPosting.raw_posting_id == JobVersionSource.raw_posting_id,
        )
        .where(JobVersionSource.job_version_id == JobVersion.job_version_id)
        .correlate(JobVersion)
        .scalar_subquery()
    )
    source_exists = (
        select(JobVersionSource.raw_posting_id)
        .where(JobVersionSource.job_version_id == JobVersion.job_version_id)
        .correlate(JobVersion)
        .exists()
    )
    return case(
        (source_exists, source_published_at),
        else_=JobVersion.published_at,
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
    published_at: object | None = None


@dataclass(frozen=True, slots=True)
class JobDetailRow:
    job: Job
    version: JobVersion
    published_at: object | None = None


@dataclass(frozen=True, slots=True)
class JobSkillCountRow:
    version: int
    required_count: int
    preferred_count: int


@dataclass(frozen=True, slots=True)
class JobSourceRow:
    source_id: str
    source_name: str
    source_type: str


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
    ecosystem_evidence_ids: list[str] = field(default_factory=list)
    ecosystem_skill_candidate_ids: list[str] = field(default_factory=list)


@dataclass(frozen=True, slots=True)
class JobSearchCandidateRow:
    job_id: str
    job_version_id: str
    job_number: str
    job_name: str
    normalized_name: str
    field: str
    field_name: str
    level: str
    status: str
    version: int
    definition: str
    confidence: float
    updated_at: object


@dataclass(frozen=True, slots=True)
class JobSearchSkillRow:
    job_version_id: str
    skill_id: str
    skill_name: str
    requirement_type: str
    weight: float
    confidence: float
    total_count: int


@dataclass(frozen=True, slots=True)
class JobSearchTextRow:
    job_version_id: str
    content: str
    total_count: int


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
            filters.append(JobVersion.job_name.ilike(f"%{keyword}%"))
        if field is not None:
            filters.append(Job.field == field)
        if level is not None:
            filters.append(Job.level == level.value)
        if status is not None:
            filters.append(Job.status == status.value)

        version_join = JobVersion.job_id == Job.job_id
        version_filter = JobVersion.version == Job.current_version

        stmt_base = (
            select(
                Job,
                JobVersion,
                _display_published_at_expression().label("published_at"),
            )
            .join(JobVersion, version_join)
            .where(version_filter, *filters)
        )

        total = await self._session.scalar(
            select(func.count()).select_from(stmt_base.subquery())
        )

        result = await self._session.execute(
            stmt_base.order_by(Job.updated_at.desc(), Job.job_id.desc())
            .offset((page - 1) * page_size)
            .limit(page_size)
        )

        rows: list[JobSummaryRow] = []
        for job, version, published_at in result.all():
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
                    published_at=published_at,
                )
            )

        return rows, int(total or 0)

    async def get_active_skills_by_ids(
        self,
        skill_ids: tuple[str, ...],
    ) -> dict[str, Skill]:
        if not skill_ids:
            return {}
        rows = (
            await self._session.scalars(
                select(Skill).where(
                    Skill.skill_id.in_(skill_ids),
                    Skill.status != ReviewStatus.ARCHIVED.value,
                )
            )
        ).all()
        return {row.skill_id: row for row in rows}

    async def get_active_field_codes(
        self,
        field_codes: tuple[str, ...],
    ) -> tuple[str, ...]:
        if not field_codes:
            return ()
        rows = await self._session.scalars(
            select(OccupationField.code)
            .where(
                OccupationField.code.in_(field_codes),
                OccupationField.status != ReviewStatus.ARCHIVED.value,
            )
            .order_by(OccupationField.code)
        )
        return tuple(rows.all())

    async def find_active_field_codes(self, query: str) -> tuple[str, ...]:
        pattern = f"%{_escape_like(query)}%"
        rows = await self._session.scalars(
            select(OccupationField.code)
            .where(
                OccupationField.status != ReviewStatus.ARCHIVED.value,
                or_(
                    OccupationField.code.ilike(pattern, escape="\\"),
                    OccupationField.display_name.ilike(pattern, escape="\\"),
                ),
            )
            .order_by(OccupationField.code)
        )
        return tuple(rows.all())

    async def published_graph_is_complete(self) -> bool:
        """Return true only when every published Job head has a synced graph."""

        stale_job = (
            select(Job.job_id)
            .join(
                JobVersion,
                and_(
                    JobVersion.job_id == Job.job_id,
                    JobVersion.version == Job.published_version,
                ),
            )
            .outerjoin(
                GraphProjectionState,
                and_(
                    GraphProjectionState.workspace_id == Job.workspace_id,
                    GraphProjectionState.resource_type == "job",
                    GraphProjectionState.resource_id == Job.job_id,
                ),
            )
            .where(
                Job.status == ReviewStatus.PUBLISHED.value,
                Job.published_version.is_not(None),
                JobVersion.review_status == ReviewStatus.PUBLISHED.value,
                or_(
                    GraphProjectionState.state_id.is_(None),
                    GraphProjectionState.status != GraphProjectionStatus.SYNCED.value,
                    GraphProjectionState.synced_revision_no
                    != GraphProjectionState.desired_revision_no,
                    GraphProjectionState.desired_revision_id.is_(None),
                    GraphProjectionState.desired_revision_id
                    != JobVersion.job_version_id,
                ),
            )
            .limit(1)
        )
        return (await self._session.scalar(stale_job)) is None

    async def search_published_candidates(
        self,
        *,
        job_ids: tuple[str, ...],
        normalized_name_query: str | None,
        field_codes: tuple[str, ...],
        levels: tuple[str, ...],
        skill_ids: tuple[str, ...],
        skill_match: str,
        skill_requirement: str,
        limit: int,
        candidate_pairs: tuple[tuple[str, str], ...] | None = None,
    ) -> list[JobSearchCandidateRow]:
        """Search published heads without COUNT/OFFSET or per-row loading."""

        if candidate_pairs == ():
            return []

        filters = [
            Job.status == ReviewStatus.PUBLISHED.value,
            Job.published_version.is_not(None),
            JobVersion.version == Job.published_version,
            JobVersion.review_status == ReviewStatus.PUBLISHED.value,
        ]
        if candidate_pairs is not None:
            filters.append(
                tuple_(Job.job_id, JobVersion.job_version_id).in_(candidate_pairs)
            )
        if job_ids:
            filters.append(Job.job_id.in_(job_ids))
        name_terms: tuple[str, ...] = ()
        mysql = is_mysql(self._session)
        if normalized_name_query is not None:
            name_terms = _job_search_terms(normalized_name_query)

            def matches_name(column):
                predicates = [
                    column.ilike(
                        f"%{_escape_like(normalized_name_query)}%",
                        escape="\\",
                    ),
                    *(
                        []
                        if mysql
                        else [column.op("%")(normalized_name_query)]
                    ),
                    *(
                        column.ilike(f"%{_escape_like(term)}%", escape="\\")
                        for term in name_terms
                    ),
                ]
                return or_(*predicates)

            name_matches = (
                select(Job.job_id.label("job_id"))
                .where(matches_name(Job.normalized_name))
                .union(
                    select(JobVersion.job_id.label("job_id")).where(
                        matches_name(JobVersion.job_name)
                    )
                )
                .cte("job_name_matches")
                .prefix_with("MATERIALIZED", dialect="postgresql")
            )
            filters.append(Job.job_id.in_(select(name_matches.c.job_id)))
        if field_codes:
            filters.append(Job.field.in_(field_codes))
        if levels:
            filters.append(Job.level.in_(levels))
        if skill_ids:
            skill_filters = [JobVersionSkill.skill_id.in_(skill_ids)]
            if skill_requirement != "any":
                skill_filters.append(
                    JobVersionSkill.requirement_type == skill_requirement
                )
            eligible_versions = (
                select(JobVersionSkill.job_version_id)
                .where(*skill_filters)
                .group_by(JobVersionSkill.job_version_id)
            )
            if skill_match == "all":
                eligible_versions = eligible_versions.having(
                    func.count(func.distinct(JobVersionSkill.skill_id))
                    == len(skill_ids)
                )
            filters.append(JobVersion.job_version_id.in_(eligible_versions))

        ordering = (
            [
                JobVersion.published_at.is_(None).asc(),
                JobVersion.published_at.desc(),
                Job.job_id,
            ]
            if is_mysql(self._session)
            else [
                JobVersion.published_at.desc().nullslast(),
                Job.job_id,
            ]
        )
        if normalized_name_query is not None:
            prefix = f"{_escape_like(normalized_name_query)}%"
            name_rank = case(
                (Job.normalized_name == normalized_name_query, 0),
                (
                    Job.normalized_name.ilike(prefix, escape="\\"),
                    1,
                ),
                else_=2,
            )
            ordering.insert(0, name_rank)
            if name_terms:
                matched_term_count = sum(
                    case(
                        (
                            or_(
                                Job.normalized_name.ilike(
                                    f"%{_escape_like(term)}%",
                                    escape="\\",
                                ),
                                JobVersion.job_name.ilike(
                                    f"%{_escape_like(term)}%",
                                    escape="\\",
                                ),
                            ),
                            1,
                        ),
                        else_=0,
                    )
                    for term in name_terms
                )
                ordering.insert(1, matched_term_count.desc())
            if not mysql:
                ordering.insert(
                    2 if name_terms else 1,
                    func.similarity(Job.normalized_name, normalized_name_query).desc(),
                )
        statement = (
            select(
                Job.job_id.label("job_id"),
                JobVersion.job_version_id.label("job_version_id"),
                Job.job_number.label("job_number"),
                JobVersion.job_name.label("job_name"),
                Job.normalized_name.label("normalized_name"),
                Job.field.label("field"),
                OccupationField.display_name.label("field_name"),
                Job.level.label("level"),
                Job.status.label("status"),
                JobVersion.version.label("version"),
                JobVersion.definition.label("definition"),
                JobVersion.confidence.label("confidence"),
                Job.updated_at.label("updated_at"),
            )
            .join(JobVersion, JobVersion.job_id == Job.job_id)
            .outerjoin(
                OccupationField,
                and_(
                    OccupationField.workspace_id == Job.workspace_id,
                    OccupationField.code == Job.field,
                ),
            )
            .where(*filters)
            .order_by(*ordering)
            .limit(limit)
        )
        mappings = (await self._session.execute(statement)).mappings().all()
        return [
            JobSearchCandidateRow(
                job_id=str(row["job_id"]),
                job_version_id=str(row["job_version_id"]),
                job_number=str(row["job_number"]),
                job_name=str(row["job_name"]),
                normalized_name=str(row["normalized_name"]),
                field=str(row["field"]),
                field_name=str(row["field_name"] or row["field"]),
                level=str(row["level"]),
                status=str(row["status"]),
                version=int(row["version"]),
                definition=str(row["definition"]),
                confidence=float(row["confidence"]),
                updated_at=row["updated_at"],
            )
            for row in mappings
        ]

    async def list_published_field_jobs(
        self,
        *,
        field_code: str,
        limit: int,
    ) -> tuple[list[JobSearchCandidateRow], int]:
        """Load a bounded field graph job page from authoritative published heads."""

        total = await self._session.scalar(
            select(func.count())
            .select_from(Job)
            .join(JobVersion, JobVersion.job_id == Job.job_id)
            .where(
                Job.field == field_code,
                Job.status == ReviewStatus.PUBLISHED.value,
                Job.published_version.is_not(None),
                JobVersion.version == Job.published_version,
                JobVersion.review_status == ReviewStatus.PUBLISHED.value,
            )
        )
        rows = await self.search_published_candidates(
            job_ids=(),
            normalized_name_query=None,
            field_codes=(field_code,),
            levels=(),
            skill_ids=(),
            skill_match="any",
            skill_requirement="any",
            limit=limit,
        )
        return rows, int(total or 0)

    async def list_search_skills(
        self,
        job_version_ids: tuple[str, ...],
        *,
        per_job_limit: int,
    ) -> tuple[JobSearchSkillRow, ...]:
        if not job_version_ids:
            return ()
        requirement_rank = case(
            (
                JobVersionSkill.requirement_type == RequirementType.REQUIRED.value,
                0,
            ),
            else_=1,
        )
        ranked = (
            select(
                JobVersionSkill.job_version_id.label("job_version_id"),
                JobVersionSkill.skill_id.label("skill_id"),
                Skill.name.label("skill_name"),
                JobVersionSkill.requirement_type.label("requirement_type"),
                JobVersionSkill.weight.label("weight"),
                JobVersionSkill.confidence.label("confidence"),
                func.row_number()
                .over(
                    partition_by=JobVersionSkill.job_version_id,
                    order_by=(
                        requirement_rank,
                        JobVersionSkill.weight.desc(),
                        Skill.normalized_name,
                        Skill.skill_id,
                    ),
                )
                .label("position"),
                func.count()
                .over(partition_by=JobVersionSkill.job_version_id)
                .label("total_count"),
            )
            .join(Skill, Skill.skill_id == JobVersionSkill.skill_id)
            .where(
                JobVersionSkill.job_version_id.in_(job_version_ids),
                Skill.status == ReviewStatus.PUBLISHED.value,
                Skill.merged_into_skill_id.is_(None),
            )
            .subquery()
        )
        rows = (
            (
                await self._session.execute(
                    select(ranked)
                    .where(ranked.c.position <= per_job_limit)
                    .order_by(ranked.c.job_version_id, ranked.c.position)
                )
            )
            .mappings()
            .all()
        )
        return tuple(
            JobSearchSkillRow(
                job_version_id=str(row["job_version_id"]),
                skill_id=str(row["skill_id"]),
                skill_name=str(row["skill_name"]),
                requirement_type=str(row["requirement_type"]),
                weight=float(row["weight"]),
                confidence=float(row["confidence"]),
                total_count=int(row["total_count"]),
            )
            for row in rows
        )

    async def list_search_responsibilities(
        self,
        job_version_ids: tuple[str, ...],
        *,
        per_job_limit: int,
    ) -> tuple[JobSearchTextRow, ...]:
        return await self._list_search_text(
            JobResponsibility,
            JobResponsibility.content,
            JobResponsibility.sort_order,
            job_version_ids,
            per_job_limit=per_job_limit,
        )

    async def list_search_scenarios(
        self,
        job_version_ids: tuple[str, ...],
        *,
        per_job_limit: int,
    ) -> tuple[JobSearchTextRow, ...]:
        return await self._list_search_text(
            JobScenario,
            JobScenario.content,
            JobScenario.sort_order,
            job_version_ids,
            per_job_limit=per_job_limit,
        )

    async def _list_search_text(
        self,
        model,
        content_column,
        sort_column,
        job_version_ids: tuple[str, ...],
        *,
        per_job_limit: int,
    ) -> tuple[JobSearchTextRow, ...]:
        if not job_version_ids:
            return ()
        ranked = (
            select(
                model.job_version_id.label("job_version_id"),
                content_column.label("content"),
                func.row_number()
                .over(
                    partition_by=model.job_version_id,
                    order_by=(sort_column, content_column),
                )
                .label("position"),
                func.count()
                .over(partition_by=model.job_version_id)
                .label("total_count"),
            )
            .where(model.job_version_id.in_(job_version_ids))
            .subquery()
        )
        rows = (
            (
                await self._session.execute(
                    select(ranked)
                    .where(ranked.c.position <= per_job_limit)
                    .order_by(ranked.c.job_version_id, ranked.c.position)
                )
            )
            .mappings()
            .all()
        )
        return tuple(
            JobSearchTextRow(
                job_version_id=str(row["job_version_id"]),
                content=str(row["content"]),
                total_count=int(row["total_count"]),
            )
            for row in rows
        )

    async def lock_job_identity(self, job_id: str) -> None:
        """Serialize creation/versioning for one workspace-scoped Job identity."""
        workspace_id = get_workspace_scope(self._session)
        if is_mysql(self._session):
            await acquire_transaction_locks(
                self._session, [f"job-id:{workspace_id}:{job_id}"]
            )
            return
        await self._session.execute(
            _LOCK_JOB_ID,
            {"job_id": f"{workspace_id}:{job_id}"},
        )

    async def get_by_id(self, job_id: str) -> Job | None:
        return await self._session.scalar(select(Job).where(Job.job_id == job_id))

    async def get_by_id_for_update(self, job_id: str) -> Job | None:
        return await self._session.scalar(
            select(Job).where(Job.job_id == job_id).with_for_update()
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

    async def count_current_version_skills(
        self, job_ids: tuple[str, ...]
    ) -> dict[str, JobSkillCountRow]:
        """Count required/preferred skills of each job's current version in one query."""

        if not job_ids:
            return {}
        rows = await self._session.execute(
            select(
                Job.job_id,
                JobVersion.version,
                func.count(JobVersionSkill.job_version_skill_id).filter(
                    JobVersionSkill.requirement_type == RequirementType.REQUIRED.value
                ),
                func.count(JobVersionSkill.job_version_skill_id).filter(
                    JobVersionSkill.requirement_type == RequirementType.PREFERRED.value
                ),
            )
            .join(
                JobVersion,
                and_(
                    JobVersion.job_id == Job.job_id,
                    JobVersion.version == Job.current_version,
                ),
            )
            .outerjoin(
                JobVersionSkill,
                JobVersionSkill.job_version_id == JobVersion.job_version_id,
            )
            .where(Job.job_id.in_(job_ids))
            .group_by(Job.job_id, JobVersion.version)
        )
        return {
            job_id: JobSkillCountRow(
                version=int(version),
                required_count=int(required_count or 0),
                preferred_count=int(preferred_count or 0),
            )
            for job_id, version, required_count, preferred_count in rows.all()
        }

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
        job, version, *values = row
        return JobDetailRow(
            job=job,
            version=version,
            published_at=values[0] if values else None,
        )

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
        job, version, *values = row
        return JobDetailRow(
            job=job,
            version=version,
            published_at=values[0] if values else None,
        )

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
        job, version, *values = row
        return JobDetailRow(
            job=job,
            version=version,
            published_at=values[0] if values else None,
        )

    @staticmethod
    def _version_detail_statement(*, include_context: bool):
        options = [
            selectinload(JobVersion.skills).selectinload(JobVersionSkill.skill),
            selectinload(JobVersion.skills).selectinload(JobVersionSkill.evidences),
            selectinload(JobVersion.skills).selectinload(
                JobVersionSkill.ecosystem_evidence_links
            ),
            selectinload(JobVersion.responsibilities),
            selectinload(JobVersion.scenarios),
        ]
        if include_context:
            options.append(joinedload(Job.occupation_field))
        return (
            select(
                Job,
                JobVersion,
                _display_published_at_expression().label("published_at"),
            )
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
            select(Skill.skill_id)
            .where(
                Skill.skill_id.in_(skill_ids),
                Skill.status != ReviewStatus.ARCHIVED.value,
            )
            .with_for_update()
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

    async def get_evidence_texts_by_ids(
        self, evidence_ids: list[str]
    ) -> dict[str, str]:
        if not evidence_ids:
            return {}
        rows = (
            await self._session.execute(
                select(
                    Evidence.evidence_id,
                    Evidence.source_text,
                    Evidence.text_span,
                ).where(Evidence.evidence_id.in_(evidence_ids))
            )
        ).all()
        return {
            str(evidence_id): value
            for evidence_id, source_text, text_span in rows
            if (value := str(source_text or text_span or "").strip())
        }

    async def get_version_skills(self, job_version_id: str) -> list[JobSkillRow]:
        stmt = (
            select(JobVersionSkill)
            .where(JobVersionSkill.job_version_id == job_version_id)
            .options(
                selectinload(JobVersionSkill.skill),
                selectinload(JobVersionSkill.evidences),
                selectinload(JobVersionSkill.ecosystem_evidence_links),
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
                    ecosystem_evidence_ids=[
                        link.evidence_id
                        for link in getattr(jvs, "ecosystem_evidence_links", ())
                    ],
                    ecosystem_skill_candidate_ids=[
                        candidate_id
                        for candidate_id in dict.fromkeys(
                            getattr(link, "candidate_id", "")
                            for link in getattr(jvs, "ecosystem_evidence_links", ())
                            if getattr(link, "candidate_id", "")
                        )
                    ],
                )
            )
        return rows

    async def list_version_sources(self, job_version_id: str) -> list[JobSourceRow]:
        """Return the distinct business sources behind one immutable job version."""

        result = await self._session.execute(
            select(
                DataSource.source_id,
                DataSource.name,
                DataSource.source_type,
            )
            .select_from(JobVersionSource)
            .join(
                RawJobPosting,
                RawJobPosting.raw_posting_id == JobVersionSource.raw_posting_id,
            )
            .join(DataSource, DataSource.source_id == RawJobPosting.source_id)
            .where(JobVersionSource.job_version_id == job_version_id)
            .distinct()
            .order_by(
                DataSource.name.asc(),
                DataSource.source_type.asc(),
                DataSource.source_id.asc(),
            )
        )
        return [
            JobSourceRow(
                source_id=row.source_id,
                source_name=row.name,
                source_type=row.source_type,
            )
            for row in result.all()
        ]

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


def _escape_like(value: str) -> str:
    return value.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")


def _job_search_terms(query: str) -> tuple[str, ...]:
    """Bound literal keyword and CJK-bigram recall to indexed predicates."""

    terms: dict[str, None] = {}
    for match in _JOB_SEARCH_TERM.finditer(query):
        value = match.group(0)
        if len(value) < 2:
            continue
        terms.setdefault(value, None)
        if len(terms) >= _MAX_JOB_SEARCH_TERMS:
            break
        if re.fullmatch(r"[\u3400-\u9fff]{3,}", value):
            for index in range(len(value) - 1):
                terms.setdefault(value[index : index + 2], None)
                if len(terms) >= _MAX_JOB_SEARCH_TERMS:
                    break
        if len(terms) >= _MAX_JOB_SEARCH_TERMS:
            break
    return tuple(terms)


__all__ = [
    "JobDetailRow",
    "JobRepository",
    "JobSearchCandidateRow",
    "JobSearchSkillRow",
    "JobSearchTextRow",
    "JobSkillRow",
    "JobSourceRow",
    "JobSummaryRow",
]
