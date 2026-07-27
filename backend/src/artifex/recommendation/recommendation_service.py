from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from artifex.matching.matching_service import (
    MatchResult,
    MatchService,
    MatchValidationError,
)
from artifex.models.matching import (
    LearningPath,
    LearningPathStep,
    Recommendation,
    RecommendationItem,
)
from artifex.storage.postgres.matching import (
    LearningPathNotFoundError,
    LearningPathRepository,
    RecommendationNotFoundError,
    RecommendationRepository,
)


class RecommendationValidationError(ValueError):
    pass


@dataclass(frozen=True, slots=True)
class CreateRecommendationCommand:
    match_id: str
    target_job_id: str
    max_items: int = 5


@dataclass(frozen=True, slots=True)
class RecommendationItemResult:
    item_id: str
    skill_id: str | None
    title: str
    priority: str
    reason: str
    evidence_ids: list[str]
    suggested_actions: list[str]


@dataclass(frozen=True, slots=True)
class RecommendationResult:
    recommendation_id: str
    items: tuple[RecommendationItemResult, ...]


@dataclass(frozen=True, slots=True)
class CreateLearningPathCommand:
    match_id: str
    target_job_id: str
    time_budget_weeks: int | None = None
    weekly_hours: int | None = None


@dataclass(frozen=True, slots=True)
class LearningPathStepResult:
    order: int
    title: str
    target_skills: list[str]
    estimated_weeks: int
    deliverable: str
    resources: list[dict[str, Any]]


@dataclass(frozen=True, slots=True)
class LearningPathResult:
    learning_path_id: str
    steps: tuple[LearningPathStepResult, ...]
    generated_from: dict[str, Any]
    time_budget_weeks: int | None
    weekly_hours: int | None
    total_estimated_weeks: int | None


