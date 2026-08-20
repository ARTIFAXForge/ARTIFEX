from __future__ import annotations

from dataclasses import dataclass, field, replace
from datetime import datetime, timezone
from decimal import Decimal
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
            match_record.status = MatchStatus.SUCCEEDED.value
            match_record.overall_score = Decimal(str(result.overall_score))
            match_record.dimension_scores = result.dimension_scores
            match_record.matched_skills = [
                {
                    "skill_id": s.skill_id,
                    "skill_name": s.skill_name,
                    "candidate_evidence": s.candidate_evidence,
                    "job_evidence_ids": s.job_evidence_ids,
                    "score": s.score,
                    "match_type": s.match_type,
                }
                for s in result.matched_skills
            ]
            match_record.missing_skills = [
                {
                    "skill_id": s.skill_id,
                    "skill_name": s.skill_name,
                    "importance": s.importance,
                    "reason": s.reason,
                }
                for s in result.missing_skills
            ]
            match_record.advantage_skills = [
                {
                    "skill_id": s.skill_id,
                    "skill_name": s.skill_name,
                    "reason": s.reason,
                }
                for s in result.advantage_skills
            ]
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

        if resume_id is not None:
            if latest_run is None:
                raise InvalidCandidateSourceError("简历解析结果不存在")
            run_skills = await self._resume_repository.list_run_skills(latest_run.parse_run_id)
            resolved_skill_ids = [
                rs.resume_skill_id for rs in run_skills if rs.resume_skill_id is not None
            ]

            if resolved_skill_ids:
                mappings = await self._resume_repository.list_mappings(resolved_skill_ids)
                mapping_by_resume_skill: dict[str, list[ResumeJobSkillMapping]] = {}
                for m in mappings:
                    mapping_by_resume_skill.setdefault(m.resume_skill_id, []).append(m)

                for rs in run_skills:
                    if rs.resume_skill_id is None:
                        continue
                    rs_mappings = mapping_by_resume_skill.get(rs.resume_skill_id, [])
                    for m in rs_mappings:
                        resume_skill_map[m.job_skill_id] = {
                            "resume_skill_id": m.resume_skill_id,
                            "mapping_type": m.mapping_type,
                            "confidence": float(m.confidence),
                            "evidence": rs.extracted_name,
                        }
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

        all_job_skill_ids = set(jvs.skill_id for jvs in required_job_skills + preferred_job_skills)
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
    "MissingSkillDetail",
]
