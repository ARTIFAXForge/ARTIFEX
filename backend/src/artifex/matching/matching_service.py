from __future__ import annotations

from dataclasses import dataclass, field
from decimal import Decimal
from difflib import SequenceMatcher
from typing import Any

from artifex.models.import_task import TaskStatus
from artifex.models.matching import (
    AdvantageSkill,
    Match,
    MatchedSkill,
    MissingSkill,
)
from artifex.storage.postgres.matching import (
    JobNotFoundError,
    JobRequirements,
    JobSkillRequirement,
    MatchNotFoundError,
    MatchingRepository,
)


class MatchValidationError(ValueError):
    pass


@dataclass(frozen=True, slots=True)
class CandidateSkill:
    skill_name: str
    skill_id: str | None = None
    level: str | None = None
    evidence_text: str | None = None


@dataclass(frozen=True, slots=True)
class CreateMatchCommand:
    target_job_id: str
    resume_id: str | None = None
    candidate_skills: list[CandidateSkill] = field(default_factory=list)
    include_recommendations: bool = True
    include_learning_path: bool = True


@dataclass(frozen=True, slots=True)
class SkillMatchDetail:
    skill_id: str
    skill_name: str
    score: float
    candidate_evidence: str | None
    job_evidence_ids: list[str]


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
class MatchResult:
    match_id: str
    target_job_id: str
    resume_id: str | None
    overall_score: float
    dimension_scores: dict[str, float]
    matched_skills: tuple[SkillMatchDetail, ...]
    missing_skills: tuple[MissingSkillDetail, ...]
    advantage_skills: tuple[AdvantageSkillDetail, ...]
    status: str


def _string_similarity(a: str, b: str) -> float:
    return SequenceMatcher(None, a.lower(), b.lower()).ratio()


