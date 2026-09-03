from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field, replace
from datetime import datetime, timezone
from decimal import Decimal
from hashlib import sha256
import json
from math import isfinite
from typing import Any
from uuid import uuid4

from sqlalchemy.ext.asyncio import AsyncSession
from loguru import logger
from pydantic import ValidationError

from artifex.extraction.candidate_evidence import (
    CANDIDATE_EVIDENCE_BUILDER_VERSION,
    CandidateEvidenceProfile,
    build_candidate_evidence_profile,
)
from artifex.identity.types import WorkspaceContext
from artifex.matching.evidence_engine import (
    JOB_PROFILE_BUILDER_VERSION,
    MATCHING_ALGORITHM_VERSION,
    EvidenceMatchReport,
    EvidenceMatchingEngine,
    JobSkillGroup,
    JobSuccessProfile,
    RequirementAssessment,
    build_job_success_profile,
    evidence_coverage,
)
from artifex.llm.prompts.evidence_matching import (
    SKILL_GROUP_DISCOVERY_PROMPT_VERSION,
)
from artifex.matching.limits import (
    MAX_CANDIDATE_EVIDENCE_CHARS,
    MAX_CANDIDATE_NAME_CHARS,
    MAX_CANDIDATE_PROFICIENCY_CHARS,
    MAX_CANDIDATE_SKILL_NAME_CHARS,
    MAX_CANDIDATE_YEARS_EXPERIENCE,
    MAX_MANUAL_CANDIDATE_SKILLS,
    MAX_MATCH_IDENTIFIER_CHARS,
    MAX_RESUME_IDENTIFIER_CHARS,
)
from artifex.models.enums import RequirementType, ReviewStatus
from artifex.models.matching import (
    CandidateSkillEvidenceSource,
    MatchLevel,
    MatchResult,
    MatchStatus,
    SkillMatchType,
)
from artifex.ontology.skill import normalize_ontology_name
from artifex.models.matching_evidence import (
    CandidateEvidenceBuildRun,
    RequirementCategory,
    RequirementNecessity,
    RequirementVerdict,
)
from artifex.models.resume import (
    ResumeJobSkillMapping,
    ResumeParseRun,
    ResumeRunSkillReviewStatus,
)
from artifex.storage.postgres.jobs import JobDetailRow, JobRepository
from artifex.storage.postgres.matching import (
    MatchListItemRow,
    MatchListResult,
    MatchingRepository,
)
from artifex.storage.postgres.resumes import ResumeRepository


# 三档"支持"裁定与证据强度：评分时把裁定折成权重；简历工作台的差距报告用同一张
# 表决定「已具备 / 待提升」的归属（DIRECT / EQUIVALENT → 已具备，TRANSFERABLE →
# 待提升，见 artifex.matching.gaps），不再另用模型自报置信度的一套阈值。
REQUIREMENT_EVIDENCE_STRENGTHS: Mapping[RequirementVerdict, float] = {
    RequirementVerdict.DIRECT: 1.0,
    RequirementVerdict.EQUIVALENT: 0.85,
    RequirementVerdict.TRANSFERABLE: 0.65,
}
SUPPORTED_REQUIREMENT_VERDICTS = frozenset(REQUIREMENT_EVIDENCE_STRENGTHS)


@dataclass(frozen=True, slots=True)
class MatchedSkillDetail:
    skill_id: str
    skill_name: str
    candidate_evidence: str
    job_evidence_ids: list[str]
    score: float
    match_type: str
    # 岗位版本上真实的 required/preferred 标注。match_type 描述的是「怎么匹配上的」，
    # 不是「岗位要不要」，此前用它推断必备/加分是没有依据的。
    # 旧记录里没有这个键，回读时为 None，调用方必须按未知降级。
    requirement_type: str | None = None


@dataclass(frozen=True, slots=True)
class MissingSkillDetail:
    skill_id: str
    skill_name: str
    importance: float
    reason: str
    requirement_type: str | None = None


@dataclass(frozen=True, slots=True)
class AdvantageSkillDetail:
    skill_id: str
    skill_name: str
    reason: str


@dataclass(frozen=True, slots=True)
class MatchDetailResult:
    match_id: str
    target_job_id: str
    resume_id: str | None
    candidate_name: str | None
    overall_score: float
    dimension_scores: dict[str, float]
    matched_skills: list[MatchedSkillDetail]
    missing_skills: list[MissingSkillDetail]
    advantage_skills: list[AdvantageSkillDetail]
    status: str
    error_message: str | None
    match_level: MatchLevel
    created_at: datetime
    updated_at: datetime
    evidence_report: dict[str, Any] | None = None
    interview_recommendation: str | None = None
    eligibility_status: str | None = None
    candidate_evidence_run_id: str | None = None
    archived_at: datetime | None = None


@dataclass(frozen=True, slots=True)
class BoundMatchPreparation:
    """Exact, reviewable inputs and deterministic preview for one match write."""

    workspace_id: str
    target_job_id: str
    job_version_id: str
    job_version_number: int
    job_title: str
    resume_id: str
    resume_parse_run_id: str
    resume_run_no: int
    algorithm_version: str
    job_snapshot: dict[str, Any]
    resume_snapshot: dict[str, Any]
    detail: MatchDetailResult


@dataclass(frozen=True, slots=True)
class _JobSkillMatchSnapshot:
    skill_id: str
    skill_name: str
    weight: float
    evidence_ids: tuple[str, ...]
    requirement_type: str


@dataclass(frozen=True, slots=True)
class _CandidateMatchSnapshot:
    skill_map: dict[str, dict[str, Any]]
    skill_names: dict[str, str]
    content: dict[str, Any]
    evidence_profile: CandidateEvidenceProfile = field(
        default_factory=CandidateEvidenceProfile
    )
    source_segments: dict[str, str] = field(default_factory=dict)
    evidence_run_id: str | None = None


@dataclass(frozen=True, slots=True)
class MatchListItemResult:
    match_id: str
    target_job_id: str
    target_job_title: str | None
    resume_id: str | None
    candidate_name: str | None
    overall_score: float
    match_level: MatchLevel
    status: str
    created_at: datetime
    archived_at: datetime | None = None
    error_message: str | None = None
    interview_recommendation: str | None = None


@dataclass(frozen=True, slots=True)
class CandidateSkillInput:
    skill_id: str | None = None
    skill_name: str | None = None
    proficiency_level: str | None = None
    years_experience: float | None = None
    source: CandidateSkillEvidenceSource | None = None
    evidence: str | None = None


@dataclass(frozen=True, slots=True)
class CreateMatchCommand:
    workspace: WorkspaceContext
    target_job_id: str
    resume_id: str | None = None
    candidate_name: str | None = None
    candidate_skills: list[CandidateSkillInput] = field(default_factory=list)


@dataclass(frozen=True, slots=True)
class GetMatchDetailQuery:
    workspace: WorkspaceContext
    match_id: str


@dataclass(frozen=True, slots=True)
class ListMatchesQuery:
    workspace: WorkspaceContext
    page: int = 1
    page_size: int = 20
    job_id: str | None = None
    resume_id: str | None = None
    status_filter: MatchStatus | None = None
    archived: bool = False


@dataclass(frozen=True, slots=True)
class LatestMatchesByResumeQuery:
    workspace: WorkspaceContext
    resume_ids: tuple[str, ...]
    status_filter: MatchStatus | None = None


class JobNotFoundError(LookupError):
    pass


class ResumeNotFoundError(LookupError):
    pass


class MatchNotFoundError(LookupError):
    pass


class MatchArchiveConflictError(RuntimeError):
    """A running matching calculation must finish before it can be archived."""


class MatchAnalysisUnavailableError(RuntimeError):
    """A durable failed match exists, but its model could not finish safely."""

    def __init__(self, *, match_id: str, code: str, message: str) -> None:
        self.match_id = match_id
        self.code = code
        super().__init__(message)


class MatchInputChangedError(RuntimeError):
    """The reviewed inputs changed while the evidence model was running."""

    def __init__(self, match_id: str) -> None:
        self.match_id = match_id
        super().__init__("匹配期间岗位或简历校对版本已变化，请重新发起匹配")


class InvalidCandidateSourceError(ValueError):
    pass


