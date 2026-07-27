from __future__ import annotations

import asyncio
from decimal import Decimal
from typing import Any
from unittest.mock import AsyncMock, MagicMock

import pytest

from artifex.matching.matching_service import (
    CandidateSkill,
    CreateMatchCommand,
    MatchResult,
    MatchService,
    MatchValidationError,
)
from artifex.models.enums import ReviewStatus
from artifex.models.import_task import TaskStatus
from artifex.storage.postgres.matching import (
    JobNotFoundError,
    JobRequirements,
    JobSkillRequirement,
    MatchNotFoundError,
    MatchingRepository,
)


def _make_job_requirements() -> JobRequirements:
    return JobRequirements(
        job_id="job_python_dev",
        job_name="Python开发工程师",
        definition="负责后端开发",
        required_skills=(
            JobSkillRequirement(
                skill_id="skill_python",
                skill_name="Python",
                requirement_type="required",
                weight=1.0,
                confidence=0.95,
                evidence_ids=("ev1", "ev2"),
            ),
            JobSkillRequirement(
                skill_id="skill_fastapi",
                skill_name="FastAPI",
                requirement_type="required",
                weight=0.8,
                confidence=0.9,
                evidence_ids=("ev3",),
            ),
        ),
        preferred_skills=(
            JobSkillRequirement(
                skill_id="skill_postgresql",
                skill_name="PostgreSQL",
                requirement_type="preferred",
                weight=0.6,
                confidence=0.85,
                evidence_ids=("ev4",),
            ),
        ),
    )


class _FakeMatchingRepository:
    def __init__(self) -> None:
        self._match_id_counter = 0
        self._mskill_id_counter = 0
        self._miss_id_counter = 0
        self._adv_id_counter = 0
        self._session = AsyncMock()
        self._session.add = MagicMock()
        self._session.flush = AsyncMock()
        self.matches: dict[str, Any] = {}

    def generate_match_id(self) -> str:
        self._match_id_counter += 1
        return f"match_{self._match_id_counter:04d}"

    def generate_skill_match_id(self) -> str:
        self._mskill_id_counter += 1
        return f"mskill_{self._mskill_id_counter:04d}"

    def generate_missing_skill_id(self) -> str:
        self._miss_id_counter += 1
        return f"misskill_{self._miss_id_counter:04d}"

    def generate_advantage_skill_id(self) -> str:
        self._adv_id_counter += 1
        return f"advskill_{self._adv_id_counter:04d}"

    async def get_published_job_requirements(self, job_id: str) -> JobRequirements:
        if job_id == "job_not_found":
            raise JobNotFoundError(f"岗位不存在: {job_id}")
        return _make_job_requirements()

    async def create_match(self, match: Any) -> Any:
        self.matches[match.match_id] = match
        match.matched_skills = []
        match.missing_skills = []
        match.advantage_skills = []
        return match

    async def get_match(self, match_id: str) -> Any:
        if match_id not in self.matches:
            raise MatchNotFoundError(f"匹配记录不存在: {match_id}")

        match = self.matches[match_id]

        class _MatchedSkill:
            def __init__(self, skill_id: str, skill_name: str, evidence: str | None, score: float, evidence_ids: list[str]) -> None:
                self.skill_id = skill_id
                self.skill_name = skill_name
                self.candidate_evidence = evidence
                self.score = Decimal(str(score))
                self.job_evidence_ids = evidence_ids

        class _MissingSkill:
            def __init__(self, skill_id: str, skill_name: str, importance: float, reason: str) -> None:
                self.skill_id = skill_id
                self.skill_name = skill_name
                self.importance = Decimal(str(importance))
                self.reason = reason

        class _AdvantageSkill:
            def __init__(self, skill_id: str, skill_name: str, reason: str) -> None:
                self.skill_id = skill_id
                self.skill_name = skill_name
                self.reason = reason

        result = MagicMock()
        result.match_id = match.match_id
        result.target_job_id = match.target_job_id
        result.resume_id = match.resume_id
        result.overall_score = match.overall_score
        result.dimension_scores = dict(match.dimension_scores)
        result.status = match.status
        result.matched_skills = [
            _MatchedSkill("skill_python", "Python", "3年Python经验", 0.95, ["ev1", "ev2"]),
            _MatchedSkill("skill_fastapi", "FastAPI", "使用FastAPI开发项目", 0.9, ["ev3"]),
        ]
        result.missing_skills = [
            _MissingSkill("skill_postgresql", "PostgreSQL", 0.51, "优先技能，可提升竞争力"),
        ]
        result.advantage_skills = []
        return result

    async def get_skill_by_name(self, skill_name: str) -> Any:
        return None

    async def get_skill_by_id(self, skill_id: str) -> Any:
        return None


def test_create_match_requires_skills_or_resume() -> None:
    repo = _FakeMatchingRepository()
    service = MatchService(repo)  # type: ignore[arg-type]

    async def run() -> None:
        await service.create_match(
            CreateMatchCommand(
                target_job_id="job_python_dev",
                candidate_skills=[],
                resume_id=None,
            )
        )

    with pytest.raises(MatchValidationError, match="必须提供简历ID或候选技能列表"):
        asyncio.run(run())