class RecommendationService:
    _SKILL_LEARNING_RESOURCES: dict[str, list[dict[str, str]]] = {
        "python": [
            {"type": "course", "name": "Python 官方教程", "url": "https://docs.python.org/zh-cn/3/tutorial/"},
            {"type": "practice", "name": "LeetCode Python 题库", "url": "https://leetcode.cn/"},
        ],
        "vector_database": [
            {"type": "course", "name": "向量数据库入门", "url": "https://www.pinecone.io/learn/"},
            {"type": "practice", "name": "Qdrant 官方教程", "url": "https://qdrant.tech/documentation/"},
        ],
        "rag": [
            {"type": "course", "name": "RAG 技术详解", "url": "https://python.langchain.com/docs/use_cases/question_answering/"},
            {"type": "practice", "name": "LangChain RAG 教程", "url": "https://python.langchain.com/"},
        ],
        "llm": [
            {"type": "course", "name": "大模型基础", "url": "https://www.coursera.org/learn/generative-ai-with-llms"},
        ],
        "prompt_engineering": [
            {"type": "course", "name": "Prompt Engineering Guide", "url": "https://www.promptingguide.ai/"},
        ],
        "cloud_native": [
            {"type": "course", "name": "CNCF 云原生入门", "url": "https://www.cncf.io/"},
        ],
        "neo4j": [
            {"type": "course", "name": "Neo4j 官方教程", "url": "https://neo4j.com/docs/"},
            {"type": "practice", "name": "GraphAcademy", "url": "https://graphacademy.neo4j.com/"},
        ],
    }

    _SKILL_PREREQUISITES: dict[str, list[str]] = {
        "rag": ["vector_database", "prompt_engineering"],
        "llm_agent": ["python", "llm", "prompt_engineering"],
        "langgraph": ["python", "llm", "rag"],
        "workflow_automation": ["python"],
        "cloud_native": ["docker", "kubernetes"],
        "kubernetes": ["docker"],
    }

    def __init__(
        self,
        match_service: MatchService,
        recommendation_repository: RecommendationRepository,
        learning_path_repository: LearningPathRepository,
    ) -> None:
        self._match_service = match_service
        self._recommendation_repo = recommendation_repository
        self._learning_path_repo = learning_path_repository

    async def create_recommendation(
        self, command: CreateRecommendationCommand
    ) -> RecommendationResult:
        try:
            match_result = await self._match_service.get_match(command.match_id)
        except MatchValidationError as error:
            raise RecommendationValidationError(str(error)) from error

        if match_result.target_job_id != command.target_job_id:
            raise RecommendationValidationError("匹配记录与目标岗位不匹配")

        existing = await self._recommendation_repo.get_latest_recommendation_by_match(
            command.match_id
        )
        if existing is not None:
            return self._to_recommendation_result(existing)

        recommendation = Recommendation(
            recommendation_id=self._recommendation_repo.generate_recommendation_id(),
            match_id=command.match_id,
            target_job_id=command.target_job_id,
        )

        items: list[RecommendationItem] = []
        item_results: list[RecommendationItemResult] = []

        sorted_missing = sorted(
            match_result.missing_skills,
            key=lambda x: x.importance,
            reverse=True,
        )

        for missing in sorted_missing[: command.max_items]:
            priority = self._calculate_priority(missing.importance)
            suggested_actions = self._generate_suggested_actions(missing.skill_name)
            item = RecommendationItem(
                item_id=self._recommendation_repo.generate_recommendation_item_id(),
                recommendation_id=recommendation.recommendation_id,
                skill_id=missing.skill_id,
                title=f"补齐{missing.skill_name}能力",
                priority=priority,
                reason=missing.reason,
                evidence_ids=[],
                suggested_actions=suggested_actions,
            )
            items.append(item)
            item_results.append(
                RecommendationItemResult(
                    item_id=item.item_id,
                    skill_id=item.skill_id,
                    title=item.title,
                    priority=item.priority,
                    reason=item.reason,
                    evidence_ids=list(item.evidence_ids),
                    suggested_actions=list(item.suggested_actions),
                )
            )

        for item in items:
            self._recommendation_repo._session.add(item)

        await self._recommendation_repo.create_recommendation(recommendation)

        return RecommendationResult(
            recommendation_id=recommendation.recommendation_id,
            items=tuple(item_results),
        )

    async def get_recommendation(self, recommendation_id: str) -> RecommendationResult:
        try:
            rec = await self._recommendation_repo.get_recommendation(recommendation_id)
        except RecommendationNotFoundError as error:
            raise RecommendationValidationError(str(error)) from error
        return self._to_recommendation_result(rec)

    async def create_learning_path(
        self, command: CreateLearningPathCommand
    ) -> LearningPathResult:
        try:
            match_result = await self._match_service.get_match(command.match_id)
        except MatchValidationError as error:
            raise RecommendationValidationError(str(error)) from error

        if match_result.target_job_id != command.target_job_id:
            raise RecommendationValidationError("匹配记录与目标岗位不匹配")

        existing = await self._learning_path_repo.get_latest_learning_path_by_match(
            command.match_id
        )
        if existing is not None:
            return self._to_learning_path_result(existing)

        sorted_missing = sorted(
            match_result.missing_skills,
            key=lambda x: x.importance,
            reverse=True,
        )

        skill_queue: list[tuple[str, float]] = [
            (ms.skill_name, ms.importance) for ms in sorted_missing
        ]
        ordered_skills: list[tuple[str, float]] = []
        visited: set[str] = set()

        while skill_queue:
            skill_name, importance = skill_queue.pop(0)
            skill_key = skill_name.lower().replace(" ", "_")
            if skill_key in visited:
                continue
            visited.add(skill_key)
            prereqs = self._SKILL_PREREQUISITES.get(skill_key, [])
            for prereq in reversed(prereqs):
                if prereq not in visited:
                    skill_queue.insert(0, (prereq.replace("_", " ").title(), importance * 0.8))
            ordered_skills.append((skill_name, importance))

        steps: list[LearningPathStep] = []
        step_results: list[LearningPathStepResult] = []
        total_weeks = 0

        for idx, (skill_name, importance) in enumerate(ordered_skills, start=1):
            estimated_weeks = self._estimate_skill_learning_weeks(importance, command.weekly_hours)
            total_weeks += estimated_weeks
            skill_key = skill_name.lower().replace(" ", "_")
            resources = self._SKILL_LEARNING_RESOURCES.get(skill_key, [])
            deliverable = self._generate_deliverable(skill_name)
            step = LearningPathStep(
                step_id=self._learning_path_repo.generate_step_id(),
                learning_path_id="",
                order=idx,
                title=f"掌握{skill_name}",
                target_skills=[skill_name],
                estimated_weeks=estimated_weeks,
                deliverable=deliverable,
                resources=resources,
            )
            steps.append(step)
            step_results.append(
                LearningPathStepResult(
                    order=idx,
                    title=step.title,
                    target_skills=[skill_name],
                    estimated_weeks=estimated_weeks,
                    deliverable=deliverable,
                    resources=list(resources),
                )
            )

        if command.time_budget_weeks and total_weeks > command.time_budget_weeks:
            scale_factor = command.time_budget_weeks / total_weeks
            adjusted_steps = []
            adjusted_results = []
            for step, result in zip(steps, step_results, strict=True):
                new_weeks = max(1, int(step.estimated_weeks * scale_factor))
                step.estimated_weeks = new_weeks
                adjusted_steps.append(step)
                adjusted_results.append(
                    LearningPathStepResult(
                        order=result.order,
                        title=result.title,
                        target_skills=result.target_skills,
                        estimated_weeks=new_weeks,
                        deliverable=result.deliverable,
                        resources=result.resources,
                    )
                )
            steps = adjusted_steps
            step_results = adjusted_results
            total_weeks = command.time_budget_weeks

        learning_path = LearningPath(
            learning_path_id=self._learning_path_repo.generate_learning_path_id(),
            match_id=command.match_id,
            target_job_id=command.target_job_id,
            time_budget_weeks=command.time_budget_weeks,
            weekly_hours=command.weekly_hours,
            total_estimated_weeks=total_weeks,
        )

        for step in steps:
            step.learning_path_id = learning_path.learning_path_id
            self._learning_path_repo._session.add(step)

        await self._learning_path_repo.create_learning_path(learning_path)

        return LearningPathResult(
            learning_path_id=learning_path.learning_path_id,
            steps=tuple(step_results),
            generated_from={
                "match_id": command.match_id,
                "target_job_id": command.target_job_id,
            },
            time_budget_weeks=command.time_budget_weeks,
            weekly_hours=command.weekly_hours,
            total_estimated_weeks=total_weeks,
        )

    async def get_learning_path(self, learning_path_id: str) -> LearningPathResult:
        try:
            path = await self._learning_path_repo.get_learning_path(learning_path_id)
        except LearningPathNotFoundError as error:
            raise RecommendationValidationError(str(error)) from error
        return self._to_learning_path_result(path)

    def _calculate_priority(self, importance: float) -> str:
        if importance >= 0.7:
            return "high"
        if importance >= 0.4:
            return "medium"
        return "low"

    def _generate_suggested_actions(self, skill_name: str) -> list[str]:
        skill_key = skill_name.lower().replace(" ", "_")
        actions = [
            f"系统学习{skill_name}的基础概念和核心原理",
            f"完成一个{skill_name}相关的实战项目",
        ]
        if skill_key in self._SKILL_LEARNING_RESOURCES:
            resources = self._SKILL_LEARNING_RESOURCES[skill_key]
            for res in resources[:2]:
                if res.get("type") == "practice":
                    actions.append(f"参考{res['name']}进行实践练习")
        return actions

    def _estimate_skill_learning_weeks(
        self, importance: float, weekly_hours: int | None
    ) -> int:
        base_weeks = 2
        hours_per_week = weekly_hours or 10
        if hours_per_week >= 20:
            base_weeks = max(1, base_weeks - 1)
        if importance >= 0.8:
            base_weeks += 1
        return base_weeks

    def _generate_deliverable(self, skill_name: str) -> str:
        return f"完成一个{skill_name}相关的实战Demo或项目"

    def _to_recommendation_result(self, rec: Recommendation) -> RecommendationResult:
        return RecommendationResult(
            recommendation_id=rec.recommendation_id,
            items=tuple(
                RecommendationItemResult(
                    item_id=item.item_id,
                    skill_id=item.skill_id,
                    title=item.title,
                    priority=item.priority,
                    reason=item.reason,
                    evidence_ids=list(item.evidence_ids),
                    suggested_actions=list(item.suggested_actions),
                )
                for item in rec.items
            ),
        )

    def _to_learning_path_result(self, path: LearningPath) -> LearningPathResult:
        return LearningPathResult(
            learning_path_id=path.learning_path_id,
            steps=tuple(
                LearningPathStepResult(
                    order=step.order,
                    title=step.title,
                    target_skills=list(step.target_skills),
                    estimated_weeks=step.estimated_weeks,
                    deliverable=step.deliverable,
                    resources=list(step.resources),
                )
                for step in path.steps
            ),
            generated_from={
                "match_id": path.match_id,
                "target_job_id": path.target_job_id,
            },
            time_budget_weeks=path.time_budget_weeks,
            weekly_hours=path.weekly_hours,
            total_estimated_weeks=path.total_estimated_weeks,
        )


__all__ = [
    "CreateLearningPathCommand",
    "CreateRecommendationCommand",
    "LearningPathResult",
    "LearningPathStepResult",
    "RecommendationItemResult",
    "RecommendationResult",
    "RecommendationService",
    "RecommendationValidationError",
]
