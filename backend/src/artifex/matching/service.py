from __future__ import annotations

from dataclasses import dataclass, field, replace
from datetime import datetime, timezone
from decimal import Decimal
from hashlib import sha256
from typing import Any
from uuid import uuid4

from sqlalchemy.ext.asyncio import AsyncSession

from artifex.identity.types import WorkspaceContext
from artifex.models.enums import RequirementType, ReviewStatus
from artifex.models.job import JobVersionSkill
from artifex.models.matching import (
    CandidateSkillEvidenceSource,
    MatchLevel,
    MatchResult,
    MatchStatus,
    SkillMatchType,
)
from artifex.ontology.skill import normalize_ontology_name
from artifex.models.resume import (
    ResumeJobSkillMapping,
    ResumeJobSkillMappingType,
    ResumeParseRun,
    ResumeParseStatus,
)
from artifex.storage.postgres.jobs import JobDetailRow, JobRepository
from artifex.storage.postgres.matching import (
    MatchListItemRow,
    MatchListResult,
    MatchingRepository,
)
from artifex.storage.postgres.resumes import ResumeRepository


MAPPING_TYPE_SCORES = {
    ResumeJobSkillMappingType.EXACT.value: 1.0,
    ResumeJobSkillMappingType.EQUIVALENT.value: 0.9,
    ResumeJobSkillMappingType.NARROWER.value: 0.8,
    ResumeJobSkillMappingType.BROADER.value: 0.6,
    ResumeJobSkillMappingType.RELATED.value: 0.4,
}

DIMENSION_WEIGHTS = {
    "required_skills": 0.45,
    "preferred_skills": 0.25,
    "project_experience": 0.15,
    "domain_experience": 0.15,
}

MATCHING_ALGORITHM_VERSION = "e0.1"


@dataclass(frozen=True, slots=True)
class MatchedSkillDetail:
    skill_id: str
    skill_name: str
    candidate_evidence: str
    job_evidence_ids: list[str]
    score: float
    match_type: str


@dataclass(frozen=True, slots=True)
class MissingSkillDetail:
    skill_id: str
    skill_name: str
    importance: float
    reason: str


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
class _CandidateMatchSnapshot:
    skill_map: dict[str, dict[str, Any]]
    skill_names: dict[str, str]
    content: dict[str, Any]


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


class JobNotFoundError(LookupError):
    pass


class ResumeNotFoundError(LookupError):
    pass


class MatchNotFoundError(LookupError):
    pass


class InvalidCandidateSourceError(ValueError):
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