class InvalidCandidateInputError(ValueError):
    pass


class CandidateSkillNotFoundError(LookupError):
    def __init__(self, skill_names: list[str]) -> None:
        self.skill_names = tuple(skill_names)
        super().__init__(", ".join(skill_names))


class DuplicateCandidateSkillError(ValueError):
    def __init__(self, skill_names: list[str]) -> None:
        self.skill_names = tuple(skill_names)
        super().__init__(", ".join(skill_names))


class BoundMatchConflictError(RuntimeError):
    """An Agent Action was rebound to a different persisted match result."""


def _validate_bounded_text(
    value: str | None,
    *,
    field_name: str,
    max_length: int,
) -> None:
    if value is None:
        return
    if (
        not isinstance(value, str)
        or not value.strip()
        or len(value.strip()) > max_length
    ):
        raise InvalidCandidateInputError(f"{field_name} 必须为 1-{max_length} 个字符")


def _validate_create_match_input(command: CreateMatchCommand) -> None:
    _validate_bounded_text(
        command.target_job_id,
        field_name="target_job_id",
        max_length=MAX_MATCH_IDENTIFIER_CHARS,
    )
    _validate_bounded_text(
        command.resume_id,
        field_name="resume_id",
        max_length=MAX_RESUME_IDENTIFIER_CHARS,
    )
    _validate_bounded_text(
        command.candidate_name,
        field_name="candidate_name",
        max_length=MAX_CANDIDATE_NAME_CHARS,
    )
    if len(command.candidate_skills) > MAX_MANUAL_CANDIDATE_SKILLS:
        raise InvalidCandidateInputError(
            f"candidate_skills 最多允许 {MAX_MANUAL_CANDIDATE_SKILLS} 项"
        )
    for index, item in enumerate(command.candidate_skills):
        if item.skill_id is None and item.skill_name is None:
            raise InvalidCandidateSourceError("候选技能必须提供 skill_id 或 skill_name")
        prefix = f"candidate_skills[{index}]"
        _validate_bounded_text(
            item.skill_id,
            field_name=f"{prefix}.skill_id",
            max_length=MAX_MATCH_IDENTIFIER_CHARS,
        )
        _validate_bounded_text(
            item.skill_name,
            field_name=f"{prefix}.skill_name",
            max_length=MAX_CANDIDATE_SKILL_NAME_CHARS,
        )
        _validate_bounded_text(
            item.proficiency_level,
            field_name=f"{prefix}.proficiency_level",
            max_length=MAX_CANDIDATE_PROFICIENCY_CHARS,
        )
        _validate_bounded_text(
            item.evidence,
            field_name=f"{prefix}.evidence",
            max_length=MAX_CANDIDATE_EVIDENCE_CHARS,
        )
        years = item.years_experience
        if years is not None and (
            isinstance(years, bool)
            or not isinstance(years, (int, float))
            or not isfinite(years)
            or not 0 <= years <= MAX_CANDIDATE_YEARS_EXPERIENCE
        ):
            raise InvalidCandidateInputError(
                f"{prefix}.years_experience 必须在 "
                f"0-{MAX_CANDIDATE_YEARS_EXPERIENCE} 之间"
            )


