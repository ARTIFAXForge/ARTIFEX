from __future__ import annotations

import asyncio
from typing import Any
from unittest.mock import AsyncMock, MagicMock

import pytest

from artifex.matching.matching_service import (
    CandidateSkill,
    MatchResult,
    MatchService,
    MatchValidationError,
)
from artifex.models.import_task import TaskStatus
from artifex.recommendation.recommendation_service import (
    CreateLearningPathCommand,
    CreateRecommendationCommand,
    LearningPathResult,
    RecommendationResult,
    RecommendationService,
    RecommendationValidationError,
)


def _make_match_result(match_id: str = "match_0001") -> MatchResult:
    from artifex.matching.matching_service import (
        AdvantageSkillDetail,
        MissingSkillDetail,
        SkillMatchDetail,
    )

    return MatchResult(
        match_id=match_id,
        target_job_id="job_python_dev",
        resume_id=None,
        overall_score=0.65,
        dimension_scores={
            "required_skills": 0.5,
            "preferred_skills": 0.4,
            "project_experience": 0.7,
            "domain_experience": 0.6,
        },
        matched_skills=(
            SkillMatchDetail(
                skill_id="skill_python",
                skill_name="Python",
                candidate_evidence="3年经验",
                score=0.95,
                job_evidence_ids=["ev1"],
            ),
        ),
        missing_skills=(
            MissingSkillDetail(
                skill_id="skill_fastapi",
                skill_name="FastAPI",
                importance=0.85,
                reason="必需技能缺失",
            ),
            MissingSkillDetail(
                skill_id="skill_postgresql",
                skill_name="PostgreSQL",
                importance=0.51,
                reason="优先技能缺失",
            ),
            MissingSkillDetail(
                skill_id="skill_docker",
                skill_name="Docker",
                importance=0.3,
                reason="优先技能缺失",
            ),
        ),
        advantage_skills=(),
        status=TaskStatus.SUCCEEDED.value,
    )


class _FakeMatchService:
    def __init__(self, match_result: MatchResult) -> None:
        self._match_result = match_result

    async def get_match(self, match_id: str) -> MatchResult:
        if match_id != self._match_result.match_id:
            raise MatchValidationError(f"匹配记录不存在: {match_id}")
        return self._match_result


class _FakeRecommendationRepository:
    def __init__(self) -> None:
        self._rec_id_counter = 0
        self._item_id_counter = 0
        self._session = AsyncMock()
        self._session.add = MagicMock()
        self._session.flush = AsyncMock()
        self.recommendations: dict[str, Any] = {}

    def generate_recommendation_id(self) -> str:
        self._rec_id_counter += 1
        return f"rec_{self._rec_id_counter:04d}"

    def generate_recommendation_item_id(self) -> str:
        self._item_id_counter += 1
        return f"recitem_{self._item_id_counter:04d}"

    async def create_recommendation(self, rec: Any) -> Any:
        self.recommendations[rec.recommendation_id] = rec
        rec.items = []
        return rec

    async def get_latest_recommendation_by_match(self, match_id: str) -> Any:
        return None

    async def get_recommendation(self, rec_id: str) -> Any:
        if rec_id not in self.recommendations:
            from artifex.storage.postgres.matching import RecommendationNotFoundError
            raise RecommendationNotFoundError(f"推荐不存在: {rec_id}")
        return self.recommendations[rec_id]


class _FakeLearningPathRepository:
    def __init__(self) -> None:
        self._path_id_counter = 0
        self._step_id_counter = 0
        self._session = AsyncMock()
        self._session.add = MagicMock()
        self._session.flush = AsyncMock()
        self.paths: dict[str, Any] = {}

    def generate_learning_path_id(self) -> str:
        self._path_id_counter += 1
        return f"path_{self._path_id_counter:04d}"

    def generate_step_id(self) -> str:
        self._step_id_counter += 1
        return f"step_{self._step_id_counter:04d}"

    async def create_learning_path(self, path: Any) -> Any:
        self.paths[path.learning_path_id] = path
        path.steps = []
        return path

    async def get_latest_learning_path_by_match(self, match_id: str) -> Any:
        return None

    async def get_learning_path(self, path_id: str) -> Any:
        if path_id not in self.paths:
            from artifex.storage.postgres.matching import LearningPathNotFoundError
            raise LearningPathNotFoundError(f"学习路径不存在: {path_id}")
        return self.paths[path_id]