class MatchingService:
    def __init__(
        self,
        matching_repository: MatchingRepository,
        job_repository: JobRepository,
        resume_repository: ResumeRepository,
        session: AsyncSession,
    ) -> None:
        self._matching_repository = matching_repository
        self._job_repository = job_repository
        self._resume_repository = resume_repository
        self._session = session

    async def create_match(self, command: CreateMatchCommand) -> MatchDetailResult:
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
        if command.resume_id is not None:
            resume = await self._resume_repository.get_active(command.resume_id)
            if resume is None:
                raise ResumeNotFoundError(command.resume_id)
            latest_run = await self._resume_repository.get_latest_run(command.resume_id)
            if (
                latest_run is None
                or latest_run.status != ResumeParseStatus.SUCCEEDED.value
            ):
                raise ResumeNotFoundError(command.resume_id)

        candidate_skills = await self._resolve_candidate_skills(
            command.candidate_skills
        )

        match_id = f"match_{uuid4().hex[:12]}"

        match_record = MatchResult(
            workspace_id=command.workspace.workspace_id,
            match_id=match_id,
            target_job_id=command.target_job_id,
            resume_id=command.resume_id,
            job_version_id=job_detail.version.job_version_id,
            resume_parse_run_id=(
                latest_run.parse_run_id if latest_run is not None else None
            ),
            algorithm_version=MATCHING_ALGORITHM_VERSION,
            candidate_name=command.candidate_name,
            status=MatchStatus.RUNNING.value,
        )
        self._matching_repository.add_match_result(match_record)
        await self._matching_repository.flush()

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
            )
            self._apply_succeeded_result(match_record, result)
            await self._matching_repository.flush()
            await self._session.refresh(match_record)
            return self._build_detail_result(match_record)
        except Exception as error:
            match_record.status = MatchStatus.FAILED.value
            match_record.error_message = str(error)
            await self._matching_repository.flush()
            # The request-scoped provider rolls back whenever the exception
            # escapes. Commit the diagnostic row before re-raising so the
            # advertised failed status can actually be queried afterwards.
            await self._session.commit()
            raise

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
        if exact_requested and (
            job_version_id is None or resume_parse_run_id is None
        ):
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
            parse_run = await self._resume_repository.get_latest_succeeded_run(
                resume_id,
                for_update=for_update,
            )
        else:
            parse_run = await self._resume_repository.get_succeeded_run(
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
            job_version_id=version.job_version_id,
            job_version_number=version.version,
            job_title=version.job_name,
            resume_id=resume_id,
            resume_parse_run_id=parse_run.parse_run_id,
            resume_run_no=parse_run.run_no,
            algorithm_version=MATCHING_ALGORITHM_VERSION,
            job_snapshot=self._job_match_snapshot(job_detail),
            resume_snapshot={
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
            },
            detail=detail,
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
                or existing.resume_parse_run_id
                != preparation.resume_parse_run_id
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
        await self._session.refresh(record)
        return self._build_detail_result(record)

    async def get_match_detail(self, query: GetMatchDetailQuery) -> MatchDetailResult | None:
        record = await self._matching_repository.get_match_by_id(
            query.match_id, workspace_id=query.workspace.workspace_id
        )
        if record is None:
            return None
        return self._build_detail_result(record)

    async def list_matches(self, query: ListMatchesQuery) -> MatchListResult:
        result = await self._matching_repository.list_matches(
            workspace_id=query.workspace.workspace_id,
            page=query.page,
            page_size=query.page_size,
            job_id=query.job_id,
            resume_id=query.resume_id,
            status_filter=(
                query.status_filter.value if query.status_filter is not None else None
            ),
        )
        items = [self._build_list_item(row) for row in result.items]
        return MatchListResult(
            items=items,
            total=result.total,
            page=result.page,
            page_size=result.page_size,
        )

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
            raise InvalidCandidateSourceError(
                "候选技能必须提供 skill_id 或 skill_name"
            )
        skill_ids = [
            item.skill_id
            for item in candidate_skills
            if item.skill_id is not None
        ]
        names = [
            normalize_ontology_name(item.skill_name)
            for item in candidate_skills
            if item.skill_id is None and item.skill_name is not None
        ]
        skills_by_id = (
            await self._job_repository.get_skills_by_ids(
                list(dict.fromkeys(skill_ids))
            )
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
            raise DuplicateCandidateSkillError(
                list(dict.fromkeys(duplicate_names))
            )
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
            jvs for jvs in version.skills if jvs.requirement_type == RequirementType.REQUIRED.value
        ]
        preferred_job_skills = [
            jvs for jvs in version.skills if jvs.requirement_type == RequirementType.PREFERRED.value
        ]

        resume_skill_map: dict[str, dict] = {}
        resume_skill_names: dict[str, str] = {}

        all_job_skill_ids = set(
            jvs.skill_id for jvs in required_job_skills + preferred_job_skills
        )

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
            for cs in candidate_skills:
                if cs.skill_id is not None:
                    resume_skill_map[cs.skill_id] = {
                        "resume_skill_id": cs.skill_id,
                        "mapping_type": SkillMatchType.EXACT.value,
                        "confidence": 1.0,
                        "evidence": cs.evidence or cs.skill_name or "",
                    }
                    resume_skill_names[cs.skill_id] = cs.skill_name or cs.skill_id

        extra_skill_ids = [
            skill_id
            for skill_id in resume_skill_map
            if skill_id not in all_job_skill_ids
            and skill_id not in resume_skill_names
        ]
        if extra_skill_ids:
            extra_skills = await self._job_repository.get_skills_by_ids(extra_skill_ids)
            for skill in extra_skills:
                resume_skill_names[skill.skill_id] = skill.name

        required_score, required_matched, required_missing = self._score_skill_group(
            required_job_skills, resume_skill_map
        )
        preferred_score, preferred_matched, preferred_missing = self._score_skill_group(
            preferred_job_skills, resume_skill_map
        )

        project_score = required_score * 0.8 + preferred_score * 0.2
        domain_score = required_score * 0.7 + preferred_score * 0.3

        dimension_scores = {
            "required_skills": required_score,
            "preferred_skills": preferred_score,
            "project_experience": project_score,
            "domain_experience": domain_score,
        }

        overall_score = sum(
            dimension_scores[dim] * DIMENSION_WEIGHTS[dim]
            for dim in DIMENSION_WEIGHTS
        )
        overall_score = max(0.0, min(1.0, overall_score))

        matched_skills = required_matched + preferred_matched

        missing_skills = required_missing + preferred_missing

        advantage_skills: list[AdvantageSkillDetail] = []
        for skill_id, skill_info in resume_skill_map.items():
            if skill_id not in all_job_skill_ids:
                skill_name = resume_skill_names.get(skill_id, skill_id)
                advantage_skills.append(
                    AdvantageSkillDetail(
                        skill_id=skill_id,
                        skill_name=skill_name,
                        reason="候选者具备岗位未明确要求的相关技能",
                    )
                )

        match_level = self._get_match_level(overall_score)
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
            match_level=match_level,
            created_at=now,
            updated_at=now,
        )

    async def _load_resume_candidate_snapshot(
        self,
        parse_run: ResumeParseRun,
        *,
        all_job_skill_ids: set[str],
    ) -> _CandidateMatchSnapshot:
        run_skills = await self._resume_repository.list_run_skills(
            parse_run.parse_run_id
        )
        resolved_skill_ids = [
            item.resume_skill_id
            for item in run_skills
            if item.resume_skill_id is not None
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
        for run_skill in run_skills:
            if run_skill.resume_skill_id is None:
                continue
            for mapping in mapping_by_resume_skill.get(
                run_skill.resume_skill_id,
                [],
            ):
                skill_map[mapping.job_skill_id] = {
                    "resume_skill_id": mapping.resume_skill_id,
                    "mapping_type": mapping.mapping_type,
                    "confidence": float(mapping.confidence),
                    "evidence": run_skill.extracted_name,
                }

        extra_skill_ids = sorted(set(skill_map).difference(all_job_skill_ids))
        extra_skills = (
            await self._job_repository.get_skills_by_ids(extra_skill_ids)
            if extra_skill_ids
            else []
        )
        skill_names = {
            item.skill_id: item.name
            for item in extra_skills
        }
        content = {
            "run_skills": [
                {
                    "resume_run_skill_id": item.resume_run_skill_id,
                    "source_skill_index": item.source_skill_index,
                    "resume_skill_id": item.resume_skill_id,
                    "extracted_name": item.extracted_name,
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
        }
        return _CandidateMatchSnapshot(
            skill_map=skill_map,
            skill_names=skill_names,
            content=content,
        )

    @staticmethod
    def _job_match_snapshot(job_detail: JobDetailRow) -> dict[str, Any]:
        version = job_detail.version
        return {
            "target_job_id": job_detail.job.job_id,
            "job_version_id": version.job_version_id,
            "version": version.version,
            "job_name": version.job_name,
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
            }
            for item in result.matched_skills
        ]
        record.missing_skills = [
            {
                "skill_id": item.skill_id,
                "skill_name": item.skill_name,
                "importance": item.importance,
                "reason": item.reason,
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

    def _score_skill_group(
        self,
        job_skills: list[JobVersionSkill],
        resume_skill_map: dict[str, dict],
    ) -> tuple[float, list[MatchedSkillDetail], list[MissingSkillDetail]]:
        if not job_skills:
            return 1.0, [], []

        total_weight = sum(float(jvs.weight) for jvs in job_skills)
        if total_weight == 0:
            total_weight = len(job_skills)

        weighted_score = 0.0
        matched: list[MatchedSkillDetail] = []
        missing: list[MissingSkillDetail] = []

        for jvs in job_skills:
            skill_name = jvs.skill.name if jvs.skill else jvs.skill_id
            skill_info = resume_skill_map.get(jvs.skill_id)
            evidence_ids = [e.evidence_id for e in jvs.evidences]

            if skill_info is not None:
                mapping_type = skill_info["mapping_type"]
                mapping_score = MAPPING_TYPE_SCORES.get(mapping_type, 0.5)
                skill_score = mapping_score * float(jvs.weight) * float(jvs.confidence)
                weighted_score += skill_score

                matched.append(
                    MatchedSkillDetail(
                        skill_id=jvs.skill_id,
                        skill_name=skill_name,
                        candidate_evidence=skill_info.get("evidence", ""),
                        job_evidence_ids=evidence_ids,
                        score=min(1.0, mapping_score * float(jvs.confidence)),
                        match_type=mapping_type,
                    )
                )
            else:
                missing.append(
                    MissingSkillDetail(
                        skill_id=jvs.skill_id,
                        skill_name=skill_name,
                        importance=float(jvs.weight),
                        reason=f"目标岗位要求 {skill_name}，候选简历未体现相关经验",
                    )
                )

        score = weighted_score / total_weight if total_weight > 0 else 0.0
        return min(1.0, max(0.0, score)), matched, missing


__all__ = [
    "AdvantageSkillDetail",
    "BoundMatchConflictError",
    "BoundMatchPreparation",
    "CandidateSkillInput",
    "CreateMatchCommand",
    "DuplicateCandidateSkillError",
    "GetMatchDetailQuery",
    "JobNotFoundError",
    "ListMatchesQuery",
    "MatchedSkillDetail",
    "MatchDetailResult",
    "MatchingService",
    "MatchListItemResult",
    "MatchNotFoundError",
    "MATCHING_ALGORITHM_VERSION",
    "MissingSkillDetail",
]


def _agent_match_id(agent_action_id: str) -> str:
    digest = sha256(agent_action_id.encode("utf-8")).hexdigest()[:40]
    return f"match_agent_{digest}"