class MatchingService:
    def __init__(
        self,
        matching_repository: MatchingRepository,
        job_repository: JobRepository,
        resume_repository: ResumeRepository,
        session: AsyncSession,
        evidence_engine: EvidenceMatchingEngine | None = None,
    ) -> None:
        self._matching_repository = matching_repository
        self._job_repository = job_repository
        self._resume_repository = resume_repository
        self._session = session
        self._evidence_engine = evidence_engine or EvidenceMatchingEngine()

    async def create_match(self, command: CreateMatchCommand) -> MatchDetailResult:
        _validate_create_match_input(command)

        job_detail = await self._job_repository.get_by_id_with_version(
            command.target_job_id
        )
        if job_detail is None:
            raise JobNotFoundError(command.target_job_id)

        has_resume = command.resume_id is not None
        has_manual_skills = bool(command.candidate_skills)
        if has_resume == has_manual_skills:
            raise InvalidCandidateSourceError(
                "resume_id 与 candidate_skills 必须且只能提供一个"
            )

        latest_run: ResumeParseRun | None = None
        candidate_snapshot: _CandidateMatchSnapshot | None = None
        resume_snapshot: dict[str, Any] | None = None
        if command.resume_id is not None:
            resume = await self._resume_repository.get_active(command.resume_id)
            if resume is None:
                raise ResumeNotFoundError(command.resume_id)
            latest_run = await self._resume_repository.get_latest_confirmed_run(
                command.resume_id
            )
            if latest_run is None:
                raise ResumeNotFoundError(command.resume_id)

            all_job_skill_ids = {item.skill_id for item in job_detail.version.skills}
            candidate_snapshot = await self._load_resume_candidate_snapshot(
                latest_run,
                all_job_skill_ids=all_job_skill_ids,
            )
            resume_snapshot = self._resume_match_snapshot(
                command.resume_id,
                latest_run,
                candidate_snapshot,
            )

        candidate_skills = await self._resolve_candidate_skills(
            command.candidate_skills
        )

        match_id = f"match_{uuid4().hex[:12]}"
        job_version_id = job_detail.version.job_version_id
        resume_parse_run_id = (
            latest_run.parse_run_id if latest_run is not None else None
        )
        job_snapshot = self._job_match_snapshot(job_detail)

        match_record = MatchResult(
            workspace_id=command.workspace.workspace_id,
            match_id=match_id,
            target_job_id=command.target_job_id,
            resume_id=command.resume_id,
            job_version_id=job_version_id,
            resume_parse_run_id=resume_parse_run_id,
            algorithm_version=MATCHING_ALGORITHM_VERSION,
            candidate_name=command.candidate_name,
            status=MatchStatus.RUNNING.value,
        )

        try:
            result = await self._calculate_match(
                workspace_id=command.workspace.workspace_id,
                match_id=match_id,
                target_job_id=command.target_job_id,
                resume_id=command.resume_id,
                candidate_name=command.candidate_name,
                candidate_skills=candidate_skills,
                job_detail=job_detail,
                latest_run=latest_run,
                candidate_snapshot=candidate_snapshot,
            )
            await self._assert_create_inputs_unchanged(
                match_id=match_id,
                target_job_id=command.target_job_id,
                job_version_id=job_version_id,
                job_snapshot=job_snapshot,
                resume_id=command.resume_id,
                resume_parse_run_id=resume_parse_run_id,
                resume_snapshot=resume_snapshot,
            )
            self._apply_succeeded_result(match_record, result)
            self._matching_repository.add_match_result(match_record)
            # The evidence report rows reference the match aggregate.
            await self._matching_repository.flush()
            if result.evidence_report is not None:
                report = EvidenceMatchReport.model_validate(result.evidence_report)
                await self._matching_repository.persist_evidence_report(
                    workspace_id=command.workspace.workspace_id,
                    match_id=match_id,
                    report=report,
                    evidence_run_id=result.candidate_evidence_run_id,
                )
            await self._matching_repository.flush()
            await self._session.refresh(match_record)
            return self._build_detail_result(match_record)
        except MatchInputChangedError:
            await self._session.rollback()
            raise
        except Exception as error:
            await self._session.rollback()
            failure_message = _format_match_failure(error)
            failed_record = MatchResult(
                workspace_id=command.workspace.workspace_id,
                match_id=match_id,
                target_job_id=command.target_job_id,
                resume_id=command.resume_id,
                job_version_id=job_version_id,
                resume_parse_run_id=resume_parse_run_id,
                algorithm_version=MATCHING_ALGORITHM_VERSION,
                candidate_name=command.candidate_name,
                status=MatchStatus.FAILED.value,
                error_message=failure_message,
            )
            self._matching_repository.add_match_result(failed_record)
            await self._matching_repository.flush()
            # The request-scoped provider rolls back whenever the exception
            # escapes. Commit the diagnostic row before re-raising so the
            # advertised failed status can actually be queried afterwards.
            await self._session.commit()
            failure_code = _match_failure_code(error)
            if failure_code is not None:
                raise MatchAnalysisUnavailableError(
                    match_id=match_id,
                    code=failure_code,
                    message=failure_message,
                ) from error
            raise

    async def _assert_create_inputs_unchanged(
        self,
        *,
        match_id: str,
        target_job_id: str,
        job_version_id: str,
        job_snapshot: dict[str, Any],
        resume_id: str | None,
        resume_parse_run_id: str | None,
        resume_snapshot: dict[str, Any] | None,
    ) -> None:
        locked_job = await self._job_repository.get_by_id_for_update(target_job_id)
        current_job = await self._job_repository.get_by_id_with_version(target_job_id)
        if (
            locked_job is None
            or current_job is None
            or current_job.version.job_version_id != job_version_id
            or self._job_match_snapshot(current_job) != job_snapshot
        ):
            raise MatchInputChangedError(match_id)

        if resume_id is None:
            return
        if resume_parse_run_id is None or resume_snapshot is None:
            raise MatchInputChangedError(match_id)
        resume = await self._resume_repository.get_for_update(resume_id)
        if resume is None or resume.deleted_at is not None:
            raise MatchInputChangedError(match_id)
        current_run = await self._resume_repository.get_latest_confirmed_run(
            resume_id,
            for_update=True,
        )
        if current_run is None or current_run.parse_run_id != resume_parse_run_id:
            raise MatchInputChangedError(match_id)
        current_candidate = await self._load_resume_candidate_snapshot(
            current_run,
            all_job_skill_ids={item.skill_id for item in current_job.version.skills},
        )
        if (
            self._resume_match_snapshot(
                resume_id,
                current_run,
                current_candidate,
            )
            != resume_snapshot
        ):
            raise MatchInputChangedError(match_id)

    async def prepare_bound_resume_match(
        self,
        *,
        workspace_id: str,
        target_job_id: str,
        resume_id: str,
        job_version_id: str | None = None,
        resume_parse_run_id: str | None = None,
        for_update: bool = False,
    ) -> BoundMatchPreparation:
        """Resolve or reload the exact inputs used by an approved Agent Action."""

        exact_requested = job_version_id is not None or resume_parse_run_id is not None
        if exact_requested and (job_version_id is None or resume_parse_run_id is None):
            raise ValueError("exact match preparation requires both resource versions")

        if job_version_id is None:
            job_detail = await self._job_repository.get_published_version_detail(
                target_job_id,
                for_update=for_update,
            )
        else:
            job_detail = await self._job_repository.get_exact_version_detail(
                target_job_id,
                job_version_id,
                for_update=for_update,
            )
        if job_detail is None:
            raise JobNotFoundError(target_job_id)

        if resume_parse_run_id is None:
            parse_run = await self._resume_repository.get_latest_confirmed_run(
                resume_id,
                for_update=for_update,
            )
        else:
            parse_run = await self._resume_repository.get_confirmed_run(
                resume_id,
                resume_parse_run_id,
                for_update=for_update,
            )
        if parse_run is None:
            raise ResumeNotFoundError(resume_id)

        version = job_detail.version
        all_job_skill_ids = {item.skill_id for item in version.skills}
        candidate_snapshot = await self._load_resume_candidate_snapshot(
            parse_run,
            all_job_skill_ids=all_job_skill_ids,
        )
        job_version_id = version.job_version_id
        job_version_number = version.version
        job_title = version.job_name
        job_snapshot = self._job_match_snapshot(job_detail)
        resume_parse_run_id_value = parse_run.parse_run_id
        resume_run_no = parse_run.run_no
        resume_snapshot = self._resume_match_snapshot(
            resume_id,
            parse_run,
            candidate_snapshot,
        )
        detail = await self._calculate_match(
            workspace_id=workspace_id,
            match_id="match_preview",
            target_job_id=target_job_id,
            resume_id=resume_id,
            candidate_name=None,
            candidate_skills=[],
            job_detail=job_detail,
            latest_run=parse_run,
            candidate_snapshot=candidate_snapshot,
        )
        return BoundMatchPreparation(
            workspace_id=workspace_id,
            target_job_id=target_job_id,
            job_version_id=job_version_id,
            job_version_number=job_version_number,
            job_title=job_title,
            resume_id=resume_id,
            resume_parse_run_id=resume_parse_run_id_value,
            resume_run_no=resume_run_no,
            algorithm_version=MATCHING_ALGORITHM_VERSION,
            job_snapshot=job_snapshot,
            resume_snapshot=resume_snapshot,
            detail=detail,
        )

    async def bound_resume_match_inputs_unchanged(
        self,
        preparation: BoundMatchPreparation,
    ) -> bool:
        """Re-lock and compare exact Agent-bound inputs after model execution."""

        job_detail = await self._job_repository.get_exact_version_detail(
            preparation.target_job_id,
            preparation.job_version_id,
            for_update=True,
        )
        parse_run = await self._resume_repository.get_confirmed_run(
            preparation.resume_id,
            preparation.resume_parse_run_id,
            for_update=True,
        )
        if job_detail is None or parse_run is None:
            return False
        all_job_skill_ids = {item.skill_id for item in job_detail.version.skills}
        candidate_snapshot = await self._load_resume_candidate_snapshot(
            parse_run,
            all_job_skill_ids=all_job_skill_ids,
        )
        return (
            self._job_match_snapshot(job_detail) == preparation.job_snapshot
            and self._resume_match_snapshot(
                preparation.resume_id,
                parse_run,
                candidate_snapshot,
            )
            == preparation.resume_snapshot
        )

    async def persist_bound_resume_match(
        self,
        preparation: BoundMatchPreparation,
        *,
        agent_action_id: str,
        origin_tool_name: str,
        origin_tool_version: str,
    ) -> MatchDetailResult:
        """Write one exact Agent-derived match without committing the transaction."""

        existing = await self._matching_repository.get_match_by_agent_action(
            workspace_id=preparation.workspace_id,
            agent_action_id=agent_action_id,
            for_update=True,
        )
        if existing is not None:
            if (
                existing.target_job_id != preparation.target_job_id
                or existing.resume_id != preparation.resume_id
                or existing.job_version_id != preparation.job_version_id
                or existing.resume_parse_run_id != preparation.resume_parse_run_id
                or existing.algorithm_version != preparation.algorithm_version
                or existing.origin_tool_name != origin_tool_name
                or existing.origin_tool_version != origin_tool_version
                or existing.status != MatchStatus.SUCCEEDED.value
            ):
                raise BoundMatchConflictError(
                    "Agent Action is already bound to another match result"
                )
            return self._build_detail_result(existing)

        match_id = _agent_match_id(agent_action_id)
        record = MatchResult(
            workspace_id=preparation.workspace_id,
            match_id=match_id,
            target_job_id=preparation.target_job_id,
            resume_id=preparation.resume_id,
            job_version_id=preparation.job_version_id,
            resume_parse_run_id=preparation.resume_parse_run_id,
            agent_action_id=agent_action_id,
            algorithm_version=preparation.algorithm_version,
            origin_tool_name=origin_tool_name,
            origin_tool_version=origin_tool_version,
            candidate_name=None,
            status=MatchStatus.SUCCEEDED.value,
        )
        self._apply_succeeded_result(
            record,
            replace(preparation.detail, match_id=match_id),
        )
        self._matching_repository.add_match_result(record)
        await self._matching_repository.flush()
        if preparation.detail.evidence_report is not None:
            report = EvidenceMatchReport.model_validate(
                preparation.detail.evidence_report
            )
            await self._matching_repository.persist_evidence_report(
                workspace_id=preparation.workspace_id,
                match_id=match_id,
                report=report,
                evidence_run_id=preparation.detail.candidate_evidence_run_id,
            )
        await self._session.refresh(record)
        return self._build_detail_result(record)

    async def get_match_detail(
        self, query: GetMatchDetailQuery
    ) -> MatchDetailResult | None:
        _validate_bounded_text(
            query.match_id,
            field_name="match_id",
            max_length=MAX_MATCH_IDENTIFIER_CHARS,
        )
        record = await self._matching_repository.get_match_by_id(
            query.match_id, workspace_id=query.workspace.workspace_id
        )
        if record is None:
            return None
        return self._build_detail_result(record)

    async def list_matches(self, query: ListMatchesQuery) -> MatchListResult:
        _validate_bounded_text(
            query.job_id,
            field_name="job_id",
            max_length=MAX_MATCH_IDENTIFIER_CHARS,
        )
        _validate_bounded_text(
            query.resume_id,
            field_name="resume_id",
            max_length=MAX_RESUME_IDENTIFIER_CHARS,
        )
        result = await self._matching_repository.list_matches(
            workspace_id=query.workspace.workspace_id,
            page=query.page,
            page_size=query.page_size,
            job_id=query.job_id,
            resume_id=query.resume_id,
            status_filter=(
                query.status_filter.value if query.status_filter is not None else None
            ),
            archived=query.archived,
        )
        items = [self._build_list_item(row) for row in result.items]
        return MatchListResult(
            items=items,
            total=result.total,
            page=result.page,
            page_size=result.page_size,
        )

    async def latest_matches_by_resume(
        self,
        query: LatestMatchesByResumeQuery,
    ) -> dict[str, MatchListItemResult]:
        """Most recent match per resume for an already-bounded set of resume ids.

        Aggregate views need one score per candidate, not the whole match log.
        Asking for exactly that keeps the read bounded by the caller's snapshot
        instead of walking every page of workspace history.
        """

        for resume_id in query.resume_ids:
            _validate_bounded_text(
                resume_id,
                field_name="resume_id",
                max_length=MAX_RESUME_IDENTIFIER_CHARS,
            )
        rows = await self._matching_repository.latest_matches_by_resume(
            workspace_id=query.workspace.workspace_id,
            resume_ids=query.resume_ids,
            status_filter=(
                query.status_filter.value if query.status_filter is not None else None
            ),
        )
        return {
            resume_id: self._build_list_item(row) for resume_id, row in rows.items()
        }

    async def archive_match(
        self, *, workspace: WorkspaceContext, match_id: str
    ) -> MatchResult:
        _validate_bounded_text(
            match_id,
            field_name="match_id",
            max_length=MAX_MATCH_IDENTIFIER_CHARS,
        )
        record = await self._matching_repository.get_match_by_id(
            match_id, workspace_id=workspace.workspace_id
        )
        if record is None:
            raise MatchNotFoundError(match_id)
        if record.status in {MatchStatus.PENDING.value, MatchStatus.RUNNING.value}:
            raise MatchArchiveConflictError("匹配分析尚未完成，暂时不能归档")
        if record.archived_at is None:
            record.archived_at = datetime.now(timezone.utc)
            await self._matching_repository.flush()
        return record

    async def unarchive_match(
        self, *, workspace: WorkspaceContext, match_id: str
    ) -> MatchResult:
        _validate_bounded_text(
            match_id,
            field_name="match_id",
            max_length=MAX_MATCH_IDENTIFIER_CHARS,
        )
        record = await self._matching_repository.get_match_by_id(
            match_id, workspace_id=workspace.workspace_id
        )
        if record is None:
            raise MatchNotFoundError(match_id)
        if record.archived_at is not None:
            record.archived_at = None
            await self._matching_repository.flush()
        return record

    def _build_detail_result(self, record: MatchResult) -> MatchDetailResult:
        matched_skills: list[MatchedSkillDetail] = []
        if record.matched_skills:
            for s in record.matched_skills:
                matched_skills.append(
                    MatchedSkillDetail(
                        skill_id=s.get("skill_id", ""),
                        skill_name=s.get("skill_name", ""),
                        candidate_evidence=s.get("candidate_evidence", ""),
                        job_evidence_ids=s.get("job_evidence_ids", []),
                        score=s.get("score", 0.0),
                        match_type=s.get("match_type", "exact"),
                        requirement_type=s.get("requirement_type"),
                    )
                )

        missing_skills: list[MissingSkillDetail] = []
        if record.missing_skills:
            for s in record.missing_skills:
                missing_skills.append(
                    MissingSkillDetail(
                        skill_id=s.get("skill_id", ""),
                        skill_name=s.get("skill_name", ""),
                        importance=s.get("importance", 0.0),
                        reason=s.get("reason", ""),
                        requirement_type=s.get("requirement_type"),
                    )
                )

        advantage_skills: list[AdvantageSkillDetail] = []
        if record.advantage_skills:
            for s in record.advantage_skills:
                advantage_skills.append(
                    AdvantageSkillDetail(
                        skill_id=s.get("skill_id", ""),
                        skill_name=s.get("skill_name", ""),
                        reason=s.get("reason", ""),
                    )
                )

        overall_score = float(record.overall_score or 0)
        match_level = self._get_match_level(overall_score)

        raw_scores = record.dimension_scores or {}
        dimension_scores = {
            "required_skills": raw_scores.get("required_skills", 0.0),
            "preferred_skills": raw_scores.get("preferred_skills", 0.0),
            "project_experience": raw_scores.get("project_experience", 0.0),
            "domain_experience": raw_scores.get("domain_experience", 0.0),
        }

        return MatchDetailResult(
            match_id=record.match_id,
            target_job_id=record.target_job_id,
            resume_id=record.resume_id,
            candidate_name=record.candidate_name,
            overall_score=overall_score,
            dimension_scores=dimension_scores,
            matched_skills=matched_skills,
            missing_skills=missing_skills,
            advantage_skills=advantage_skills,
            status=record.status,
            error_message=record.error_message,
            match_level=match_level,
            created_at=record.created_at,
            updated_at=record.updated_at,
            evidence_report=record.evidence_report,
            interview_recommendation=record.interview_recommendation,
            eligibility_status=record.eligibility_status,
            candidate_evidence_run_id=record.candidate_evidence_run_id,
            archived_at=record.archived_at,
        )

    def _build_list_item(self, row: MatchListItemRow) -> MatchListItemResult:
        overall_score = float(row.match.overall_score or 0)
        match_level = self._get_match_level(overall_score)
        return MatchListItemResult(
            match_id=row.match.match_id,
            target_job_id=row.match.target_job_id,
            target_job_title=row.job_title,
            resume_id=row.match.resume_id,
            candidate_name=row.match.candidate_name,
            overall_score=overall_score,
            match_level=match_level,
            status=row.match.status,
            created_at=row.match.created_at,
            archived_at=row.match.archived_at,
            error_message=row.match.error_message,
            interview_recommendation=row.match.interview_recommendation,
        )

    @staticmethod
    def _get_match_level(score: float) -> MatchLevel:
        if score >= 0.8:
            return MatchLevel.EXCELLENT
        elif score >= 0.6:
            return MatchLevel.GOOD
        elif score >= 0.4:
            return MatchLevel.FAIR
        else:
            return MatchLevel.POOR

    async def _resolve_candidate_skills(
        self,
        candidate_skills: list[CandidateSkillInput],
    ) -> list[CandidateSkillInput]:
        if any(
            item.skill_id is None and item.skill_name is None
            for item in candidate_skills
        ):
            raise InvalidCandidateSourceError("候选技能必须提供 skill_id 或 skill_name")
        skill_ids = [
            item.skill_id for item in candidate_skills if item.skill_id is not None
        ]
        names = [
            normalize_ontology_name(item.skill_name)
            for item in candidate_skills
            if item.skill_id is None and item.skill_name is not None
        ]
        skills_by_id = (
            await self._job_repository.get_skills_by_ids(list(dict.fromkeys(skill_ids)))
            if skill_ids
            else []
        )
        skill_by_id = {
            skill.skill_id: skill
            for skill in skills_by_id
            if skill.status != ReviewStatus.ARCHIVED.value
        }
        skill_by_name = (
            await self._job_repository.get_skills_by_normalized_names(
                list(dict.fromkeys(names))
            )
            if names
            else {}
        )
        unresolved: list[str] = []
        resolved: list[CandidateSkillInput] = []
        for item in candidate_skills:
            if item.skill_id is not None:
                skill = skill_by_id.get(item.skill_id)
                if skill is None:
                    unresolved.append(item.skill_id)
                    continue
                resolved.append(replace(item, skill_name=skill.name))
                continue
            if item.skill_name is None:  # guarded above; keeps narrowing explicit
                raise RuntimeError("candidate skill identity validation drifted")
            skill = skill_by_name.get(normalize_ontology_name(item.skill_name))
            if skill is None:
                unresolved.append(item.skill_name)
                continue
            resolved.append(
                replace(item, skill_id=skill.skill_id, skill_name=skill.name)
            )
        if unresolved:
            raise CandidateSkillNotFoundError(unresolved)
        seen_skill_ids: set[str] = set()
        duplicate_names: list[str] = []
        for item in resolved:
            if item.skill_id is None:
                raise RuntimeError("candidate skill resolution lost its identity")
            if item.skill_id in seen_skill_ids:
                duplicate_names.append(item.skill_name or item.skill_id)
            else:
                seen_skill_ids.add(item.skill_id)
        if duplicate_names:
            raise DuplicateCandidateSkillError(list(dict.fromkeys(duplicate_names)))
        return resolved

    async def _calculate_match(
        self,
        *,
        workspace_id: str,
        match_id: str,
        target_job_id: str,
        resume_id: str | None,
        candidate_name: str | None,
        candidate_skills: list[CandidateSkillInput],
        job_detail: JobDetailRow,
        latest_run: ResumeParseRun | None,
        candidate_snapshot: _CandidateMatchSnapshot | None = None,
    ) -> MatchDetailResult:
        version = job_detail.version
        required_job_skills = [
            _JobSkillMatchSnapshot(
                skill_id=item.skill_id,
                skill_name=item.skill.name if item.skill else item.skill_id,
                weight=float(item.weight),
                evidence_ids=tuple(evidence.evidence_id for evidence in item.evidences),
                requirement_type=item.requirement_type,
            )
            for item in version.skills
            if item.requirement_type == RequirementType.REQUIRED.value
        ]
        preferred_job_skills = [
            _JobSkillMatchSnapshot(
                skill_id=item.skill_id,
                skill_name=item.skill.name if item.skill else item.skill_id,
                weight=float(item.weight),
                evidence_ids=tuple(evidence.evidence_id for evidence in item.evidences),
                requirement_type=item.requirement_type,
            )
            for item in version.skills
            if item.requirement_type == RequirementType.PREFERRED.value
        ]
        resume_skill_map: dict[str, dict[str, Any]] = {}
        resume_skill_names: dict[str, str] = {}
        all_job_skill_ids = {
            item.skill_id for item in [*required_job_skills, *preferred_job_skills]
        }

        if resume_id is not None:
            if latest_run is None:
                raise InvalidCandidateSourceError("简历解析结果不存在")
            candidate_snapshot = (
                candidate_snapshot
                or await self._load_resume_candidate_snapshot(
                    latest_run,
                    all_job_skill_ids=all_job_skill_ids,
                )
            )
            resume_skill_map = candidate_snapshot.skill_map
            resume_skill_names = candidate_snapshot.skill_names
        else:
            for item in candidate_skills:
                if item.skill_id is not None:
                    resume_skill_map[item.skill_id] = {
                        "resume_skill_id": item.skill_id,
                        "mapping_type": SkillMatchType.EXACT.value,
                        "confidence": 1.0,
                        "evidence": item.evidence or item.skill_name or "",
                    }
                    resume_skill_names[item.skill_id] = item.skill_name or item.skill_id
            candidate_snapshot = self._manual_candidate_snapshot(
                match_id=match_id,
                candidate_skills=candidate_skills,
                skill_map=resume_skill_map,
                skill_names=resume_skill_names,
            )

        if candidate_snapshot is None:
            raise RuntimeError("candidate evidence snapshot was not initialized")

        extra_skill_ids = [
            skill_id
            for skill_id in resume_skill_map
            if skill_id not in all_job_skill_ids and skill_id not in resume_skill_names
        ]
        if extra_skill_ids:
            extra_skills = await self._job_repository.get_skills_by_ids(extra_skill_ids)
            for skill in extra_skills:
                resume_skill_names[skill.skill_id] = skill.name

        cached_profile_payload = (
            await self._matching_repository.get_job_success_profile(
                workspace_id=workspace_id,
                job_version_id=str(version.job_version_id),
                builder_version=JOB_PROFILE_BUILDER_VERSION,
            )
        )
        job_profile: JobSuccessProfile | None = None
        if isinstance(cached_profile_payload, dict):
            try:
                validated_profile = JobSuccessProfile.model_validate(
                    cached_profile_payload
                )
            except ValueError:
                validated_profile = None
            if (
                validated_profile is not None
                and validated_profile.skill_group_prompt_version
                == SKILL_GROUP_DISCOVERY_PROMPT_VERSION
            ):
                job_profile = validated_profile
        if job_profile is None:
            job_evidence_ids = list(
                dict.fromkeys(
                    evidence_id
                    for item in [*required_job_skills, *preferred_job_skills]
                    for evidence_id in item.evidence_ids
                )
            )
            evidence_text_rows = await self._job_repository.get_evidence_texts_by_ids(
                job_evidence_ids
            )
            job_evidence_texts = (
                evidence_text_rows if isinstance(evidence_text_rows, dict) else {}
            )
            job_profile = build_job_success_profile(
                job_detail,
                job_evidence_texts=job_evidence_texts,
            )
        # All ORM-backed inputs have been converted to immutable snapshots.
        # Release the read transaction before waiting on the evidence model.
        await self._session.rollback()
        report = await self._evidence_engine.evaluate(
            job_profile=job_profile,
            candidate_profile=candidate_snapshot.evidence_profile,
            source_segments=candidate_snapshot.source_segments,
            skill_map=resume_skill_map,
        )
        requirement_by_id = {
            item.requirement_id: item for item in report.job_profile.requirements
        }
        assessments_by_skill = {
            requirement_by_id[item.requirement_id].canonical_skill_id: item
            for item in report.assessments
            if requirement_by_id[item.requirement_id].canonical_skill_id is not None
        }
        required_group_skill_ids = {
            skill_id
            for group in report.job_profile.skill_groups
            if group.necessity is RequirementNecessity.REQUIRED
            for skill_id in group.member_skill_ids
        }
        effective_required_job_skills = [
            *required_job_skills,
            *[
                item
                for item in preferred_job_skills
                if item.skill_id in required_group_skill_ids
            ],
        ]
        effective_preferred_job_skills = [
            item
            for item in preferred_job_skills
            if item.skill_id not in required_group_skill_ids
        ]
        required_score, required_matched, required_missing = self._score_skill_group(
            effective_required_job_skills,
            resume_skill_map,
            assessments_by_skill,
            report.job_profile.skill_groups,
        )
        preferred_score, preferred_matched, preferred_missing = self._score_skill_group(
            effective_preferred_job_skills,
            resume_skill_map,
            assessments_by_skill,
            report.job_profile.skill_groups,
        )
        project_assessments = [
            item
            for item in report.assessments
            if item.category
            in {RequirementCategory.MISSION, RequirementCategory.RESPONSIBILITY}
        ]
        domain_assessments = [
            item
            for item in report.assessments
            if item.category is RequirementCategory.SCENARIO
        ]
        dimension_scores = {
            "required_skills": required_score,
            "preferred_skills": preferred_score,
            "project_experience": evidence_coverage(project_assessments),
            "domain_experience": evidence_coverage(domain_assessments),
        }
        weighted_dimensions = [
            (0.50, dimension_scores["project_experience"], bool(project_assessments)),
            (0.30, required_score, bool(effective_required_job_skills)),
            (0.20, dimension_scores["domain_experience"], bool(domain_assessments)),
        ]
        active_weight = sum(
            weight for weight, _, active in weighted_dimensions if active
        )
        overall_score = (
            sum(
                weight * value
                for weight, value, active in weighted_dimensions
                if active
            )
            / active_weight
            if active_weight
            else evidence_coverage(report.assessments)
        )
        matched_skills = [*required_matched, *preferred_matched]
        missing_skills = [*required_missing, *preferred_missing]
        advantage_skills: list[AdvantageSkillDetail] = []
        for skill_id in resume_skill_map:
            if skill_id not in all_job_skill_ids:
                skill_name = resume_skill_names.get(skill_id, skill_id)
                advantage_skills.append(
                    AdvantageSkillDetail(
                        skill_id=skill_id,
                        skill_name=skill_name,
                        reason="候选者具备岗位未明确要求的相关技能",
                    )
                )

        now = datetime.now(timezone.utc)
        return MatchDetailResult(
            match_id=match_id,
            target_job_id=target_job_id,
            resume_id=resume_id,
            candidate_name=candidate_name,
            overall_score=overall_score,
            dimension_scores=dimension_scores,
            matched_skills=matched_skills,
            missing_skills=missing_skills,
            advantage_skills=advantage_skills,
            status=MatchStatus.SUCCEEDED.value,
            error_message=None,
            match_level=self._get_match_level(overall_score),
            created_at=now,
            updated_at=now,
            evidence_report=report.model_dump(mode="json"),
            interview_recommendation=report.recommendation.value,
            eligibility_status=report.eligibility.value,
            candidate_evidence_run_id=candidate_snapshot.evidence_run_id,
        )

    async def _load_resume_candidate_snapshot(
        self,
        parse_run: ResumeParseRun,
        *,
        all_job_skill_ids: set[str],
    ) -> _CandidateMatchSnapshot:
        all_run_skills = await self._resume_repository.list_run_skills(
            parse_run.parse_run_id
        )
        run_skills = [
            item
            for item in all_run_skills
            if (getattr(item, "review_status", None) or "unreviewed") != "removed"
        ]

        def effective_name(item: Any) -> str:
            return getattr(item, "name_override", None) or item.extracted_name

        def name_was_changed(item: Any) -> bool:
            override = getattr(item, "name_override", None)
            return isinstance(override, str) and normalize_ontology_name(
                override
            ) != normalize_ontology_name(item.extracted_name)

        unresolved_names = [
            normalize_ontology_name(effective_name(item))
            for item in run_skills
            if name_was_changed(item)
            or not isinstance(getattr(item, "canonical_skill_id", None), str)
        ]
        canonical_by_name = (
            await self._job_repository.get_skills_by_normalized_names(
                list(dict.fromkeys(unresolved_names))
            )
            if unresolved_names
            else {}
        )
        if not isinstance(canonical_by_name, dict):
            canonical_by_name = {}
        resolved_skill_ids = [
            item.resume_skill_id
            for item in run_skills
            if item.resume_skill_id is not None
            and not name_was_changed(item)
            and not isinstance(getattr(item, "canonical_skill_id", None), str)
            and normalize_ontology_name(effective_name(item)) not in canonical_by_name
        ]
        mappings = await self._resume_repository.list_mappings(
            list(dict.fromkeys(resolved_skill_ids))
        )
        mapping_by_resume_skill: dict[str, list[ResumeJobSkillMapping]] = {}
        for mapping in mappings:
            mapping_by_resume_skill.setdefault(mapping.resume_skill_id, []).append(
                mapping
            )

        skill_map: dict[str, dict[str, Any]] = {}
        skill_names: dict[str, str] = {}
        cleaning = parse_run.cleaning_result
        cleaning = cleaning if isinstance(cleaning, dict) else {}
        source_segments = {
            item["segment_id"]: item["text"]
            for item in cleaning.get("segments", [])
            if isinstance(item, dict)
            and isinstance(item.get("segment_id"), str)
            and isinstance(item.get("text"), str)
        }
        effective_canonical_ids: dict[str, str | None] = {}
        for run_skill in run_skills:
            canonical_skill_id = (
                None
                if name_was_changed(run_skill)
                else getattr(run_skill, "canonical_skill_id", None)
            )
            canonical = canonical_by_name.get(
                normalize_ontology_name(effective_name(run_skill))
            )
            if not isinstance(canonical_skill_id, str) and canonical is not None:
                canonical_skill_id = canonical.skill_id
            effective_canonical_ids[run_skill.resume_run_skill_id] = (
                canonical_skill_id if isinstance(canonical_skill_id, str) else None
            )
            evidence_text = "\n".join(
                source_segments[segment_id]
                for segment_id in (run_skill.evidence_segment_ids or [])
                if segment_id in source_segments
            )
            if isinstance(canonical_skill_id, str):
                skill_map[canonical_skill_id] = {
                    "resume_skill_id": run_skill.resume_skill_id,
                    "mapping_type": SkillMatchType.EXACT.value,
                    "confidence": float(run_skill.confidence),
                    "evidence": evidence_text or effective_name(run_skill),
                    "evidence_segment_ids": list(run_skill.evidence_segment_ids or []),
                }
                if canonical is not None:
                    skill_names[canonical_skill_id] = canonical.name
                continue
            if run_skill.resume_skill_id is None or name_was_changed(run_skill):
                continue
            for mapping in mapping_by_resume_skill.get(run_skill.resume_skill_id, []):
                skill_map[mapping.job_skill_id] = {
                    "resume_skill_id": mapping.resume_skill_id,
                    "mapping_type": mapping.mapping_type,
                    "confidence": float(mapping.confidence),
                    "evidence": evidence_text or effective_name(run_skill),
                    "evidence_segment_ids": list(run_skill.evidence_segment_ids or []),
                }

        extra_skill_ids = sorted(set(skill_map).difference(all_job_skill_ids))
        extra_skills = (
            await self._job_repository.get_skills_by_ids(extra_skill_ids)
            if extra_skill_ids
            else []
        )
        skill_names.update({item.skill_id: item.name for item in extra_skills})
        parsed = parse_run.parsed_result
        parsed = parsed if isinstance(parsed, dict) else {}
        review = await self._resume_repository.get_review(parse_run.parse_run_id)
        profile_overrides = (
            dict(review.profile_overrides or {}) if review is not None else {}
        )
        work_experiences = _reviewed_profile_collection(
            parsed.get("work_experiences"),
            profile_overrides.get("experiences"),
            item_prefix="exp_",
            value_key="name",
        )
        project_experiences = _reviewed_profile_collection(
            parsed.get("project_experiences"),
            profile_overrides.get("projects"),
            item_prefix="proj_",
            value_key="project_name",
        )
        requires_reviewed_profile = _review_mutated_candidate_profile(
            profile_overrides
        ) or any(
            name_was_changed(item)
            or getattr(item, "review_status", None)
            == ResumeRunSkillReviewStatus.REMOVED.value
            or bool(getattr(item, "is_manual", False))
            for item in all_run_skills
        )
        raw_profile = parsed.get("evidence_profile")
        if isinstance(raw_profile, dict) and not requires_reviewed_profile:
            evidence_profile = CandidateEvidenceProfile.model_validate(
                raw_profile,
                context={"evidence_segment_ids": set(source_segments)},
            )
        else:
            previous_profile = _validated_previous_profile(raw_profile, source_segments)
            rebuilt_profile = build_candidate_evidence_profile(
                parse_run_id=parse_run.parse_run_id,
                cleaning_result=cleaning,
                work_experiences=work_experiences,
                project_experiences=project_experiences,
                skills=[
                    {
                        "name": effective_name(item),
                        "evidence_segment_ids": list(item.evidence_segment_ids or []),
                    }
                    for item in run_skills
                ],
                previous_profile=previous_profile,
            )
            if (
                previous_profile is not None
                and previous_profile.episodes
                and not rebuilt_profile.episodes
            ):
                # 曾经成功构建的证据被重建成 0 条，说明复核后的重建丢了全部
                # 证据绑定；报警并回退，而不是静默给出"证据不足"。
                logger.error(
                    "Candidate evidence rebuild lost all episodes: "
                    "parse_run={} previous_episodes={} work={} projects={}",
                    parse_run.parse_run_id,
                    len(previous_profile.episodes),
                    len(work_experiences),
                    len(project_experiences),
                )
                evidence_profile = previous_profile.model_copy(
                    update={
                        "warnings": [
                            *previous_profile.warnings,
                            "复核后重建候选证据失败，已回退到解析阶段的证据档案",
                        ]
                    }
                )
            else:
                evidence_profile = rebuilt_profile
        evidence_run = await self._resume_repository.get_candidate_evidence_run(
            parse_run.parse_run_id,
            builder_version=CANDIDATE_EVIDENCE_BUILDER_VERSION,
        )
        evidence_run_id = (
            evidence_run.evidence_run_id
            if isinstance(evidence_run, CandidateEvidenceBuildRun)
            and not requires_reviewed_profile
            else None
        )
        content = {
            "run_skills": [
                {
                    "resume_run_skill_id": item.resume_run_skill_id,
                    "source_skill_index": item.source_skill_index,
                    "resume_skill_id": item.resume_skill_id,
                    "canonical_skill_id": (
                        effective_canonical_ids.get(item.resume_run_skill_id)
                    ),
                    "extracted_name": item.extracted_name,
                    "effective_name": effective_name(item),
                    "effective_level": getattr(item, "level_override", None)
                    or item.level,
                    "review_status": getattr(item, "review_status", None)
                    or "unreviewed",
                    "resolution_status": item.resolution_status,
                }
                for item in run_skills
            ],
            "mappings": [
                {
                    "resume_skill_id": item.resume_skill_id,
                    "job_skill_id": item.job_skill_id,
                    "mapping_type": item.mapping_type,
                    "confidence": str(item.confidence),
                    "mapping_source": item.mapping_source,
                    "is_active": item.is_active,
                }
                for item in mappings
            ],
            "extra_skill_names": dict(sorted(skill_names.items())),
            "candidate_evidence_run_id": evidence_run_id,
            "review_status": review.status if review is not None else None,
            "review_revision": review.revision if review is not None else None,
            "profile_overrides": profile_overrides,
            "episode_ids": [item.episode_id for item in evidence_profile.episodes],
            "claim_ids": [item.claim_id for item in evidence_profile.capability_claims],
        }
        return _CandidateMatchSnapshot(
            skill_map=skill_map,
            skill_names=skill_names,
            content=content,
            evidence_profile=evidence_profile,
            source_segments=source_segments,
            evidence_run_id=evidence_run_id,
        )

    @staticmethod
    def _manual_candidate_snapshot(
        *,
        match_id: str,
        candidate_skills: list[CandidateSkillInput],
        skill_map: dict[str, dict[str, Any]],
        skill_names: dict[str, str],
    ) -> _CandidateMatchSnapshot:
        segments: list[dict[str, str]] = []
        work: list[dict[str, Any]] = []
        projects: list[dict[str, Any]] = []
        extracted_skills: list[dict[str, Any]] = []
        for index, item in enumerate(candidate_skills):
            if not item.evidence or item.source not in {
                CandidateSkillEvidenceSource.WORK_EXPERIENCE,
                CandidateSkillEvidenceSource.PROJECT_EXPERIENCE,
            }:
                continue
            segment_id = (
                "seg_"
                + sha256(
                    (match_id + "\x1f" + str(index) + "\x1f" + item.evidence).encode(
                        "utf-8"
                    )
                ).hexdigest()[:16]
            )
            segments.append({"segment_id": segment_id, "text": item.evidence})
            experience = {
                "title": item.skill_name or item.skill_id or "候选人提供的经历",
                "description": item.evidence,
                "evidence_segment_ids": [segment_id],
            }
            if item.source is CandidateSkillEvidenceSource.WORK_EXPERIENCE:
                work.append(experience)
            else:
                projects.append(experience)
            extracted_skills.append(
                {
                    "name": item.skill_name or item.skill_id,
                    "evidence_segment_ids": [segment_id],
                }
            )
        profile = build_candidate_evidence_profile(
            parse_run_id=match_id,
            cleaning_result={"segments": segments},
            work_experiences=work,
            project_experiences=projects,
            skills=extracted_skills,
        )
        return _CandidateMatchSnapshot(
            skill_map=skill_map,
            skill_names=skill_names,
            content={},
            evidence_profile=profile,
            source_segments={item["segment_id"]: item["text"] for item in segments},
        )

    @staticmethod
    def _job_match_snapshot(job_detail: JobDetailRow) -> dict[str, Any]:
        version = job_detail.version
        return {
            "target_job_id": job_detail.job.job_id,
            "job_version_id": version.job_version_id,
            "version": version.version,
            "job_name": version.job_name,
            "definition": version.definition,
            "responsibilities": [item.content for item in version.responsibilities],
            "scenarios": [item.content for item in version.scenarios],
            "review_status": version.review_status,
            "skills": sorted(
                (
                    {
                        "job_version_skill_id": item.job_version_skill_id,
                        "skill_id": item.skill_id,
                        "skill_name": (
                            item.skill.name if item.skill is not None else item.skill_id
                        ),
                        "requirement_type": item.requirement_type,
                        "weight": str(item.weight),
                        "confidence": str(item.confidence),
                        "evidence_ids": sorted(
                            evidence.evidence_id for evidence in item.evidences
                        ),
                    }
                    for item in version.skills
                ),
                key=lambda item: (item["requirement_type"], item["skill_id"]),
            ),
        }

    @staticmethod
    def _resume_match_snapshot(
        resume_id: str,
        parse_run: ResumeParseRun,
        candidate_snapshot: _CandidateMatchSnapshot,
    ) -> dict[str, Any]:
        return {
            "resume_id": resume_id,
            "parse_run_id": parse_run.parse_run_id,
            "run_no": parse_run.run_no,
            "status": parse_run.status,
            "cleaned_content_hash": parse_run.cleaned_content_hash,
            "extraction_fingerprint": parse_run.extraction_fingerprint,
            "parser_version": parse_run.parser_version,
            "prompt_version": parse_run.prompt_version,
            "schema_version": parse_run.schema_version,
            "extractor_version": parse_run.extractor_version,
            "candidate_skills": candidate_snapshot.content,
        }

    @staticmethod
    def _apply_succeeded_result(
        record: MatchResult,
        result: MatchDetailResult,
    ) -> None:
        record.status = MatchStatus.SUCCEEDED.value
        record.overall_score = Decimal(str(result.overall_score))
        record.dimension_scores = result.dimension_scores
        record.matched_skills = [
            {
                "skill_id": item.skill_id,
                "skill_name": item.skill_name,
                "candidate_evidence": item.candidate_evidence,
                "job_evidence_ids": item.job_evidence_ids,
                "score": item.score,
                "match_type": item.match_type,
                "requirement_type": item.requirement_type,
            }
            for item in result.matched_skills
        ]
        record.missing_skills = [
            {
                "skill_id": item.skill_id,
                "skill_name": item.skill_name,
                "importance": item.importance,
                "reason": item.reason,
                "requirement_type": item.requirement_type,
            }
            for item in result.missing_skills
        ]
        record.advantage_skills = [
            {
                "skill_id": item.skill_id,
                "skill_name": item.skill_name,
                "reason": item.reason,
            }
            for item in result.advantage_skills
        ]
        record.interview_recommendation = result.interview_recommendation
        record.eligibility_status = result.eligibility_status
        record.evidence_report = result.evidence_report
        record.candidate_evidence_run_id = result.candidate_evidence_run_id
        if result.evidence_report is not None:
            report = EvidenceMatchReport.model_validate(result.evidence_report)
            record.job_profile_run_id = report.job_profile.job_profile_run_id
            record.project_experience = [
                item.model_dump(mode="json")
                for item in report.assessments
                if item.category
                in {RequirementCategory.MISSION, RequirementCategory.RESPONSIBILITY}
                and item.episode_ids
            ]
            record.domain_experience = [
                item.model_dump(mode="json")
                for item in report.assessments
                if item.category is RequirementCategory.SCENARIO and item.episode_ids
            ]

    def _score_skill_group(
        self,
        job_skills: list[_JobSkillMatchSnapshot],
        resume_skill_map: dict[str, dict[str, Any]],
        assessments_by_skill: dict[str, RequirementAssessment],
        skill_groups: Sequence[JobSkillGroup] = (),
    ) -> tuple[float, list[MatchedSkillDetail], list[MissingSkillDetail]]:
        if not job_skills:
            return 0.0, [], []
        matched: list[MatchedSkillDetail] = []
        missing: list[MissingSkillDetail] = []
        supported_weight = 0.0
        total_weight = 0.0
        supported_verdicts = SUPPORTED_REQUIREMENT_VERDICTS
        evidence_strengths = REQUIREMENT_EVIDENCE_STRENGTHS
        skills_by_id = {item.skill_id: item for item in job_skills}
        relevant_groups = [
            group
            for group in skill_groups
            if set(group.member_skill_ids) <= set(skills_by_id)
        ]
        grouped_skill_ids = {
            skill_id for group in relevant_groups for skill_id in group.member_skill_ids
        }

        def add_matched(
            item: _JobSkillMatchSnapshot,
            assessment: RequirementAssessment,
        ) -> None:
            skill_name = item.skill_name
            skill_info = resume_skill_map.get(item.skill_id)
            if assessment.verdict is RequirementVerdict.TRANSFERABLE:
                match_type = SkillMatchType.RELATED.value
            elif assessment.verdict is RequirementVerdict.EQUIVALENT:
                match_type = SkillMatchType.EQUIVALENT.value
            else:
                match_type = (
                    skill_info.get("mapping_type", SkillMatchType.EXACT.value)
                    if skill_info is not None
                    else SkillMatchType.EXACT.value
                )
            matched.append(
                MatchedSkillDetail(
                    skill_id=item.skill_id,
                    skill_name=skill_name,
                    candidate_evidence=(
                        "；".join(assessment.proven_facts)
                        if assessment.proven_facts
                        else skill_info.get("evidence", "")
                        if skill_info is not None
                        else ""
                    ),
                    job_evidence_ids=list(item.evidence_ids),
                    score=assessment.confidence,
                    match_type=match_type,
                    requirement_type=getattr(item, "requirement_type", None),
                )
            )

        def add_missing(
            item: _JobSkillMatchSnapshot,
            *,
            reason: str | None = None,
        ) -> None:
            missing.append(
                MissingSkillDetail(
                    skill_id=item.skill_id,
                    skill_name=item.skill_name,
                    importance=float(item.weight),
                    reason=(
                        reason
                        or (
                            f"目标岗位要求 {item.skill_name}，当前材料缺少可核验的"
                            "项目、实习或工作经历证据"
                        )
                    ),
                    requirement_type=getattr(item, "requirement_type", None),
                )
            )

        for item in job_skills:
            if item.skill_id in grouped_skill_ids:
                continue
            assessment = assessments_by_skill.get(item.skill_id)
            weight = float(item.weight)
            total_weight += weight
            if assessment is not None and assessment.verdict in supported_verdicts:
                supported_weight += weight * evidence_strengths[assessment.verdict]
                add_matched(item, assessment)
            else:
                add_missing(item)

        for group in relevant_groups:
            members = [skills_by_id[skill_id] for skill_id in group.member_skill_ids]
            group_weight = max(float(item.weight) for item in members)
            total_weight += group_weight
            supported_members = [
                (
                    item,
                    assessment,
                    evidence_strengths[assessment.verdict],
                )
                for item in members
                if (assessment := assessments_by_skill.get(item.skill_id)) is not None
                and assessment.verdict in supported_verdicts
            ]
            top_strengths = sorted(
                (strength for _, _, strength in supported_members),
                reverse=True,
            )[: group.minimum_required]
            supported_weight += group_weight * (
                sum(top_strengths) / group.minimum_required
            )
            for item, assessment, _ in supported_members:
                add_matched(item, assessment)
            if len(supported_members) >= group.minimum_required:
                continue
            shortage = group.minimum_required - len(supported_members)
            group_reason = (
                f"岗位原文要求在{'、'.join(group.member_skill_names)}中至少满足 "
                f"{group.minimum_required} 项；当前有可核验证据 "
                f"{len(supported_members)} 项，仍需补足 {shortage} 项"
            )
            supported_ids = {item.skill_id for item, _, _ in supported_members}
            for item in members:
                if item.skill_id not in supported_ids:
                    add_missing(item, reason=group_reason)
        coverage = supported_weight / total_weight if total_weight else 0.0
        missing.sort(key=lambda item: (-item.importance, item.skill_name))
        return coverage, matched, missing


