from __future__ import annotations

import re
from dataclasses import dataclass, field
from datetime import UTC, datetime
from decimal import Decimal
from uuid import uuid4

from sqlalchemy import text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from artifex.evaluation.job_comprehensive_quality import (
    JobComprehensiveEvaluationResult,
    JobQualityScoreSummary,
    summarize_current_job_quality,
)
from artifex.models.enums import (
    JobLevel,
    RequirementType,
    ReviewStatus,
    get_skill_category_display_name,
)
from artifex.models.job import (
    Job,
    JobResponsibility,
    JobScenario,
    JobSkillEvidence,
    JobVersion,
    JobVersionSkill,
)
from artifex.storage.postgres.jobs import (
    JobRepository,
    JobSkillRow,
    JobSummaryRow,
)
from artifex.storage.postgres.job_quality import JobQualityEvaluationRepository
from artifex.storage.postgres.job_status import (
    JobStatusRepository,
    status_observation_input,
)
from artifex.storage.postgres.outbox import OutboxRepository


@dataclass(frozen=True, slots=True)
class JobSummaryResult:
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
class JobPageResult:
    items: list[JobSummaryResult]
    page: int
    page_size: int
    total: int
    has_next: bool


@dataclass(frozen=True, slots=True)
class JobSkillResult:
    skill_id: str
    skill_name: str
    category: str
    category_name: str
    weight: float
    confidence: float
    evidence_ids: list[str]


JobQualityScoreResult = JobQualityScoreSummary


@dataclass(frozen=True, slots=True)
class JobDetailResult:
    job_id: str
    job_version_id: str
    job_name: str
    normalized_name: str
    field: str
    field_name: str
    level: str
    status: str
    version: int
    definition: str
    confidence: float
    review_status: str
    change_reason: str | None
    core_responsibilities: list[str]
    application_scenarios: list[str]
    required_skills: list[JobSkillResult]
    preferred_skills: list[JobSkillResult]
    created_at: object
    updated_at: object
    job_number: str = ""
    note: str | None = None
    quality_scores: JobQualityScoreResult | None = None


@dataclass(frozen=True, slots=True)
class CreateJobCommand:
    job_name: str
    field: str
    level: JobLevel | None
    definition: str
    required_skills: list[JobSkillInput]
    preferred_skills: list[JobSkillInput]
    core_responsibilities: list[str]
    application_scenarios: list[str]
    note: str | None = None


@dataclass(frozen=True, slots=True)
class JobSkillInput:
    skill_id: str
    weight: float
    confidence: float
    evidence_ids: list[str]
    evidence_texts: list[str] = field(default_factory=list)


@dataclass(frozen=True, slots=True)
class JobMutationResult:
    job_id: str
    status: str
    version: int
    change_log_id: str
    job_number: str = ""
    note: str | None = None


@dataclass(frozen=True, slots=True)
class JobNoteUpdateResult:
    job_id: str
    job_number: str
    note: str | None


@dataclass(frozen=True, slots=True)
class JobArchiveResult:
    job_id: str
    status: str


class JobNotFoundError(LookupError):
    pass


class JobConflictError(ValueError):
    pass


class JobTransitionError(ValueError):
    pass


class JobFieldNotFoundError(LookupError):
    pass


class SkillNotFoundError(LookupError):
    pass


class SkillConflictError(ValueError):
    pass


class EvidenceNotFoundError(LookupError):
    pass


class JobNumberGenerator:
    """Allocate globally unique, database-backed business job numbers."""

    _SEQUENCE_NAME = "job_number_seq"
    _PREFIX = "JOB-"
    _WIDTH = 6

    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def next(self) -> str:
        value = await self._session.scalar(
            text(f"SELECT nextval('{self._SEQUENCE_NAME}')")
        )
        if value is None:
            raise RuntimeError("岗位编号序列未返回值")
        return f"{self._PREFIX}{int(value):0{self._WIDTH}d}"


