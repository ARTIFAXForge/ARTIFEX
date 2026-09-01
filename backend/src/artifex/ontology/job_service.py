from __future__ import annotations

import math
import re
from dataclasses import dataclass, field
from datetime import UTC, datetime
from decimal import Decimal
from typing import Literal, cast
from uuid import uuid4

from sqlalchemy import select, text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from artifex.evaluation.job_comprehensive_quality import (
    JobComprehensiveEvaluationResult,
    JobQualityScoreSummary,
    evaluate_temporal_quality,
    recompose_comprehensive_evaluation,
    summarize_current_job_quality,
)
from artifex.core.query_limits import (
    MAX_QUERY_CODE_CHARS,
    MAX_QUERY_TEXT_CHARS,
    normalize_optional_query_text,
)
from artifex.evaluation.generated_job_quality import (
    GeneratedJobQualityAssessment,
    GeneratedJobQualitySummary,
    summarize_generated_job_quality,
)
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
)
from artifex.models.ecosystem_skill_candidate import (
    EcosystemSkillCandidate,
    EcosystemSkillCandidateEvidence,
    JobVersionSkillEcosystemEvidence,
)
from artifex.ontology.job_limits import (
    MAX_JOB_DEFINITION_CHARS,
    MAX_JOB_EVIDENCE_REFERENCES_PER_SKILL,
    MAX_JOB_EVIDENCE_TEXT_CHARS,
    MAX_JOB_FIELD_CODE_CHARS,
    MAX_JOB_IDENTIFIER_CHARS,
    MAX_JOB_NAME_CHARS,
    MAX_JOB_NOTE_CHARS,
    MAX_JOB_RESPONSIBILITIES,
    MAX_JOB_SCENARIOS,
    MAX_JOB_SECTION_TEXT_CHARS,
    MAX_JOB_SKILLS,
)
from artifex.storage.postgres.jobs import (
    JobRepository,
    JobSkillRow,
    JobSourceRow,
    JobSummaryRow,
)
from artifex.storage.postgres.job_comprehensive_quality import (
    ContentRelationDetailRecord,
    JobComprehensiveQualityRepository,
)
from artifex.storage.postgres.job_quality import JobQualityEvaluationRepository
from artifex.storage.postgres.job_status import (
    JobStatusRepository,
    status_observation_input,
)
from artifex.storage.postgres.outbox import OutboxRepository
from artifex.storage.postgres.workspace_scope import get_workspace_scope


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
    published_at: object | None = None


@dataclass(frozen=True, slots=True)
class JobSkillCountResult:
    version: int
    required_count: int
    preferred_count: int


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
    ecosystem_evidence_ids: list[str] = field(default_factory=list)
    ecosystem_skill_candidate_ids: list[str] = field(default_factory=list)


@dataclass(frozen=True, slots=True)
class JobSourceResult:
    source_id: str
    source_name: str
    source_type: str


JobQualityScoreResult = JobQualityScoreSummary

QualityReasonDimensionKey = Literal[
    "data_record",
    "content_quality",
    "extraction_evidence",
    "temporal",
    "content_independence",
]
QualityReasonFindingSeverity = Literal["info", "minor", "major", "critical"]
QualityReasonFindingSource = Literal["rule", "llm", "status_classifier", "human"]
QualityContentRelationType = Literal[
    "UNIQUE_WITHIN_CORPUS",
    "EXACT_CONTENT_DUPLICATE",
    "SAME_POSTING_REPOST",
    "REVISION_OF",
    "TEMPLATE_SIMILAR_TO",
    "CONTENT_DERIVED_FROM_CANDIDATE",
    "UNRELATED",
    "INCONCLUSIVE",
]
QualityContentRelationStatus = Literal["candidate", "auto_supported"]
QualityContentRelationDirection = Literal[
    "current_is_source",
    "current_is_derived",
    "undirected",
]


@dataclass(frozen=True, slots=True)
class JobQualityReasonEvidenceResult:
    text: str


@dataclass(frozen=True, slots=True)
class JobQualityContentRelationPostingResult:
    title: str
    company: str | None
    source_name: str
    source_type: str
    source_url: str | None
    published_at: datetime | None
    collected_at: datetime


@dataclass(frozen=True, slots=True)
class JobQualityContentRelationResult:
    relation_type: QualityContentRelationType
    status: QualityContentRelationStatus
    direction: QualityContentRelationDirection
    explanation: str
    current: JobQualityContentRelationPostingResult
    counterpart: JobQualityContentRelationPostingResult
    exact_content_match: bool
    copied_span_ratio: float
    ngram_jaccard: float
    semantic_similarity: float | None
    template_overlap_ratio: float
    chronology_confidence: float
    directional_derivation_risk_score: float | None
    current_evidence: list[JobQualityReasonEvidenceResult]
    counterpart_evidence: list[JobQualityReasonEvidenceResult]


@dataclass(frozen=True, slots=True)
class JobQualityReasonFindingResult:
    finding_id: str
    severity: QualityReasonFindingSeverity
    detail: str
    remediation: str | None
    source: QualityReasonFindingSource
    evidence_count: int
    evidence_available: bool
    evidence: list[JobQualityReasonEvidenceResult]