__all__ = [
    "AdvantageSkillDetail",
    "BoundMatchConflictError",
    "BoundMatchPreparation",
    "CandidateSkillInput",
    "CreateMatchCommand",
    "DuplicateCandidateSkillError",
    "GetMatchDetailQuery",
    "JobNotFoundError",
    "LatestMatchesByResumeQuery",
    "ListMatchesQuery",
    "MatchedSkillDetail",
    "MatchAnalysisUnavailableError",
    "MatchArchiveConflictError",
    "MatchDetailResult",
    "MatchInputChangedError",
    "MatchingService",
    "MatchListItemResult",
    "MatchNotFoundError",
    "MATCHING_ALGORITHM_VERSION",
    "MissingSkillDetail",
]


def _format_match_failure(error: Exception) -> str:
    """Keep durable failures actionable without leaking provider response bodies."""

    message = str(error).strip()
    error_type = type(error).__name__
    lowered = message.casefold()
    status_code = getattr(error, "status_code", None)

    if isinstance(error, TimeoutError) or "timeout" in error_type.casefold():
        return "模型分析超时，尚未完成岗位证据评审；请稍后重新发起匹配"
    if status_code == 429 or "rate limit" in lowered or "rate-limited" in lowered:
        return "模型服务暂时限流（HTTP 429），请稍后重新发起匹配"
    if isinstance(error, json.JSONDecodeError) or "expecting value" in lowered:
        return "模型返回的结构化结果不是有效 JSON，请重新发起匹配"
    if message:
        return message[:1000]
    return f"匹配分析失败：{error_type}"