class MatchService:
    def __init__(self, repository: MatchingRepository) -> None:
        self._repository = repository

    async def create_match(self, command: CreateMatchCommand) -> MatchResult:
        if not command.candidate_skills and command.resume_id is None:
            raise MatchValidationError("必须提供简历ID或候选技能列表")

        try:
            job_requirements = await self._repository.get_published_job_requirements(
                command.target_job_id
            )
        except JobNotFoundError as error:
            raise MatchValidationError(str(error)) from error

        match = Match(
            match_id=self._repository.generate_match_id(),
            target_job_id=command.target_job_id,
            resume_id=command.resume_id,
            overall_score=Decimal("0"),
            dimension_scores={},
            status=TaskStatus.RUNNING.value,
        )
        await self._repository.create_match(match)

        try:
            result = await self._compute_match(
                match=match,
                job_requirements=job_requirements,
                candidate_skills=command.candidate_skills,
            )
            match.overall_score = Decimal(str(round(result.overall_score, 4)))
            match.dimension_scores = {k: round(v, 4) for k, v in result.dimension_scores.items()}
            match.status = TaskStatus.SUCCEEDED.value
            return result
        except Exception as error:
            match.status = TaskStatus.FAILED.value
            match.error_message = str(error)
            raise

    async def _compute_match(
        self,
        *,
        match: Match,
        job_requirements: JobRequirements,
        candidate_skills: list[CandidateSkill],
    ) -> MatchResult:
        candidate_skill_map: dict[str, CandidateSkill] = {}
        for cs in candidate_skills:
            if cs.skill_id:
                candidate_skill_map[cs.skill_id] = cs
            else:
                skill = await self._repository.get_skill_by_name(cs.skill_name)
                if skill is not None:
                    candidate_skill_map[skill.skill_id] = cs
                    cs = CandidateSkill(
                        skill_id=skill.skill_id,
                        skill_name=skill.name,
                        level=cs.level,
                        evidence_text=cs.evidence_text,
                    )
                else:
                    best_match_id = await self._find_best_skill_match(cs.skill_name, job_requirements)
                    if best_match_id:
                        candidate_skill_map[best_match_id] = cs

        matched_required: list[tuple[JobSkillRequirement, CandidateSkill, float]] = []
        missing_required: list[JobSkillRequirement] = []
        matched_preferred: list[tuple[JobSkillRequirement, CandidateSkill, float]] = []
        missing_preferred: list[JobSkillRequirement] = []
        candidate_advantage: list[tuple[CandidateSkill, str]] = []

        used_candidate_ids: set[str] = set()

        for req in job_requirements.required_skills:
            if req.skill_id in candidate_skill_map:
                cs = candidate_skill_map[req.skill_id]
                score = self._calculate_skill_match_score(req, cs)
                matched_required.append((req, cs, score))
                used_candidate_ids.add(req.skill_id)
            else:
                fuzzy_match = await self._fuzzy_match_skill(
                    req.skill_name, req.skill_id, candidate_skill_map, used_candidate_ids
                )
                if fuzzy_match:
                    cs, score = fuzzy_match
                    matched_required.append((req, cs, score))
                    used_candidate_ids.add(cs.skill_id or cs.skill_name)
                else:
                    missing_required.append(req)

        for req in job_requirements.preferred_skills:
            if req.skill_id in candidate_skill_map and req.skill_id not in used_candidate_ids:
                cs = candidate_skill_map[req.skill_id]
                score = self._calculate_skill_match_score(req, cs)
                matched_preferred.append((req, cs, score))
                used_candidate_ids.add(req.skill_id)
            else:
                fuzzy_match = await self._fuzzy_match_skill(
                    req.skill_name, req.skill_id, candidate_skill_map, used_candidate_ids
                )
                if fuzzy_match:
                    cs, score = fuzzy_match
                    matched_preferred.append((req, cs, score))
                    used_candidate_ids.add(cs.skill_id or cs.skill_name)
                else:
                    missing_preferred.append(req)

        for cs in candidate_skills:
            cs_id = cs.skill_id or cs.skill_name
            if cs_id not in used_candidate_ids:
                candidate_advantage.append((cs, "候选技能中包含岗位要求之外的相关能力"))

        matched_skills_entities: list[MatchedSkill] = []
        matched_details: list[SkillMatchDetail] = []
        for req, cs, score in matched_required + matched_preferred:
            entity = MatchedSkill(
                id=self._repository.generate_skill_match_id(),
                match_id=match.match_id,
                skill_id=req.skill_id,
                skill_name=req.skill_name,
                candidate_evidence=cs.evidence_text,
                score=Decimal(str(round(score, 4))),
                job_evidence_ids=list(req.evidence_ids),
            )
            self._repository._session.add(entity)
            matched_skills_entities.append(entity)
            matched_details.append(
                SkillMatchDetail(
                    skill_id=req.skill_id,
                    skill_name=req.skill_name,
                    candidate_evidence=cs.evidence_text,
                    score=score,
                    job_evidence_ids=list(req.evidence_ids),
                )
            )

        missing_skills_entities: list[MissingSkill] = []
        missing_details: list[MissingSkillDetail] = []
        for req in missing_required:
            importance = req.weight * req.confidence
            reason = f"目标岗位必需技能 {req.skill_name}，候选简历未体现相关经验"
            entity = MissingSkill(
                id=self._repository.generate_missing_skill_id(),
                match_id=match.match_id,
                skill_id=req.skill_id,
                skill_name=req.skill_name,
                importance=Decimal(str(round(importance, 4))),
                reason=reason,
            )
            self._repository._session.add(entity)
            missing_skills_entities.append(entity)
            missing_details.append(
                MissingSkillDetail(
                    skill_id=req.skill_id,
                    skill_name=req.skill_name,
                    importance=importance,
                    reason=reason,
                )
            )
        for req in missing_preferred:
            importance = req.weight * req.confidence * 0.6
            reason = f"目标岗位优先技能 {req.skill_name}，可提升竞争力"
            entity = MissingSkill(
                id=self._repository.generate_missing_skill_id(),
                match_id=match.match_id,
                skill_id=req.skill_id,
                skill_name=req.skill_name,
                importance=Decimal(str(round(importance, 4))),
                reason=reason,
            )
            self._repository._session.add(entity)
            missing_skills_entities.append(entity)
            missing_details.append(
                MissingSkillDetail(
                    skill_id=req.skill_id,
                    skill_name=req.skill_name,
                    importance=importance,
                    reason=reason,
                )
            )

        advantage_skills_entities: list[AdvantageSkill] = []
        advantage_details: list[AdvantageSkillDetail] = []
        for cs, reason in candidate_advantage:
            skill_id = cs.skill_id or ""
            skill_name = cs.skill_name
            if not skill_id:
                skill = await self._repository.get_skill_by_name(cs.skill_name)
                if skill:
                    skill_id = skill.skill_id
                    skill_name = skill.name
            if skill_id:
                entity = AdvantageSkill(
                    id=self._repository.generate_advantage_skill_id(),
                    match_id=match.match_id,
                    skill_id=skill_id,
                    skill_name=skill_name,
                    reason=reason,
                )
                self._repository._session.add(entity)
                advantage_skills_entities.append(entity)
                advantage_details.append(
                    AdvantageSkillDetail(
                        skill_id=skill_id,
                        skill_name=skill_name,
                        reason=reason,
                    )
                )

        required_score = self._calculate_dimension_score(matched_required, job_requirements.required_skills)
        preferred_score = self._calculate_dimension_score(matched_preferred, job_requirements.preferred_skills)
        project_experience_score = self._estimate_project_experience(candidate_skills, matched_required + matched_preferred)
        domain_experience_score = self._estimate_domain_experience(candidate_skills, job_requirements)

        dimension_scores = {
            "required_skills": required_score,
            "preferred_skills": preferred_score,
            "project_experience": project_experience_score,
            "domain_experience": domain_experience_score,
        }

        overall_score = (
            required_score * 0.45
            + preferred_score * 0.25
            + project_experience_score * 0.15
            + domain_experience_score * 0.15
        )

        await self._repository._session.flush()

        return MatchResult(
            match_id=match.match_id,
            target_job_id=match.target_job_id,
            resume_id=match.resume_id,
            overall_score=overall_score,
            dimension_scores=dimension_scores,
            matched_skills=tuple(matched_details),
            missing_skills=tuple(missing_details),
            advantage_skills=tuple(advantage_details),
            status=TaskStatus.SUCCEEDED.value,
        )

    def _calculate_skill_match_score(
        self,
        requirement: JobSkillRequirement,
        candidate: CandidateSkill,
    ) -> float:
        base_score = requirement.confidence
        if candidate.level:
            level_bonus = {
                "了解": 0.1,
                "熟悉": 0.2,
                "掌握": 0.3,
                "精通": 0.4,
            }.get(candidate.level, 0.0)
            base_score = min(1.0, base_score + level_bonus)
        if candidate.evidence_text:
            base_score = min(1.0, base_score + 0.1)
        return max(0.0, min(1.0, base_score * requirement.weight))

    async def _find_best_skill_match(
        self,
        skill_name: str,
        requirements: JobRequirements,
    ) -> str | None:
        best_score = 0.0
        best_id = None
        all_req_skills = list(requirements.required_skills) + list(requirements.preferred_skills)
        for req in all_req_skills:
            similarity = _string_similarity(skill_name, req.skill_name)
            if similarity > best_score and similarity >= 0.75:
                best_score = similarity
                best_id = req.skill_id
        return best_id

    async def _fuzzy_match_skill(
        self,
        skill_name: str,
        skill_id: str,
        candidate_map: dict[str, CandidateSkill],
        used_ids: set[str],
    ) -> tuple[CandidateSkill, float] | None:
        best_score = 0.0
        best_match: CandidateSkill | None = None
        for cid, cs in candidate_map.items():
            if cid in used_ids:
                continue
            name_similarity = _string_similarity(skill_name, cs.skill_name)
            if name_similarity > best_score and name_similarity >= 0.8:
                best_score = name_similarity
                best_match = cs
        if best_match:
            return best_match, best_score
        return None

    def _calculate_dimension_score(
        self,
        matched: list[tuple[JobSkillRequirement, CandidateSkill, float]],
        all_requirements: tuple[JobSkillRequirement, ...],
    ) -> float:
        if not all_requirements:
            return 1.0
        total_weight = sum(req.weight * req.confidence for req in all_requirements)
        if total_weight == 0:
            return 0.0
        matched_weight = sum(score for _, _, score in matched)
        return min(1.0, matched_weight / total_weight) if total_weight > 0 else 0.0

    def _estimate_project_experience(
        self,
        candidate_skills: list[CandidateSkill],
        matched: list[tuple[JobSkillRequirement, CandidateSkill, float]],
    ) -> float:
        if not candidate_skills:
            return 0.3
        evidence_count = sum(1 for _, cs, _ in matched if cs.evidence_text)
        total_matched = len(matched)
        if total_matched == 0:
            return 0.3
        evidence_ratio = evidence_count / total_matched
        return 0.4 + evidence_ratio * 0.4 + min(0.2, len(candidate_skills) * 0.02)

    def _estimate_domain_experience(
        self,
        candidate_skills: list[CandidateSkill],
        requirements: JobRequirements,
    ) -> float:
        all_req_names = {req.skill_name.lower() for req in requirements.required_skills + requirements.preferred_skills}
        related_count = 0
        for cs in candidate_skills:
            for req_name in all_req_names:
                if _string_similarity(cs.skill_name.lower(), req_name) >= 0.6:
                    related_count += 1
                    break
        if not all_req_names:
            return 0.5
        coverage = related_count / max(1, len(all_req_names))
        return 0.3 + coverage * 0.5 + min(0.2, related_count * 0.05)

    async def get_match(self, match_id: str) -> MatchResult:
        try:
            match = await self._repository.get_match(match_id)
        except MatchNotFoundError as error:
            raise MatchValidationError(str(error)) from error

        matched_details = tuple(
            SkillMatchDetail(
                skill_id=ms.skill_id,
                skill_name=ms.skill_name,
                candidate_evidence=ms.candidate_evidence,
                score=float(ms.score),
                job_evidence_ids=list(ms.job_evidence_ids),
            )
            for ms in match.matched_skills
        )
        missing_details = tuple(
            MissingSkillDetail(
                skill_id=ms.skill_id,
                skill_name=ms.skill_name,
                importance=float(ms.importance),
                reason=ms.reason,
            )
            for ms in match.missing_skills
        )
        advantage_details = tuple(
            AdvantageSkillDetail(
                skill_id=as_.skill_id,
                skill_name=as_.skill_name,
                reason=as_.reason,
            )
            for as_ in match.advantage_skills
        )

        return MatchResult(
            match_id=match.match_id,
            target_job_id=match.target_job_id,
            resume_id=match.resume_id,
            overall_score=float(match.overall_score),
            dimension_scores=dict(match.dimension_scores),
            matched_skills=matched_details,
            missing_skills=missing_details,
            advantage_skills=advantage_details,
            status=match.status,
        )


__all__ = [
    "CandidateSkill",
    "CreateMatchCommand",
    "MatchResult",
    "MatchService",
    "MatchValidationError",
]