@dataclass(frozen=True, slots=True)
class JobQualityReasonSubscoreResult:
    key: str
    label: str
    score: float | None
    weight: float


@dataclass(frozen=True, slots=True)
class JobQualityReasonDimensionSummaryResult:
    key: QualityReasonDimensionKey
    label: str
    score: float | None
    weight: float
    summary: str
    finding_count: int
    highest_severity: QualityReasonFindingSeverity | None


@dataclass(frozen=True, slots=True)
class JobQualityReasonDimensionDetailResult:
    key: QualityReasonDimensionKey
    label: str
    score: float | None
    weight: float
    summary: str
    subscores: list[JobQualityReasonSubscoreResult]
    findings: list[JobQualityReasonFindingResult]
    relations: list[JobQualityContentRelationResult]
    relation_total: int
    relation_has_more: bool
    offset: int
    limit: int
    has_more: bool


@dataclass(frozen=True, slots=True)
class JobQualityReasonsResult:
    available: bool
    evaluation_id: str | None
    job_version_id: str
    rubric_version: str | None
    score_as_of: object | None
    score_status: str
    dimensions: list[JobQualityReasonDimensionSummaryResult]
    selected_dimension: QualityReasonDimensionKey | None
    detail: JobQualityReasonDimensionDetailResult | None


@dataclass(frozen=True, slots=True)
class _QualityReasonSubscoreSpec:
    key: str
    label: str
    weight: float


@dataclass(frozen=True, slots=True)
class _QualityReasonDimensionSpec:
    key: QualityReasonDimensionKey
    label: str
    score_field: str
    weight: float
    subscores: tuple[_QualityReasonSubscoreSpec, ...]


_QUALITY_REASON_DIMENSIONS: tuple[_QualityReasonDimensionSpec, ...] = (
    _QualityReasonDimensionSpec(
        key="data_record",
        label="数据记录",
        score_field="data_record_score",
        weight=20.0,
        subscores=(
            _QualityReasonSubscoreSpec("a1_raw_content_integrity", "内容完整性", 25.0),
            _QualityReasonSubscoreSpec("a2_source_metadata", "来源元数据", 20.0),
            _QualityReasonSubscoreSpec("a3_time_and_version", "时间与版本", 20.0),
            _QualityReasonSubscoreSpec("a4_reproducibility", "可复现性", 15.0),
            _QualityReasonSubscoreSpec("a5_deduplication_and_lineage", "去重与谱系", 20.0),
        ),
    ),
    _QualityReasonDimensionSpec(
        key="content_quality",
        label="内容质量",
        score_field="content_quality_score",
        weight=30.0,
        subscores=(
            _QualityReasonSubscoreSpec("b1_core_content_completeness", "核心内容完整性", 20.0),
            _QualityReasonSubscoreSpec("b2_responsibility_specificity", "职责具体性", 15.0),
            _QualityReasonSubscoreSpec("b3_requirement_specificity", "任职要求具体性", 15.0),
            _QualityReasonSubscoreSpec("b4_internal_consistency", "内部一致性", 15.0),
            _QualityReasonSubscoreSpec("b5_information_density", "信息密度", 10.0),
            _QualityReasonSubscoreSpec("b6_extractability", "可抽取性", 10.0),
            _QualityReasonSubscoreSpec("b7_evidence_friendliness", "证据友好度", 15.0),
        ),
    ),
    _QualityReasonDimensionSpec(
        key="extraction_evidence",
        label="抽取与证据",
        score_field="extraction_evidence_score",
        weight=20.0,
        subscores=(
            _QualityReasonSubscoreSpec("c1_evidence_reference_validity", "证据引用有效性", 30.0),
            _QualityReasonSubscoreSpec("c2_semantic_support", "语义支持", 25.0),
            _QualityReasonSubscoreSpec("c3_relation_strength", "关系强度", 15.0),
            _QualityReasonSubscoreSpec("c4_entity_normalization", "实体归一化", 15.0),
            _QualityReasonSubscoreSpec("c5_schema_and_business_constraints", "模式与业务约束", 10.0),
            _QualityReasonSubscoreSpec("c6_reproducibility", "可复现性", 5.0),
        ),
    ),
    _QualityReasonDimensionSpec(
        key="temporal",
        label="时效性",
        score_field="temporal_score",
        weight=15.0,
        subscores=(
            _QualityReasonSubscoreSpec("d1_capture_latency", "采集时滞", 50.0),
            _QualityReasonSubscoreSpec("d2_market_freshness", "市场时效", 50.0),
        ),
    ),
    _QualityReasonDimensionSpec(
        key="content_independence",
        label="内容独立性",
        score_field="content_independence_score",
        weight=15.0,
        subscores=(
            _QualityReasonSubscoreSpec("e_content_independence", "内容独立性", 100.0),
        ),
    ),
)
_QUALITY_REASON_DIMENSION_BY_KEY = {
    dimension.key: dimension for dimension in _QUALITY_REASON_DIMENSIONS
}
_QUALITY_REASON_FINDING_GROUPS = {
    **{f"A{index}_": "data_record" for index in range(1, 6)},
    **{f"B{index}_": "content_quality" for index in range(1, 8)},
    **{f"C{index}_": "extraction_evidence" for index in range(1, 7)},
    "D1_": "temporal",
    "D2_": "temporal",
    "E_": "content_independence",
}
_QUALITY_REASON_SEVERITY_RANK = {"info": 0, "minor": 1, "major": 2, "critical": 3}
_QUALITY_REASON_ID_RE = re.compile(r"\bseg_[A-Za-z0-9_-]+\b")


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
    sources: list[JobSourceResult]
    required_skills: list[JobSkillResult]
    preferred_skills: list[JobSkillResult]
    created_at: object
    updated_at: object
    job_number: str = ""
    note: str | None = None
    published_at: object | None = None
    quality_scores: JobQualityScoreResult | None = None
    generated_quality: GeneratedJobQualitySummary | None = None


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
    ecosystem_evidence_ids: list[str] = field(default_factory=list)
    ecosystem_skill_candidate_ids: list[str] = field(default_factory=list)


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