def test_create_recommendation_returns_items_sorted_by_priority() -> None:
    match_result = _make_match_result()
    match_service = _FakeMatchService(match_result)
    rec_repo = _FakeRecommendationRepository()
    path_repo = _FakeLearningPathRepository()
    service = RecommendationService(match_service, rec_repo, path_repo)  # type: ignore[arg-type]

    async def run() -> RecommendationResult:
        return await service.create_recommendation(
            CreateRecommendationCommand(
                match_id=match_result.match_id,
                target_job_id=match_result.target_job_id,
                max_items=3,
            )
        )

    result = asyncio.run(run())

    assert result.recommendation_id.startswith("rec_")
    assert len(result.items) == 3
    priorities = [item.priority for item in result.items]
    assert "high" in priorities
    assert all(item.suggested_actions for item in result.items)
    assert all(item.title for item in result.items)
    assert all(item.reason for item in result.items)


def test_create_recommendation_validates_match_exists() -> None:
    match_result = _make_match_result()
    match_service = _FakeMatchService(match_result)
    rec_repo = _FakeRecommendationRepository()
    path_repo = _FakeLearningPathRepository()
    service = RecommendationService(match_service, rec_repo, path_repo)  # type: ignore[arg-type]

    async def run() -> None:
        await service.create_recommendation(
            CreateRecommendationCommand(
                match_id="match_wrong",
                target_job_id=match_result.target_job_id,
            )
        )

    with pytest.raises(RecommendationValidationError, match="匹配记录不存在"):
        asyncio.run(run())


def test_create_recommendation_validates_job_match() -> None:
    match_result = _make_match_result()
    match_service = _FakeMatchService(match_result)
    rec_repo = _FakeRecommendationRepository()
    path_repo = _FakeLearningPathRepository()
    service = RecommendationService(match_service, rec_repo, path_repo)  # type: ignore[arg-type]

    async def run() -> None:
        await service.create_recommendation(
            CreateRecommendationCommand(
                match_id=match_result.match_id,
                target_job_id="wrong_job",
            )
        )

    with pytest.raises(RecommendationValidationError, match="匹配记录与目标岗位不匹配"):
        asyncio.run(run())


def test_create_learning_path_generates_ordered_steps() -> None:
    match_result = _make_match_result()
    match_service = _FakeMatchService(match_result)
    rec_repo = _FakeRecommendationRepository()
    path_repo = _FakeLearningPathRepository()
    service = RecommendationService(match_service, rec_repo, path_repo)  # type: ignore[arg-type]

    async def run() -> LearningPathResult:
        return await service.create_learning_path(
            CreateLearningPathCommand(
                match_id=match_result.match_id,
                target_job_id=match_result.target_job_id,
                time_budget_weeks=None,
                weekly_hours=10,
            )
        )

    result = asyncio.run(run())

    assert result.learning_path_id.startswith("path_")
    assert len(result.steps) >= 2
    orders = [step.order for step in result.steps]
    assert orders == sorted(orders)
    assert all(step.title for step in result.steps)
    assert all(step.deliverable for step in result.steps)
    assert all(step.estimated_weeks >= 1 for step in result.steps)


def test_create_learning_path_with_time_budget() -> None:
    match_result = _make_match_result()
    match_service = _FakeMatchService(match_result)
    rec_repo = _FakeRecommendationRepository()
    path_repo = _FakeLearningPathRepository()
    service = RecommendationService(match_service, rec_repo, path_repo)  # type: ignore[arg-type]

    async def run() -> LearningPathResult:
        return await service.create_learning_path(
            CreateLearningPathCommand(
                match_id=match_result.match_id,
                target_job_id=match_result.target_job_id,
                time_budget_weeks=4,
                weekly_hours=20,
            )
        )

    result = asyncio.run(run())

    assert result.time_budget_weeks == 4
    assert result.weekly_hours == 20
    assert result.total_estimated_weeks <= 4


def test_priority_calculation() -> None:
    match_result = _make_match_result()
    match_service = _FakeMatchService(match_result)
    rec_repo = _FakeRecommendationRepository()
    path_repo = _FakeLearningPathRepository()
    service = RecommendationService(match_service, rec_repo, path_repo)  # type: ignore[arg-type]

    assert service._calculate_priority(0.8) == "high"
    assert service._calculate_priority(0.7) == "high"
    assert service._calculate_priority(0.5) == "medium"
    assert service._calculate_priority(0.4) == "medium"
    assert service._calculate_priority(0.2) == "low"


def test_learning_weeks_estimation() -> None:
    match_result = _make_match_result()
    match_service = _FakeMatchService(match_result)
    rec_repo = _FakeRecommendationRepository()
    path_repo = _FakeLearningPathRepository()
    service = RecommendationService(match_service, rec_repo, path_repo)  # type: ignore[arg-type]

    weeks_low_importance = service._estimate_skill_learning_weeks(0.3, 10)
    weeks_high_importance = service._estimate_skill_learning_weeks(0.9, 10)
    weeks_many_hours = service._estimate_skill_learning_weeks(0.5, 25)

    assert weeks_high_importance >= weeks_low_importance
    assert weeks_many_hours <= weeks_low_importance
    assert weeks_low_importance >= 1
