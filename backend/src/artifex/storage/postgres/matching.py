from __future__ import annotations

from dataclasses import dataclass
from uuid import uuid4

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from artifex.models.enums import ReviewStatus
from artifex.models.job import Job, JobVersion, JobVersionSkill
from artifex.models.matching import (
    AdvantageSkill,
    LearningPath,
    LearningPathStep,
    Match,
    MatchedSkill,
    MissingSkill,
    Recommendation,
    RecommendationItem,
)
from artifex.models.skill import Skill


class MatchNotFoundError(LookupError):
    pass


class JobNotFoundError(LookupError):
    pass


class MatchAlreadyCompletedError(ValueError):
    pass


@dataclass(frozen=True, slots=True)
class JobSkillRequirement:
    skill_id: str
    skill_name: str
    requirement_type: str
    weight: float
    confidence: float
    evidence_ids: tuple[str, ...]


@dataclass(frozen=True, slots=True)
class JobRequirements:
    job_id: str
    job_name: str
    definition: str
    required_skills: tuple[JobSkillRequirement, ...]
    preferred_skills: tuple[JobSkillRequirement, ...]


class MatchingRepository:
    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def get_published_job_requirements(self, job_id: str) -> JobRequirements:
        job = await self._session.scalar(
            select(Job)
            .where(Job.job_id == job_id)
            .options(
                selectinload(Job.versions).selectinload(JobVersion.skills).selectinload(JobVersionSkill.skill)
            )
        )
        if job is None or job.status != ReviewStatus.PUBLISHED.value:
            raise JobNotFoundError(f"岗位不存在或未发布: {job_id}")

        published_version = next(
            (v for v in job.versions if v.review_status == ReviewStatus.PUBLISHED.value),
            None,
        )
        if published_version is None:
            raise JobNotFoundError(f"岗位没有已发布版本: {job_id}")

        required_skills: list[JobSkillRequirement] = []
        preferred_skills: list[JobSkillRequirement] = []

        for jvs in published_version.skills:
            if jvs.skill is None or jvs.skill.status in (ReviewStatus.ARCHIVED.value, ReviewStatus.REJECTED.value):
                continue
            evidence_ids = tuple()
            req = JobSkillRequirement(
                skill_id=jvs.skill_id,
                skill_name=jvs.skill.name,
                requirement_type=jvs.requirement_type,
                weight=float(jvs.weight),
                confidence=float(jvs.confidence),
                evidence_ids=evidence_ids,
            )
            if jvs.requirement_type == "required":
                required_skills.append(req)
            else:
                preferred_skills.append(req)

        return JobRequirements(
            job_id=job.job_id,
            job_name=published_version.job_name,
            definition=published_version.definition,
            required_skills=tuple(required_skills),
            preferred_skills=tuple(preferred_skills),
        )

    async def create_match(self, match: Match) -> Match:
        self._session.add(match)
        await self._session.flush()
        return match

    async def get_match(self, match_id: str) -> Match:
        result = await self._session.scalar(
            select(Match)
            .where(Match.match_id == match_id)
            .options(
                selectinload(Match.matched_skills),
                selectinload(Match.missing_skills),
                selectinload(Match.advantage_skills),
            )
        )
        if result is None:
            raise MatchNotFoundError(f"匹配记录不存在: {match_id}")
        return result

    async def get_skill_by_name(self, skill_name: str) -> Skill | None:
        from artifex.ontology.skill import normalize_ontology_name
        normalized = normalize_ontology_name(skill_name)
        return await self._session.scalar(
            select(Skill).where(Skill.normalized_name == normalized)
        )

    async def get_skill_by_id(self, skill_id: str) -> Skill | None:
        return await self._session.get(Skill, skill_id)

    def generate_match_id(self) -> str:
        return f"match_{uuid4().hex}"

    def generate_skill_match_id(self) -> str:
        return f"mskill_{uuid4().hex}"

    def generate_missing_skill_id(self) -> str:
        return f"misskill_{uuid4().hex}"

    def generate_advantage_skill_id(self) -> str:
        return f"advskill_{uuid4().hex}"


class RecommendationNotFoundError(LookupError):
    pass


class RecommendationRepository:
    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def create_recommendation(self, recommendation: Recommendation) -> Recommendation:
        self._session.add(recommendation)
        await self._session.flush()
        return recommendation

    async def get_recommendation(self, recommendation_id: str) -> Recommendation:
        result = await self._session.scalar(
            select(Recommendation)
            .where(Recommendation.recommendation_id == recommendation_id)
            .options(
                selectinload(Recommendation.items),
            )
        )
        if result is None:
            raise RecommendationNotFoundError(f"推荐记录不存在: {recommendation_id}")
        return result

    async def get_latest_recommendation_by_match(self, match_id: str) -> Recommendation | None:
        return await self._session.scalar(
            select(Recommendation)
            .where(Recommendation.match_id == match_id)
            .options(selectinload(Recommendation.items))
            .order_by(Recommendation.created_at.desc())
            .limit(1)
        )

    def generate_recommendation_id(self) -> str:
        return f"rec_{uuid4().hex}"

    def generate_recommendation_item_id(self) -> str:
        return f"recitem_{uuid4().hex}"


class LearningPathNotFoundError(LookupError):
    pass


class LearningPathRepository:
    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def create_learning_path(self, learning_path: LearningPath) -> LearningPath:
        self._session.add(learning_path)
        await self._session.flush()
        return learning_path

    async def get_learning_path(self, learning_path_id: str) -> LearningPath:
        result = await self._session.scalar(
            select(LearningPath)
            .where(LearningPath.learning_path_id == learning_path_id)
            .options(
                selectinload(LearningPath.steps),
            )
        )
        if result is None:
            raise LearningPathNotFoundError(f"学习路径不存在: {learning_path_id}")
        return result

    async def get_latest_learning_path_by_match(self, match_id: str) -> LearningPath | None:
        return await self._session.scalar(
            select(LearningPath)
            .where(LearningPath.match_id == match_id)
            .options(selectinload(LearningPath.steps))
            .order_by(LearningPath.created_at.desc())
            .limit(1)
        )

    def generate_learning_path_id(self) -> str:
        return f"path_{uuid4().hex}"

    def generate_step_id(self) -> str:
        return f"step_{uuid4().hex}"


__all__ = [
    "AdvantageSkill",
    "JobNotFoundError",
    "JobRequirements",
    "JobSkillRequirement",
    "LearningPath",
    "LearningPathNotFoundError",
    "LearningPathRepository",
    "LearningPathStep",
    "Match",
    "MatchAlreadyCompletedError",
    "MatchedSkill",
    "MatchNotFoundError",
    "MatchingRepository",
    "MissingSkill",
    "Recommendation",
    "RecommendationItem",
    "RecommendationNotFoundError",
    "RecommendationRepository",
]