class JobService:
    def __init__(
        self,
        repository: JobRepository,
        session: AsyncSession,
        outbox_repository: OutboxRepository | None = None,
        job_number_generator: JobNumberGenerator | None = None,
        quality_evaluation_repository: JobQualityEvaluationRepository | None = None,
        status_repository: JobStatusRepository | None = None,
    ) -> None:
        self._repository = repository
        self._session = session
        self._outbox_repository = outbox_repository
        self._quality_evaluation_repository = quality_evaluation_repository
        self._status_repository = status_repository or JobStatusRepository(session)
        self._job_number_generator = job_number_generator or JobNumberGenerator(
            session
        )

    @staticmethod
    def _summary_result(row: JobSummaryRow) -> JobSummaryResult:
        return JobSummaryResult(
            job_id=row.job_id,
            job_name=row.job_name,
            normalized_name=row.normalized_name,
            field=row.field,
            level=row.level,
            status=row.status,
            confidence=row.confidence,
            updated_at=row.updated_at,
            job_number=row.job_number,
            note=row.note,
        )

    @staticmethod
    def _skill_result(row: JobSkillRow) -> JobSkillResult:
        return JobSkillResult(
            skill_id=row.skill_id,
            skill_name=row.skill_name,
            category=row.category,
            category_name=row.category_name,
            weight=float(row.weight),
            confidence=float(row.confidence),
            evidence_ids=row.evidence_ids,
        )

    async def list(
        self,
        *,
        page: int,
        page_size: int,
        keyword: str | None = None,
        field: str | None = None,
        level: JobLevel | None = None,
        status: ReviewStatus | None = None,
    ) -> JobPageResult:
        rows, total = await self._repository.list(
            page=page,
            page_size=page_size,
            keyword=keyword,
            field=field,
            level=level,
            status=status,
        )
        return JobPageResult(
            items=[self._summary_result(row) for row in rows],
            page=page,
            page_size=page_size,
            total=total,
            has_next=page * page_size < total,
        )

    async def _new_job(
        self,
        *,
        job_id: str,
        identity_type: str,
        normalized_name: str,
        field: str,
        level: str,
        note: str | None = None,
    ) -> Job:
        """Construct every new Job with the single backend number allocator."""
        return Job(
            job_id=job_id,
            job_number=await self._job_number_generator.next(),
            note=note,
            identity_type=identity_type,
            normalized_name=normalized_name,
            field=field,
            level=level,
            status=ReviewStatus.PUBLISHED.value,
            current_version=1,
            published_version=1,
        )

    async def get_detail(self, job_id: str) -> JobDetailResult:
        detail_row = await self._repository.get_by_id_with_version(job_id)
        if detail_row is None:
            raise JobNotFoundError(job_id)

        job = detail_row.job
        version = detail_row.version

        required_skills: list[JobSkillResult] = []
        preferred_skills: list[JobSkillResult] = []

        for jvs in version.skills:
            skill_name = jvs.skill.name if jvs.skill else ""
            category = jvs.skill.category if jvs.skill else ""
            evidence_ids = [e.evidence_id for e in jvs.evidences]
            skill_result = JobSkillResult(
                skill_id=jvs.skill_id,
                skill_name=skill_name,
                category=category,
                category_name=(
                    get_skill_category_display_name(category) if category else ""
                ),
                weight=float(jvs.weight),
                confidence=float(jvs.confidence),
                evidence_ids=evidence_ids,
            )
            if jvs.requirement_type == RequirementType.REQUIRED.value:
                required_skills.append(skill_result)
            else:
                preferred_skills.append(skill_result)

        core_responsibilities = [r.content for r in version.responsibilities]
        application_scenarios = [s.content for s in version.scenarios]
        quality_scores: JobQualityScoreResult | None = None
        if self._quality_evaluation_repository is not None:
            evaluation = (
                await self._quality_evaluation_repository.get_latest_for_job_version(
                    version.job_version_id
                )
            )
            if evaluation is not None:
                snapshot = JobComprehensiveEvaluationResult.model_validate(
                    evaluation.evaluation_result
                )
                query_as_of = datetime.now(UTC)
                temporal_context = await self._status_repository.get_temporal_context(
                    evaluation.raw_posting_id,
                    query_as_of=query_as_of,
                )
                if temporal_context is not None:
                    quality_scores = summarize_current_job_quality(
                        snapshot_evaluation_id=evaluation.evaluation_id,
                        snapshot=snapshot,
                        published_at=temporal_context.published_at,
                        collected_at=temporal_context.collected_at,
                        source_type=temporal_context.source_type,
                        latest_observation=status_observation_input(
                            temporal_context.latest_observation
                        ),
                        query_as_of=query_as_of,
                    )

        return JobDetailResult(
            job_id=job.job_id,
            job_version_id=version.job_version_id,
            job_name=version.job_name,
            normalized_name=job.normalized_name,
            field=job.field,
            field_name=(
                job.occupation_field.display_name
                if job.occupation_field is not None
                else job.field
            ),
            level=job.level,
            status=job.status,
            version=version.version,
            definition=version.definition,
            confidence=float(version.confidence),
            review_status=version.review_status,
            change_reason=version.change_reason,
            core_responsibilities=core_responsibilities,
            application_scenarios=application_scenarios,
            required_skills=required_skills,
            preferred_skills=preferred_skills,
            created_at=job.created_at,
            updated_at=job.updated_at,
            job_number=job.job_number,
            note=job.note,
            quality_scores=quality_scores,
        )

    async def create_draft(
        self,
        *,
        job_name: str,
        field: str,
        level: JobLevel | None = None,
        definition: str,
        required_skills: list[dict],
        preferred_skills: list[dict],
        core_responsibilities: list[str],
        application_scenarios: list[str],
        note: str | None = None,
        confidence: float | None = None,
    ) -> JobMutationResult:
        normalized_name = self._normalize_name(job_name)

        req_skill_inputs = [self._dict_to_skill_input(s) for s in required_skills]
        pref_skill_inputs = [self._dict_to_skill_input(s) for s in preferred_skills]

        self._validate_skill_overlap(req_skill_inputs, pref_skill_inputs)
        await self._validate_field_is_active(field)
        await self._validate_skills_exist(req_skill_inputs + pref_skill_inputs)
        await self._validate_evidences_exist(req_skill_inputs + pref_skill_inputs)

        job_id = f"job_{normalized_name}_{uuid4().hex[:8]}"
        change_log_id = f"cl_{uuid4().hex}"
        level_value = level.value if level is not None else JobLevel.INTERMEDIATE.value

        calculated_confidence = self._calculate_confidence(
            req_skill_inputs,
            pref_skill_inputs,
        )

        job = await self._new_job(
            job_id=job_id,
            identity_type="concept",
            normalized_name=normalized_name,
            field=field,
            level=level_value,
            note=note,
        )

        version = JobVersion(
            job_version_id=f"jv_{uuid4().hex}",
            job_id=job_id,
            version=1,
            job_name=job_name,
            definition=definition,
            confidence=Decimal(
                str(
                    confidence
                    if confidence is not None
                    else calculated_confidence
                )
            ),
            review_status=ReviewStatus.PUBLISHED.value,
            change_reason="初始创建",
            published_at=datetime.now(UTC),
        )

        self._repository.add_job(job)
        self._repository.add_version(version)

        try:
            await self._repository.flush()
        except IntegrityError as error:
            await self._session.rollback()
            raise JobConflictError("岗位名称已存在") from error

        await self._create_skills(version.job_version_id, req_skill_inputs, pref_skill_inputs)
        await self._create_responsibilities(version.job_version_id, core_responsibilities)
        await self._create_scenarios(version.job_version_id, application_scenarios)
        if self._outbox_repository is not None:
            self._outbox_repository.enqueue_job_published(
                job_id=job.job_id,
                job_version_id=version.job_version_id,
            )

        return JobMutationResult(
            job_id=job.job_id,
            status=job.status,
            version=1,
            change_log_id=change_log_id,
            job_number=job.job_number,
            note=job.note,
        )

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
        """Create or version an imported Job using the same Job identity path."""
        await self._validate_field_is_active(field)
        await self._repository.lock_job_identity(job_id)
        job = await self._repository.get_by_id_for_update(job_id)
        if job is None:
            job = await self._new_job(
                job_id=job_id,
                identity_type="source_posting",
                normalized_name=normalized_name,
                field=field,
                level=level,
            )
            self._repository.add_job(job)
            version_number = 1
        else:
            if job.identity_type != "source_posting":
                raise JobConflictError(f"岗位 ID {job_id} 已被非导入岗位占用")
            job.current_version += 1
            job.published_version = job.current_version
            job.normalized_name = normalized_name
            job.field = field
            job.level = level
            job.status = ReviewStatus.PUBLISHED.value
            version_number = job.current_version

        version = JobVersion(
            job_version_id=job_version_id,
            job_id=job_id,
            version=version_number,
            job_name=job_name,
            definition=definition,
            confidence=confidence,
            review_status=ReviewStatus.PUBLISHED.value,
            published_at=datetime.now(UTC),
        )
        self._repository.add_version(version)
        await self._repository.flush()
        if self._outbox_repository is not None:
            self._outbox_repository.enqueue_job_published(
                job_id=job.job_id,
                job_version_id=version.job_version_id,
            )
        return version

    async def update_note(
        self,
        *,
        job_id: str,
        note: str | None,
    ) -> JobNoteUpdateResult:
        job = await self._repository.get_by_id_for_update(job_id)
        if job is None:
            raise JobNotFoundError(job_id)

        if job.status not in {
            ReviewStatus.DRAFT.value,
            ReviewStatus.REJECTED.value,
            ReviewStatus.PUBLISHED.value,
        }:
            raise JobConflictError(
                f"状态为 {job.status!r} 的岗位不能编辑"
            )

        job.note = note
        await self._repository.flush()
        return JobNoteUpdateResult(
            job_id=job.job_id,
            job_number=job.job_number,
            note=job.note,
        )

    async def archive_job(self, job_id: str) -> JobArchiveResult:
        job = await self._repository.get_by_id_for_update(job_id)
        if job is None:
            raise JobNotFoundError(job_id)
        version = await self._repository.get_current_version(job_id)
        if version is None:
            raise JobNotFoundError(job_id)

        already_archived = (
            job.status == ReviewStatus.ARCHIVED.value
            and version.review_status == ReviewStatus.ARCHIVED.value
        )
        job.status = ReviewStatus.ARCHIVED.value
        job.published_version = None
        version.review_status = ReviewStatus.ARCHIVED.value
        if not already_archived and self._outbox_repository is not None:
            self._outbox_repository.enqueue_job_archived(
                job_id=job.job_id,
                job_version_id=version.job_version_id,
            )
        await self._repository.flush()
        return JobArchiveResult(job_id=job.job_id, status=job.status)

    async def unarchive_job(self, job_id: str) -> JobArchiveResult:
        job = await self._repository.get_by_id_for_update(job_id)
        if job is None:
            raise JobNotFoundError(job_id)
        version = await self._repository.get_current_version(job_id)
        if version is None:
            raise JobNotFoundError(job_id)

        already_published = (
            job.status == ReviewStatus.PUBLISHED.value
            and version.review_status == ReviewStatus.PUBLISHED.value
            and job.published_version == version.version
        )
        if already_published:
            return JobArchiveResult(job_id=job.job_id, status=job.status)
        if (
            job.status != ReviewStatus.ARCHIVED.value
            or version.review_status != ReviewStatus.ARCHIVED.value
        ):
            raise JobTransitionError(
                f"状态为 {job.status!r} 的岗位不能取消归档"
            )

        job.status = ReviewStatus.PUBLISHED.value
        job.published_version = version.version
        version.review_status = ReviewStatus.PUBLISHED.value
        if self._outbox_repository is not None:
            self._outbox_repository.enqueue_job_published(
                job_id=job.job_id,
                job_version_id=version.job_version_id,
            )
        await self._repository.flush()
        return JobArchiveResult(job_id=job.job_id, status=job.status)

    @staticmethod
    def _normalize_name(name: str) -> str:
        result = name.lower().strip()
        result = re.sub(r"[^\w\s]", "", result)
        result = re.sub(r"\s+", "_", result)
        return result

    @staticmethod
    def _dict_to_skill_input(data: dict) -> JobSkillInput:
        return JobSkillInput(
            skill_id=data["skill_id"],
            weight=float(data["weight"]),
            confidence=float(data["confidence"]),
            evidence_ids=list(data.get("evidence_ids", [])),
            evidence_texts=list(data.get("evidence_texts", [])),
        )

    @staticmethod
    def _validate_skill_overlap(
        required: list[JobSkillInput],
        preferred: list[JobSkillInput],
    ) -> None:
        required_ids = {s.skill_id for s in required}
        preferred_ids = {s.skill_id for s in preferred}
        overlap = required_ids & preferred_ids
        if overlap:
            raise SkillConflictError(
                f"技能不能同时出现在必需和优先列表中: {', '.join(sorted(overlap))}"
            )

    async def _validate_skills_exist(self, skills: list[JobSkillInput]) -> None:
        skill_ids = [s.skill_id for s in skills]
        if not skill_ids:
            return
        existing_ids = set(await self._repository.check_skills_exist(skill_ids))
        missing = [sid for sid in skill_ids if sid not in existing_ids]
        if missing:
            raise SkillNotFoundError(f"技能不存在: {', '.join(sorted(missing))}")

    async def _validate_field_is_active(self, field_code: str) -> None:
        if not await self._repository.check_field_is_active(field_code):
            raise JobFieldNotFoundError(f"职业领域不存在或未发布: {field_code}")

    async def _validate_evidences_exist(self, skills: list[JobSkillInput]) -> None:
        evidence_ids = [
            evidence_id
            for skill in skills
            for evidence_id in skill.evidence_ids
        ]
        if not evidence_ids:
            return
        existing_ids = set(await self._repository.check_evidences_exist(evidence_ids))
        missing = [evidence_id for evidence_id in evidence_ids if evidence_id not in existing_ids]
        if missing:
            raise EvidenceNotFoundError(f"证据不存在: {', '.join(sorted(missing))}")

    @staticmethod
    def _calculate_confidence(
        required: list[JobSkillInput],
        preferred: list[JobSkillInput],
    ) -> float:
        all_skills = required + preferred
        if not all_skills:
            return 0.0
        total = sum(s.confidence for s in all_skills)
        return total / len(all_skills)

    async def _create_skills(
        self,
        job_version_id: str,
        required: list[JobSkillInput],
        preferred: list[JobSkillInput],
    ) -> None:
        for idx, skill in enumerate(required):
            jvs = JobVersionSkill(
                job_version_skill_id=f"jvs_{uuid4().hex}",
                job_version_id=job_version_id,
                skill_id=skill.skill_id,
                requirement_type=RequirementType.REQUIRED.value,
                weight=Decimal(str(skill.weight)),
                confidence=Decimal(str(skill.confidence)),
            )
            self._repository.add_skill(jvs)
            for evidence_id in skill.evidence_ids:
                self._repository.add_skill_evidence(
                    JobSkillEvidence(
                        job_version_skill_id=jvs.job_version_skill_id,
                        evidence_id=evidence_id,
                    )
                )

        for idx, skill in enumerate(preferred):
            jvs = JobVersionSkill(
                job_version_skill_id=f"jvs_{uuid4().hex}",
                job_version_id=job_version_id,
                skill_id=skill.skill_id,
                requirement_type=RequirementType.PREFERRED.value,
                weight=Decimal(str(skill.weight)),
                confidence=Decimal(str(skill.confidence)),
            )
            self._repository.add_skill(jvs)
            for evidence_id in skill.evidence_ids:
                self._repository.add_skill_evidence(
                    JobSkillEvidence(
                        job_version_skill_id=jvs.job_version_skill_id,
                        evidence_id=evidence_id,
                    )
                )

        await self._repository.flush()

    async def _create_responsibilities(
        self,
        job_version_id: str,
        responsibilities: list[str],
    ) -> None:
        for idx, content in enumerate(responsibilities):
            resp = JobResponsibility(
                responsibility_id=f"jr_{uuid4().hex}",
                job_version_id=job_version_id,
                content=content,
                sort_order=idx,
                confidence=Decimal("1.0"),
            )
            self._repository.add_responsibility(resp)
        if responsibilities:
            await self._repository.flush()

    async def _create_scenarios(
        self,
        job_version_id: str,
        scenarios: list[str],
    ) -> None:
        for idx, content in enumerate(scenarios):
            sc = JobScenario(
                scenario_id=f"js_{uuid4().hex}",
                job_version_id=job_version_id,
                content=content,
                sort_order=idx,
            )
            self._repository.add_scenario(sc)
        if scenarios:
            await self._repository.flush()


__all__ = [
    "CreateJobCommand",
    "JobConflictError",
    "JobArchiveResult",
    "JobDetailResult",
    "JobFieldNotFoundError",
    "JobMutationResult",
    "JobNoteUpdateResult",
    "JobNumberGenerator",
    "JobNotFoundError",
    "JobPageResult",
    "JobService",
    "JobSkillInput",
    "JobSkillResult",
    "JobSummaryResult",
    "JobTransitionError",
    "SkillConflictError",
    "SkillNotFoundError",
]