def _match_failure_code(error: Exception) -> str | None:
    message = str(error).strip().casefold()
    if isinstance(error, TimeoutError) or "timeout" in type(error).__name__.casefold():
        return "MATCH_MODEL_TIMEOUT"
    if (
        getattr(error, "status_code", None) == 429
        or "rate limit" in message
        or "rate-limited" in message
    ):
        return "MATCH_MODEL_RATE_LIMITED"
    if isinstance(error, json.JSONDecodeError) or "expecting value" in message:
        return "MATCH_MODEL_INVALID_RESPONSE"
    return None


def _agent_match_id(agent_action_id: str) -> str:
    digest = sha256(agent_action_id.encode("utf-8")).hexdigest()[:40]
    return f"match_agent_{digest}"


def _mapping_list(value: object) -> list[dict[str, Any]]:
    if not isinstance(value, list):
        return []
    return [item for item in value if isinstance(item, dict)]


_PROFILE_OVERRIDE_EVIDENCE_SECTIONS = ("experiences", "projects")
_REVIEW_MUTATING_ACTIONS = frozenset({"update", "remove", "add"})


def _review_mutated_candidate_profile(overrides: dict[str, Any]) -> bool:
    """Whether the review actually edited work or project experiences.

    一次纯确认也会在 profile_overrides 里留下 ``confirm`` 补丁，但它没有
    改动任何内容；字段和教育经历编辑同样不参与证据档案，二者都应继续
    复用解析阶段已成功构建的证据档案与 evidence run。
    """

    for section_name in _PROFILE_OVERRIDE_EVIDENCE_SECTIONS:
        section = overrides.get(section_name)
        if not isinstance(section, dict):
            continue
        if any(
            isinstance(patch, dict) and patch.get("action") in _REVIEW_MUTATING_ACTIONS
            for patch in section.values()
        ):
            return True
    return False