def test_create_match_validates_job_exists() -> None:
    repo = _FakeMatchingRepository()
    service = MatchService(repo)  # type: ignore[arg-type]

    async def run() -> None:
        await service.create_match(
            CreateMatchCommand(
                target_job_id="job_not_found",
                candidate_skills=[CandidateSkill(skill_name="Python")],
            )
        )

    with pytest.raises(MatchValidationError, match="岗位不存在"):
        asyncio.run(run())


def test_create_match_with_perfect_skills() -> None:
    repo = _FakeMatchingRepository()
    service = MatchService(repo)  # type: ignore[arg-type]

    async def run() -> MatchResult:
        return await service.create_match(
            CreateMatchCommand(
                target_job_id="job_python_dev",
                candidate_skills=[
                    CandidateSkill(
                        skill_name="Python",
                        skill_id="skill_python",
                        level="精通",
                        evidence_text="5年Python开发经验",
                    ),
                    CandidateSkill(
                        skill_name="FastAPI",
                        skill_id="skill_fastapi",
                        level="掌握",
                        evidence_text="使用FastAPI开发多个后端项目",
                    ),
                    CandidateSkill(
                        skill_name="PostgreSQL",
                        skill_id="skill_postgresql",
                        level="熟悉",
                        evidence_text="熟悉PostgreSQL数据库设计",
                    ),
                ],
            )
        )

    result = asyncio.run(run())

    assert result.match_id.startswith("match_")
    assert result.target_job_id == "job_python_dev"
    assert result.status == TaskStatus.SUCCEEDED.value
    assert 0.0 <= result.overall_score <= 1.0
    assert "required_skills" in result.dimension_scores
    assert "preferred_skills" in result.dimension_scores
    assert "project_experience" in result.dimension_scores
    assert "domain_experience" in result.dimension_scores
    assert len(result.matched_skills) >= 2
    assert len(repo.matches) == 1


def test_create_match_with_missing_required_skills() -> None:
    repo = _FakeMatchingRepository()
    service = MatchService(repo)  # type: ignore[arg-type]

    async def run() -> MatchResult:
        return await service.create_match(
            CreateMatchCommand(
                target_job_id="job_python_dev",
                candidate_skills=[
                    CandidateSkill(
                        skill_name="Python",
                        skill_id="skill_python",
                        level="熟悉",
                    ),
                ],
            )
        )

    result = asyncio.run(run())

    assert result.status == TaskStatus.SUCCEEDED.value
    assert len(result.missing_skills) >= 1
    missing_skill_names = {ms.skill_name for ms in result.missing_skills}
    assert "FastAPI" in missing_skill_names


def test_get_match_returns_existing_match() -> None:
    repo = _FakeMatchingRepository()
    service = MatchService(repo)  # type: ignore[arg-type]

    async def create_match() -> MatchResult:
        return await service.create_match(
            CreateMatchCommand(
                target_job_id="job_python_dev",
                candidate_skills=[
                    CandidateSkill(skill_name="Python", skill_id="skill_python"),
                ],
            )
        )

    created = asyncio.run(create_match())

    async def get_match() -> MatchResult:
        return await service.get_match(created.match_id)

    result = asyncio.run(get_match())
    assert result.match_id == created.match_id
    assert result.target_job_id == created.target_job_id


def test_get_match_raises_for_nonexistent() -> None:
    repo = _FakeMatchingRepository()
    service = MatchService(repo)  # type: ignore[arg-type]

    async def run() -> None:
        await service.get_match("match_nonexistent")

    with pytest.raises(MatchValidationError, match="匹配记录不存在"):
        asyncio.run(run())


def test_string_similarity_works() -> None:
    from artifex.matching.matching_service import _string_similarity

    assert _string_similarity("Python", "python") == 1.0
    assert _string_similarity("Python", "Python") == 1.0
    assert _string_similarity("Python", "Java") < 0.5
    assert _string_similarity("FastAPI", "FastAPI") == 1.0


def test_skill_match_score_calculation() -> None:
    repo = _FakeMatchingRepository()
    service = MatchService(repo)  # type: ignore[arg-type]

    req = JobSkillRequirement(
        skill_id="s1",
        skill_name="Python",
        requirement_type="required",
        weight=1.0,
        confidence=0.9,
        evidence_ids=(),
    )

    cs_no_level = CandidateSkill(skill_name="Python")
    score_no_level = service._calculate_skill_match_score(req, cs_no_level)
    assert 0.0 <= score_no_level <= 1.0

    cs_master = CandidateSkill(skill_name="Python", level="精通", evidence_text="5年经验")
    score_master = service._calculate_skill_match_score(req, cs_master)
    assert score_master > score_no_level


def test_dimension_score_calculation() -> None:
    repo = _FakeMatchingRepository()
    service = MatchService(repo)  # type: ignore[arg-type]

    req = JobSkillRequirement(
        skill_id="s1",
        skill_name="Python",
        requirement_type="required",
        weight=1.0,
        confidence=1.0,
        evidence_ids=(),
    )

    cs = CandidateSkill(skill_name="Python")
    matched = [(req, cs, 1.0)]
    all_reqs = (req,)

    score = service._calculate_dimension_score(matched, all_reqs)
    assert score == pytest.approx(1.0, abs=0.01)

    score_empty = service._calculate_dimension_score([], all_reqs)
    assert score_empty == pytest.approx(0.0, abs=0.01)