class JobValidationError(ValueError):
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
        comprehensive_quality_repository: (
            JobComprehensiveQualityRepository | None
        ) = None,
    ) -> None:
        self._repository = repository
        self._session = session
        self._outbox_repository = outbox_repository
        self._quality_evaluation_repository = quality_evaluation_repository
        self._comprehensive_quality_repository = (
            comprehensive_quality_repository
            or JobComprehensiveQualityRepository(session)
        )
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
            published_at=row.published_at,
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
            ecosystem_evidence_ids=getattr(row, "ecosystem_evidence_ids", []),
            ecosystem_skill_candidate_ids=getattr(
                row,
                "ecosystem_skill_candidate_ids",
                [],
            ),
        )

    @staticmethod
    def _source_result(row: JobSourceRow) -> JobSourceResult:
        return JobSourceResult(
            source_id=row.source_id,
            source_name=row.source_name,
            source_type=row.source_type,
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
        keyword = normalize_optional_query_text(
            keyword,
            field_name="keyword",
            max_length=MAX_QUERY_TEXT_CHARS,
        )
        field = normalize_optional_query_text(
            field,
            field_name="field",
            max_length=MAX_QUERY_CODE_CHARS,
        )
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

    async def count_current_version_skills(
        self, job_ids: tuple[str, ...]
    ) -> dict[str, JobSkillCountResult]:
        """Return per-job skill counts without loading each job's full detail."""

        rows = await self._repository.count_current_version_skills(job_ids)
        return {
            job_id: JobSkillCountResult(
                version=row.version,
                required_count=row.required_count,
                preferred_count=row.preferred_count,
            )
            for job_id, row in rows.items()
        }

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
            if jvs.requirement_type == RequirementType.REQUIRED.value:
                required_skills.append(skill_result)
            else:
                preferred_skills.append(skill_result)

        core_responsibilities = [r.content for r in version.responsibilities]
        application_scenarios = [s.content for s in version.scenarios]
        sources = [
            self._source_result(source)
            for source in await self._repository.list_version_sources(
                version.job_version_id
            )
        ]
        quality_scores: JobQualityScoreResult | None = None
        generated_quality: GeneratedJobQualitySummary | None = None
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
            generated_evaluation = (
                await self._quality_evaluation_repository
                .get_latest_generated_for_job_version(version.job_version_id)
            )
            if generated_evaluation is not None:
                generated_quality = summarize_generated_job_quality(
                    evaluation_id=generated_evaluation.evaluation_id,
                    assessment=GeneratedJobQualityAssessment.model_validate(
                        generated_evaluation.evaluation_result
                    ),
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
            sources=sources,
            required_skills=required_skills,
            preferred_skills=preferred_skills,
            created_at=job.created_at,
            updated_at=job.updated_at,
            job_number=job.job_number,
            note=job.note,
            published_at=detail_row.published_at,
            quality_scores=quality_scores,
            generated_quality=generated_quality,
        )

    async def get_quality_reasons(
        self,
        job_id: str,
        *,
        dimension: QualityReasonDimensionKey | None = None,
        limit: int = 10,
        offset: int = 0,
        include_evidence: bool = False,
    ) -> JobQualityReasonsResult:
        """Return bounded score reasons without expanding the job detail payload."""
        if dimension is not None and dimension not in _QUALITY_REASON_DIMENSION_BY_KEY:
            raise ValueError(f"未知的 JD 质量评分维度: {dimension}")

        version = await self._repository.get_current_version(job_id)
        if version is None:
            raise JobNotFoundError(job_id)

        empty_result = JobQualityReasonsResult(
            available=False,
            evaluation_id=None,
            job_version_id=version.job_version_id,
            rubric_version=None,
            score_as_of=None,
            score_status="not_assessed",
            dimensions=[],
            selected_dimension=dimension,
            detail=None,
        )
        if self._quality_evaluation_repository is None:
            return empty_result

        evaluation = (
            await self._quality_evaluation_repository.get_latest_for_job_version(
                version.job_version_id
            )
        )
        if evaluation is None:
            return empty_result

        snapshot = JobComprehensiveEvaluationResult.model_validate(
            evaluation.evaluation_result
        )
        current = await self._current_quality_evaluation(evaluation, snapshot)

        findings_by_dimension: dict[str, list[tuple[int, object]]] = {
            spec.key: [] for spec in _QUALITY_REASON_DIMENSIONS
        }
        for finding_index, finding in enumerate(current.findings):
            group = _quality_reason_dimension_for_finding(finding.dimension)
            if group is not None:
                findings_by_dimension[group].append((finding_index, finding))

        dimensions = [
            _quality_reason_dimension_summary(
                spec,
                current,
                findings_by_dimension[spec.key],
            )
            for spec in _QUALITY_REASON_DIMENSIONS
        ]
        detail = None
        if dimension is not None:
            spec = _QUALITY_REASON_DIMENSION_BY_KEY[dimension]
            grouped_findings = findings_by_dimension[dimension]
            paged_findings = grouped_findings[offset : offset + limit]
            evidence_by_segment: dict[str, str] = {}
            extraction_id = getattr(evaluation, "extraction_id", None)
            if include_evidence and extraction_id:
                segment_ids = list(
                    dict.fromkeys(
                        segment_id
                        for _, finding in paged_findings
                        for segment_id in list(finding.evidence_segment_ids)[:3]
                    )
                )[:60]
                evidence_rows: list[Evidence] = (
                    await self._quality_evaluation_repository.get_evidence_by_segment_ids(
                        extraction_id=extraction_id,
                        segment_ids=segment_ids,
                    )
                )
                for evidence in evidence_rows:
                    text = (
                        getattr(evidence, "source_text", None)
                        or getattr(evidence, "text_span", None)
                        or ""
                    ).strip()
                    if text:
                        evidence_by_segment[evidence.segment_id] = text

            relation_results: list[JobQualityContentRelationResult] = []
            relation_total = 0
            raw_posting_id = getattr(evaluation, "raw_posting_id", None)
            if dimension == "content_independence" and raw_posting_id:
                relation_rows, relation_total = (
                    await self._comprehensive_quality_repository
                    .list_relation_details_for_posting(
                        raw_posting_id,
                        offset=offset,
                        limit=limit,
                    )
                )
                relation_results = [
                    _quality_content_relation(
                        row,
                        include_evidence=include_evidence,
                    )
                    for row in relation_rows
                ]

            detail = JobQualityReasonDimensionDetailResult(
                key=spec.key,
                label=spec.label,
                score=getattr(current.scores, spec.score_field),
                weight=spec.weight,
                summary=_quality_reason_summary(
                    getattr(current.scores, spec.score_field),
                    grouped_findings,
                ),
                subscores=[
                    JobQualityReasonSubscoreResult(
                        key=subscore.key,
                        label=subscore.label,
                        score=getattr(
                            getattr(current.dimension_scores, spec.key),
                            subscore.key,
                            None,
                        ),
                        weight=subscore.weight,
                    )
                    for subscore in spec.subscores
                ],
                findings=[
                    _quality_reason_finding(
                        evaluation_id=evaluation.evaluation_id,
                        finding_index=finding_index,
                        finding=finding,
                        evidence_by_segment=evidence_by_segment,
                    )
                    for finding_index, finding in paged_findings
                ],
                relations=relation_results,
                relation_total=relation_total,
                relation_has_more=(
                    offset + len(relation_results) < relation_total
                ),
                offset=offset,
                limit=limit,
                has_more=offset + len(paged_findings) < len(grouped_findings),
            )

        return JobQualityReasonsResult(
            available=True,
            evaluation_id=evaluation.evaluation_id,
            job_version_id=version.job_version_id,
            rubric_version=current.rubric_version,
            score_as_of=current.score_as_of,
            score_status=current.score_status,
            dimensions=dimensions,
            selected_dimension=dimension,
            detail=detail,
        )

    async def _current_quality_evaluation(
        self,
        evaluation: object,
        snapshot: JobComprehensiveEvaluationResult,
    ) -> JobComprehensiveEvaluationResult:
        query_as_of = datetime.now(UTC)
        current = snapshot.as_of(query_as_of)
        raw_posting_id = getattr(evaluation, "raw_posting_id", None)
        if not raw_posting_id:
            return current

        temporal_context = await self._status_repository.get_temporal_context(
            raw_posting_id,
            query_as_of=query_as_of,
        )
        if temporal_context is None:
            return current

        temporal = evaluate_temporal_quality(
            published_at=temporal_context.published_at,
            collected_at=temporal_context.collected_at,
            source_type=temporal_context.source_type,
            latest_observation=status_observation_input(
                temporal_context.latest_observation
            ),
            score_as_of=query_as_of,
        )
        return recompose_comprehensive_evaluation(
            snapshot=snapshot,
            temporal=temporal,
            score_as_of=query_as_of,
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
        _validate_create_job_collection_sizes(
            required_skills=required_skills,
            preferred_skills=preferred_skills,
            core_responsibilities=core_responsibilities,
            application_scenarios=application_scenarios,
        )
        _validate_create_job_text_inputs(
            job_name=job_name,
            field=field,
            definition=definition,
            note=note,
            core_responsibilities=core_responsibilities,
            application_scenarios=application_scenarios,
        )
        normalized_name = self._normalize_name(job_name)
        if not normalized_name:
            raise JobValidationError("job_name 规范化后不能为空")

        req_skill_inputs = [self._dict_to_skill_input(s) for s in required_skills]
        pref_skill_inputs = [self._dict_to_skill_input(s) for s in preferred_skills]

        _validate_create_job_inputs(
            required_skills=req_skill_inputs,
            preferred_skills=pref_skill_inputs,
            confidence=confidence,
        )
        self._validate_skill_overlap(req_skill_inputs, pref_skill_inputs)
        await self._validate_field_is_active(field)
        await self._validate_skills_exist(req_skill_inputs + pref_skill_inputs)
        await self._validate_evidences_exist(req_skill_inputs + pref_skill_inputs)
        await self._validate_ecosystem_skill_evidence(
            req_skill_inputs + pref_skill_inputs
        )

        # Job IDs are opaque technical identifiers.  User-facing names belong in
        # JobVersion.job_name and must never leak into URLs, logs, or foreign keys.
        job_id = f"job_{uuid4().hex}"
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

        await self._create_skills(
            version.job_version_id,
            req_skill_inputs,
            pref_skill_inputs,
            flush=False,
        )
        await self._create_responsibilities(
            version.job_version_id,
            core_responsibilities,
            flush=False,
        )
        await self._create_scenarios(
            version.job_version_id,
            application_scenarios,
            flush=False,
        )
        if (
            req_skill_inputs
            or pref_skill_inputs
            or core_responsibilities
            or application_scenarios
        ):
            await self._repository.flush()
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
        _require_bounded_text(
            note,
            field_name="note",
            max_length=MAX_JOB_NOTE_CHARS,
            allow_none=True,
        )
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
            ecosystem_evidence_ids=list(data.get("ecosystem_evidence_ids", [])),
            ecosystem_skill_candidate_ids=list(
                data.get("ecosystem_skill_candidate_ids", [])
            ),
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

    async def _validate_ecosystem_skill_evidence(
        self,
        skills: list[JobSkillInput],
    ) -> None:
        pairs = {
            (candidate_id, evidence_id)
            for skill in skills
            for candidate_id in skill.ecosystem_skill_candidate_ids
            for evidence_id in skill.ecosystem_evidence_ids
        }
        if not pairs:
            return
        candidate_ids = {candidate_id for candidate_id, _ in pairs}
        verified_ids = set(
            (
                await self._session.scalars(
                    select(EcosystemSkillCandidate.candidate_id).where(
                        EcosystemSkillCandidate.candidate_id.in_(candidate_ids),
                        EcosystemSkillCandidate.status == "verified",
                    )
                )
            ).all()
        )
        missing_candidates = sorted(candidate_ids - verified_ids)
        if missing_candidates:
            raise JobValidationError(
                "生态技能候选不存在或未验证: " + ", ".join(missing_candidates)
            )
        linked_rows = (
            await self._session.execute(
                select(
                    EcosystemSkillCandidateEvidence.candidate_id,
                    EcosystemSkillCandidateEvidence.evidence_id,
                ).where(
                    EcosystemSkillCandidateEvidence.candidate_id.in_(candidate_ids),
                    EcosystemSkillCandidateEvidence.evidence_id.in_(
                        {evidence_id for _, evidence_id in pairs}
                    ),
                )
            )
        ).all()
        linked_pairs = {
            (str(candidate_id), str(evidence_id))
            for candidate_id, evidence_id in linked_rows
        }
        missing_pairs = sorted(pairs - linked_pairs)
        if missing_pairs:
            raise JobValidationError(
                "生态技能候选与生态证据没有可追溯绑定: "
                + ", ".join(
                    f"{candidate_id}/{evidence_id}"
                    for candidate_id, evidence_id in missing_pairs
                )
            )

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
        *,
        flush: bool = True,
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
            for evidence_id in skill.ecosystem_evidence_ids:
                for candidate_id in skill.ecosystem_skill_candidate_ids:
                    self._session.add(
                        JobVersionSkillEcosystemEvidence(
                            workspace_id=get_workspace_scope(self._session),
                            job_version_skill_id=jvs.job_version_skill_id,
                            evidence_id=evidence_id,
                            candidate_id=candidate_id,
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
            for evidence_id in skill.ecosystem_evidence_ids:
                for candidate_id in skill.ecosystem_skill_candidate_ids:
                    self._session.add(
                        JobVersionSkillEcosystemEvidence(
                            workspace_id=get_workspace_scope(self._session),
                            job_version_skill_id=jvs.job_version_skill_id,
                            evidence_id=evidence_id,
                            candidate_id=candidate_id,
                        )
                    )

        if flush:
            await self._repository.flush()

    async def _create_responsibilities(
        self,
        job_version_id: str,
        responsibilities: list[str],
        *,
        flush: bool = True,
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
        if responsibilities and flush:
            await self._repository.flush()

    async def _create_scenarios(
        self,
        job_version_id: str,
        scenarios: list[str],
        *,
        flush: bool = True,
    ) -> None:
        for idx, content in enumerate(scenarios):
            sc = JobScenario(
                scenario_id=f"js_{uuid4().hex}",
                job_version_id=job_version_id,
                content=content,
                sort_order=idx,
            )
            self._repository.add_scenario(sc)
        if scenarios and flush:
            await self._repository.flush()


def _require_bounded_text(
    value: str | None,
    *,
    field_name: str,
    max_length: int,
    allow_none: bool = False,
) -> None:
    if value is None and allow_none:
        return
    if (
        not isinstance(value, str)
        or not value.strip()
        or len(value.strip()) > max_length
    ):
        raise JobValidationError(f"{field_name} 必须为 1-{max_length} 个字符")


def _validate_create_job_collection_sizes(
    *,
    required_skills: list[dict],
    preferred_skills: list[dict],
    core_responsibilities: list[str],
    application_scenarios: list[str],
) -> None:
    if len(required_skills) + len(preferred_skills) > MAX_JOB_SKILLS:
        raise JobValidationError(f"岗位技能合计最多允许 {MAX_JOB_SKILLS} 项")
    if len(core_responsibilities) > MAX_JOB_RESPONSIBILITIES:
        raise JobValidationError(
            f"core_responsibilities 最多允许 {MAX_JOB_RESPONSIBILITIES} 项"
        )
    if len(application_scenarios) > MAX_JOB_SCENARIOS:
        raise JobValidationError(
            f"application_scenarios 最多允许 {MAX_JOB_SCENARIOS} 项"
        )
    for group_name, skills in (
        ("required_skills", required_skills),
        ("preferred_skills", preferred_skills),
    ):
        for index, skill in enumerate(skills):
            for evidence_field in (
                "evidence_ids",
                "evidence_texts",
                "ecosystem_evidence_ids",
            ):
                values = skill.get(evidence_field, [])
                if len(values) > MAX_JOB_EVIDENCE_REFERENCES_PER_SKILL:
                    raise JobValidationError(
                        f"{group_name}[{index}].{evidence_field} 最多允许 "
                        f"{MAX_JOB_EVIDENCE_REFERENCES_PER_SKILL} 项"
                    )


def _validate_create_job_text_inputs(
    *,
    job_name: str,
    field: str,
    definition: str,
    note: str | None,
    core_responsibilities: list[str],
    application_scenarios: list[str],
) -> None:
    _require_bounded_text(
        job_name,
        field_name="job_name",
        max_length=MAX_JOB_NAME_CHARS,
    )
    _require_bounded_text(
        field,
        field_name="field",
        max_length=MAX_JOB_FIELD_CODE_CHARS,
    )
    _require_bounded_text(
        definition,
        field_name="definition",
        max_length=MAX_JOB_DEFINITION_CHARS,
    )
    _require_bounded_text(
        note,
        field_name="note",
        max_length=MAX_JOB_NOTE_CHARS,
        allow_none=True,
    )
    for field_name, values in (
        ("core_responsibilities", core_responsibilities),
        ("application_scenarios", application_scenarios),
    ):
        for index, value in enumerate(values):
            _require_bounded_text(
                value,
                field_name=f"{field_name}[{index}]",
                max_length=MAX_JOB_SECTION_TEXT_CHARS,
            )


def _validate_create_job_inputs(
    *,
    required_skills: list[JobSkillInput],
    preferred_skills: list[JobSkillInput],
    confidence: float | None,
) -> None:
    for group_name, skills in (
        ("required_skills", required_skills),
        ("preferred_skills", preferred_skills),
    ):
        skill_ids = [skill.skill_id for skill in skills]
        if len(skill_ids) != len(set(skill_ids)):
            raise JobValidationError(f"{group_name} 不能包含重复的 skill_id")
        for index, skill in enumerate(skills):
            _require_bounded_text(
                skill.skill_id,
                field_name=f"{group_name}[{index}].skill_id",
                max_length=MAX_JOB_IDENTIFIER_CHARS,
            )
            for numeric_name, numeric_value in (
                ("weight", skill.weight),
                ("confidence", skill.confidence),
            ):
                if not math.isfinite(numeric_value) or not 0 <= numeric_value <= 1:
                    raise JobValidationError(
                        f"{group_name}[{index}].{numeric_name} 必须在 0-1 之间"
                    )
            if len(skill.evidence_ids) != len(set(skill.evidence_ids)):
                raise JobValidationError(
                    f"{group_name}[{index}].evidence_ids 不能包含重复值"
                )
            if len(skill.ecosystem_evidence_ids) != len(
                set(skill.ecosystem_evidence_ids)
            ):
                raise JobValidationError(
                    f"{group_name}[{index}].ecosystem_evidence_ids 不能包含重复值"
                )
            if len(skill.ecosystem_skill_candidate_ids) != len(
                set(skill.ecosystem_skill_candidate_ids)
            ):
                raise JobValidationError(
                    f"{group_name}[{index}].ecosystem_skill_candidate_ids "
                    "不能包含重复值"
                )
            if skill.ecosystem_evidence_ids and not (
                len(skill.ecosystem_skill_candidate_ids) == 1
            ):
                raise JobValidationError(
                    f"{group_name}[{index}] 的生态证据必须绑定一个已验证技能候选"
                )
            if skill.ecosystem_skill_candidate_ids and not skill.ecosystem_evidence_ids:
                raise JobValidationError(
                    f"{group_name}[{index}] 的技能候选缺少生态证据"
                )
            for evidence_index, evidence_id in enumerate(skill.evidence_ids):
                _require_bounded_text(
                    evidence_id,
                    field_name=(
                        f"{group_name}[{index}].evidence_ids[{evidence_index}]"
                    ),
                    max_length=MAX_JOB_IDENTIFIER_CHARS,
                )
            for evidence_index, evidence_id in enumerate(
                skill.ecosystem_evidence_ids
            ):
                _require_bounded_text(
                    evidence_id,
                    field_name=(
                        f"{group_name}[{index}].ecosystem_evidence_ids"
                        f"[{evidence_index}]"
                    ),
                    max_length=MAX_JOB_IDENTIFIER_CHARS,
                )
            for candidate_index, candidate_id in enumerate(
                skill.ecosystem_skill_candidate_ids
            ):
                _require_bounded_text(
                    candidate_id,
                    field_name=(
                        f"{group_name}[{index}].ecosystem_skill_candidate_ids"
                        f"[{candidate_index}]"
                    ),
                    max_length=MAX_JOB_IDENTIFIER_CHARS,
                )
            for evidence_index, evidence_text in enumerate(skill.evidence_texts):
                _require_bounded_text(
                    evidence_text,
                    field_name=(
                        f"{group_name}[{index}].evidence_texts[{evidence_index}]"
                    ),
                    max_length=MAX_JOB_EVIDENCE_TEXT_CHARS,
                )
    if confidence is not None and (
        not math.isfinite(confidence) or not 0 <= confidence <= 1
    ):
        raise JobValidationError("confidence 必须在 0-1 之间")


def _quality_reason_dimension_for_finding(dimension: str) -> str | None:
    for prefix, group in _QUALITY_REASON_FINDING_GROUPS.items():
        if dimension.startswith(prefix):
            return group
    return None


def _safe_quality_reason_text(value: str | None) -> str | None:
    if value is None:
        return None
    return _QUALITY_REASON_ID_RE.sub("证据片段", value).strip() or None


def _quality_reason_summary(
    score: float | None,
    grouped_findings: list[tuple[int, object]],
) -> str:
    if grouped_findings:
        messages = [
            _safe_quality_reason_text(getattr(finding, "message", ""))
            for _, finding in grouped_findings[:2]
        ]
        summary = "；".join(message for message in messages if message)
        if len(summary) > 300:
            summary = f"{summary[:297]}..."
        return f"主要原因：{summary}"
    if score is None:
        return "该维度缺少可计算数据，暂未形成评分。"
    return "当前评估未生成需要单独提示的问题项，分数由该维度子项按既定权重计算。"


def _quality_reason_dimension_summary(
    spec: _QualityReasonDimensionSpec,
    current: JobComprehensiveEvaluationResult,
    grouped_findings: list[tuple[int, object]],
) -> JobQualityReasonDimensionSummaryResult:
    score = getattr(current.scores, spec.score_field)
    severities = [
        str(getattr(finding, "severity")) for _, finding in grouped_findings
    ]
    highest_severity = (
        max(severities, key=lambda value: _QUALITY_REASON_SEVERITY_RANK[value])
        if severities
        else None
    )
    return JobQualityReasonDimensionSummaryResult(
        key=spec.key,
        label=spec.label,
        score=score,
        weight=spec.weight,
        summary=_quality_reason_summary(score, grouped_findings),
        finding_count=len(grouped_findings),
        highest_severity=highest_severity,
    )


def _quality_reason_finding(
    *,
    evaluation_id: str,
    finding_index: int,
    finding: object,
    evidence_by_segment: dict[str, str],
) -> JobQualityReasonFindingResult:
    segment_ids = list(getattr(finding, "evidence_segment_ids", ()))
    return JobQualityReasonFindingResult(
        finding_id=f"{evaluation_id}:finding:{finding_index}",
        severity=str(getattr(finding, "severity")),
        detail=_safe_quality_reason_text(getattr(finding, "message", "")) or "评分规则未提供说明。",
        remediation=_safe_quality_reason_text(
            getattr(finding, "remediation", None)
        ),
        source=str(getattr(finding, "source")),
        evidence_count=len(segment_ids),
        evidence_available=bool(segment_ids),
        evidence=[
            JobQualityReasonEvidenceResult(text=evidence_by_segment[segment_id])
            for segment_id in segment_ids[:3]
            if segment_id in evidence_by_segment
        ],
    )


def _quality_content_relation(
    row: ContentRelationDetailRecord,
    *,
    include_evidence: bool,
) -> JobQualityContentRelationResult:
    relation = row.relation
    source_raw_posting_id = relation.candidate_source_raw_posting_id
    if source_raw_posting_id == row.current.raw_posting_id:
        direction: QualityContentRelationDirection = "current_is_source"
    elif source_raw_posting_id == row.counterpart.raw_posting_id:
        direction = "current_is_derived"
    else:
        direction = "undirected"

    if row.current.raw_posting_id == relation.left_raw_posting_id:
        current_segment_ids = relation.left_evidence_segment_ids
        counterpart_segment_ids = relation.right_evidence_segment_ids
    else:
        current_segment_ids = relation.right_evidence_segment_ids
        counterpart_segment_ids = relation.left_evidence_segment_ids

    return JobQualityContentRelationResult(
        relation_type=cast(QualityContentRelationType, relation.relation_type),
        status=cast(QualityContentRelationStatus, relation.review_status),
        direction=direction,
        explanation=_quality_content_relation_explanation(
            relation_type=relation.relation_type,
            status=relation.review_status,
            direction=direction,
        ),
        current=JobQualityContentRelationPostingResult(
            title=row.current.title,
            company=row.current.company,
            source_name=row.current.source_name,
            source_type=row.current.source_type,
            source_url=row.current.source_url,
            published_at=row.current.published_at,
            collected_at=row.current.collected_at,
        ),
        counterpart=JobQualityContentRelationPostingResult(
            title=row.counterpart.title,
            company=row.counterpart.company,
            source_name=row.counterpart.source_name,
            source_type=row.counterpart.source_type,
            source_url=row.counterpart.source_url,
            published_at=row.counterpart.published_at,
            collected_at=row.counterpart.collected_at,
        ),
        exact_content_match=relation.exact_hash_match,
        copied_span_ratio=float(relation.copied_span_ratio),
        ngram_jaccard=float(relation.ngram_jaccard),
        semantic_similarity=(
            float(relation.semantic_similarity)
            if relation.semantic_similarity is not None
            else None
        ),
        template_overlap_ratio=float(relation.template_overlap_ratio),
        chronology_confidence=float(relation.chronology_confidence),
        directional_derivation_risk_score=(
            float(relation.directional_derivation_risk_score)
            if relation.directional_derivation_risk_score is not None
            else None
        ),
        current_evidence=_quality_content_relation_evidence(
            row.current.cleaning_result,
            current_segment_ids,
            include_evidence=include_evidence,
        ),
        counterpart_evidence=_quality_content_relation_evidence(
            row.counterpart.cleaning_result,
            counterpart_segment_ids,
            include_evidence=include_evidence,
        ),
    )


def _quality_content_relation_evidence(
    cleaning_result: dict[str, object],
    segment_ids: list[str],
    *,
    include_evidence: bool,
) -> list[JobQualityReasonEvidenceResult]:
    if not include_evidence:
        return []
    requested = set(segment_ids[:12])
    segments = cleaning_result.get("segments")
    if not isinstance(segments, list):
        return []
    evidence: list[JobQualityReasonEvidenceResult] = []
    seen: set[str] = set()
    for segment in segments:
        if not isinstance(segment, dict) or segment.get("segment_id") not in requested:
            continue
        raw_text = segment.get("source_text") or segment.get("text")
        if not isinstance(raw_text, str):
            continue
        safe_text = raw_text.strip()
        if not safe_text or safe_text in seen:
            continue
        seen.add(safe_text)
        evidence.append(
            JobQualityReasonEvidenceResult(
                text=(safe_text if len(safe_text) <= 500 else f"{safe_text[:497]}...")
            )
        )
        if len(evidence) == 3:
            break
    return evidence


def _quality_content_relation_explanation(
    *,
    relation_type: str,
    status: str,
    direction: QualityContentRelationDirection,
) -> str:
    if status != "auto_supported" or direction == "undirected":
        return (
            "跨数据源的非模板核心内容高度相似，但发布时间缺失、相同或不足以形成可靠先后关系，"
            "系统不判断复用方向。"
        )
    relation_label = {
        "EXACT_CONTENT_DUPLICATE": "核心内容完全一致",
        "SAME_POSTING_REPOST": "同一岗位内容重复发布",
        "REVISION_OF": "内容呈现前后修订关系",
        "TEMPLATE_SIMILAR_TO": "同企业岗位存在高比例核心内容复用",
        "CONTENT_DERIVED_FROM_CANDIDATE": "核心内容存在高比例复用",
    }.get(relation_type, "核心内容存在可验证重合")
    if direction == "current_is_derived":
        return f"跨数据源比较显示当前 JD 发布时间更晚，且{relation_label}，规则支持内容复用方向。"
    return f"跨数据源比较显示当前 JD 发布时间更早，另一条 JD {relation_label}。"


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
    "JobQualityContentRelationPostingResult",
    "JobQualityContentRelationResult",
    "JobQualityReasonDimensionDetailResult",
    "JobQualityReasonDimensionSummaryResult",
    "JobQualityReasonEvidenceResult",
    "JobQualityReasonFindingResult",
    "JobQualityReasonSubscoreResult",
    "JobQualityReasonsResult",
    "JobService",
    "JobSkillCountResult",
    "JobSkillInput",
    "JobSkillResult",
    "JobSourceResult",
    "JobSummaryResult",
    "JobTransitionError",
    "JobValidationError",
    "SkillConflictError",
    "SkillNotFoundError",
]