def _validated_previous_profile(
    raw_profile: object,
    source_segments: Mapping[str, str],
) -> CandidateEvidenceProfile | None:
    if not isinstance(raw_profile, dict):
        return None
    try:
        return CandidateEvidenceProfile.model_validate(
            raw_profile,
            context={"evidence_segment_ids": set(source_segments)},
        )
    except ValidationError:
        return None


def _reviewed_profile_collection(
    raw_items: object,
    raw_overrides: object,
    *,
    item_prefix: str,
    value_key: str,
) -> list[dict[str, Any]]:
    items = [dict(item) for item in _mapping_list(raw_items)]
    overrides = dict(raw_overrides) if isinstance(raw_overrides, dict) else {}
    effective: list[dict[str, Any]] = []
    for index, item in enumerate(items):
        override = overrides.get(f"{item_prefix}{index}")
        if isinstance(override, dict) and override.get("action") == "remove":
            continue
        if isinstance(override, dict) and override.get("action") == "update":
            item[value_key] = str(override.get("value") or "").strip()
        effective.append(item)
    for override in overrides.values():
        if (
            not isinstance(override, dict)
            or override.get("origin") != "manual"
            or override.get("action") == "remove"
        ):
            continue
        value = str(override.get("value") or "").strip()
        if value:
            effective.append({value_key: value, "source": "manual_review"})
    return effective
