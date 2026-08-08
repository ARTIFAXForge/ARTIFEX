from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from decimal import Decimal
from uuid import uuid4

from sqlalchemy.ext.asyncio import AsyncSession

from artifex.matching.service import (
    GetMatchDetailQuery,
    MatchNotFoundError,
    MatchingService,
    MissingSkillDetail,
)
from artifex.identity.types import WorkspaceContext
from artifex.models.matching import (
    LearningPathStep,
    MatchStatus,
    RecommendationItem,
    RecommendationPriority,
)
from artifex.storage.postgres.matching import MatchingRepository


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
    match_id: str
    target_job_id: str
    overall_score: float
    summary: str
    items: list[RecommendationItemResult]
    created_at: datetime


@dataclass(frozen=True, slots=True)
class LearningPathStepResult:
    order: int
    title: str
    target_skills: list[str]
    estimated_weeks: int
    deliverable: str
    resources: list[str] = field(default_factory=list)


@dataclass(frozen=True, slots=True)
class LearningPathResult:
    learning_path_id: str
    match_id: str
    target_job_id: str
    total_hours: int
    expected_duration: str
    steps: list[LearningPathStepResult]
    created_at: datetime


@dataclass(frozen=True, slots=True)
class CreateRecommendationCommand:
    workspace: WorkspaceContext
    match_id: str
    target_job_id: str | None = None
    max_items: int = 5


@dataclass(frozen=True, slots=True)
class CreateLearningPathCommand:
    workspace: WorkspaceContext
    match_id: str
    target_job_id: str | None = None
    time_budget_weeks: int | None = None
    weekly_hours: int | None = None


@dataclass(frozen=True, slots=True)
class GetRecommendationQuery:
    workspace: WorkspaceContext
    recommendation_id: str


@dataclass(frozen=True, slots=True)
class GetLearningPathQuery:
    workspace: WorkspaceContext
    learning_path_id: str


class RecommendationNotFoundError(LookupError):
    pass


class LearningPathNotFoundError(LookupError):
    pass


class RecommendationService:
    def __init__(
        self,
        matching_repository: MatchingRepository,
        matching_service: MatchingService,
        session: AsyncSession,
    ) -> None:
        self._matching_repository = matching_repository
        self._matching_service = matching_service
        self._session = session

    async def create_recommendations(
        self, command: CreateRecommendationCommand
    ) -> RecommendationResult:
        match_result = await self._matching_service.get_match_detail(
            GetMatchDetailQuery(workspace=command.workspace, match_id=command.match_id)
        )
        if match_result is None or match_result.status != MatchStatus.SUCCEEDED.value:
            raise MatchNotFoundError(command.match_id)

        recommendation_id = f"rec_{uuid4().hex[:12]}"
        items: list[RecommendationItemResult] = []
        db_items: list[RecommendationItem] = []

        self._matching_repository.add_recommendation(
            recommendation_id=recommendation_id,
            workspace_id=command.workspace.workspace_id,
            match_id=command.match_id,
        )

        missing_skills_sorted = sorted(
            match_result.missing_skills,
            key=lambda s: s.importance,
            reverse=True,
        )

        max_items = min(command.max_items, len(missing_skills_sorted))
        for idx, missing_skill in enumerate(missing_skills_sorted[:max_items]):
            item_id = f"rec_item_{uuid4().hex[:10]}"
            priority = self._get_priority(missing_skill.importance)
            suggested_actions = self._generate_actions(missing_skill)

            items.append(
                RecommendationItemResult(
                    item_id=item_id,
                    skill_id=missing_skill.skill_id,
                    title=f"补齐{missing_skill.skill_name}能力",
                    priority=priority,
                    reason=missing_skill.reason,
                    evidence_ids=[],
                    suggested_actions=suggested_actions,
                )
            )

            db_items.append(
                RecommendationItem(
                    workspace_id=command.workspace.workspace_id,
                    recommendation_item_id=item_id,
                    recommendation_id=recommendation_id,
                    match_id=command.match_id,
                    skill_id=missing_skill.skill_id,
                    title=f"补齐{missing_skill.skill_name}能力",
                    priority=priority,
                    reason=missing_skill.reason,
                    evidence_ids=[],
                    suggested_actions=suggested_actions,
                    score=Decimal(str(missing_skill.importance)),
                    sort_order=idx,
                )
            )

        self._matching_repository.add_recommendation_items(db_items)
        await self._matching_repository.flush()

        high_count = sum(1 for i in items if i.priority == "high")
        summary = f"根据匹配分析，您与岗位匹配度为{match_result.overall_score:.0%}，建议优先补齐{high_count}项核心技能。"

        now = datetime.utcnow()
        return RecommendationResult(
            recommendation_id=recommendation_id,
            match_id=command.match_id,
            target_job_id=match_result.target_job_id,
            overall_score=match_result.overall_score,
            summary=summary,
            items=items,
            created_at=now,
        )

    async def get_recommendation(self, query: GetRecommendationQuery) -> RecommendationResult | None:
        row = await self._matching_repository.get_recommendation_by_id(
            query.recommendation_id,
            workspace_id=query.workspace.workspace_id,
        )
        if row is None:
            return None

        match_result = await self._matching_service.get_match_detail(
            GetMatchDetailQuery(workspace=query.workspace, match_id=row.match_id)
        )
        if match_result is None:
            return None

        items = [
            RecommendationItemResult(
                item_id=item.recommendation_item_id,
                skill_id=item.skill_id,
                title=item.title,
                priority=item.priority,
                reason=item.reason,
                evidence_ids=list(item.evidence_ids or []),
                suggested_actions=list(item.suggested_actions or []),
            )
            for item in row.items
        ]

        high_count = sum(1 for i in items if i.priority == "high")
        summary = f"根据匹配分析，您与岗位匹配度为{match_result.overall_score:.0%}，建议优先补齐{high_count}项核心技能。"

        return RecommendationResult(
            recommendation_id=row.recommendation_id,
            match_id=row.match_id,
            target_job_id=match_result.target_job_id,
            overall_score=match_result.overall_score,
            summary=summary,
            items=items,
            created_at=row.items[0].created_at,
        )

    async def create_learning_path(
        self, command: CreateLearningPathCommand
    ) -> LearningPathResult:
        match_result = await self._matching_service.get_match_detail(
            GetMatchDetailQuery(workspace=command.workspace, match_id=command.match_id)
        )
        if match_result is None or match_result.status != MatchStatus.SUCCEEDED.value:
            raise MatchNotFoundError(command.match_id)

        learning_path_id = f"path_{uuid4().hex[:12]}"
        steps: list[LearningPathStepResult] = []
        db_steps: list[LearningPathStep] = []

        self._matching_repository.add_learning_path(
            learning_path_id=learning_path_id,
            workspace_id=command.workspace.workspace_id,
            match_id=command.match_id,
        )

        missing_skills_sorted = sorted(
            match_result.missing_skills,
            key=lambda s: s.importance,
            reverse=True,
        )

        grouped_skills = self._group_skills_for_path(missing_skills_sorted)
        weekly_hours = command.weekly_hours or 10
        total_weeks = command.time_budget_weeks or sum(g[2] for g in grouped_skills)
        total_hours = total_weeks * weekly_hours

        for idx, (step_title, skill_names, weeks, deliverable) in enumerate(grouped_skills):
            step_order = idx + 1
            resources = self._generate_resources(skill_names)
            steps.append(
                LearningPathStepResult(
                    order=step_order,
                    title=step_title,
                    target_skills=skill_names,
                    estimated_weeks=weeks,
                    deliverable=deliverable,
                    resources=resources,
                )
            )
            step_id = f"step_{uuid4().hex[:10]}"
            db_steps.append(
                LearningPathStep(
                    workspace_id=command.workspace.workspace_id,
                    learning_path_step_id=step_id,
                    learning_path_id=learning_path_id,
                    match_id=command.match_id,
                    step_order=step_order,
                    title=step_title,
                    target_skills=skill_names,
                    estimated_weeks=weeks,
                    deliverable=deliverable,
                    resources=resources,
                )
            )

        self._matching_repository.add_learning_path_steps(db_steps)
        await self._matching_repository.flush()

        now = datetime.utcnow()
        return LearningPathResult(
            learning_path_id=learning_path_id,
            match_id=command.match_id,
            target_job_id=match_result.target_job_id,
            total_hours=total_hours,
            expected_duration=f"约{total_weeks}周（每周{weekly_hours}小时）",
            steps=steps,
            created_at=now,
        )

    async def get_learning_path(self, query: GetLearningPathQuery) -> LearningPathResult | None:
        row = await self._matching_repository.get_learning_path_by_id(
            query.learning_path_id,
            workspace_id=query.workspace.workspace_id,
        )
        if row is None:
            return None

        match_result = await self._matching_service.get_match_detail(
            GetMatchDetailQuery(workspace=query.workspace, match_id=row.match_id)
        )
        if match_result is None:
            return None

        steps = [
            LearningPathStepResult(
                order=step.step_order,
                title=step.title,
                target_skills=list(step.target_skills or []),
                estimated_weeks=step.estimated_weeks,
                deliverable=step.deliverable,
                resources=list(step.resources or []),
            )
            for step in row.steps
        ]

        total_weeks = sum(s.estimated_weeks for s in steps)
        weekly_hours = 10
        total_hours = total_weeks * weekly_hours

        return LearningPathResult(
            learning_path_id=row.learning_path_id,
            match_id=row.match_id,
            target_job_id=row.target_job_id,
            total_hours=total_hours,
            expected_duration=f"约{total_weeks}周（每周{weekly_hours}小时）",
            steps=steps,
            created_at=row.steps[0].created_at,
        )

    @staticmethod
    def _get_priority(importance: float) -> str:
        if importance >= 0.7:
            return RecommendationPriority.HIGH.value
        elif importance >= 0.4:
            return RecommendationPriority.MEDIUM.value
        else:
            return RecommendationPriority.LOW.value

    @staticmethod
    def _generate_actions(skill: MissingSkillDetail) -> list[str]:
        skill_name = skill.skill_name
        return [
            f"学习{skill_name}基础理论和核心概念",
            f"完成一个{skill_name}相关的实践项目",
            f"阅读{skill_name}官方文档和最佳实践",
        ]

    @staticmethod
    def _generate_resources(skill_names: list[str]) -> list[str]:
        return [
            f"{name}官方文档" for name in skill_names[:2]
        ] + ["在线课程平台", "技术社区博客"]

    @staticmethod
    def _group_skills_for_path(
        missing_skills: list[MissingSkillDetail],
    ) -> list[tuple[str, list[str], int, str]]:
        if not missing_skills:
            return [
                (
                    "巩固现有技能",
                    ["项目实践"],
                    2,
                    "完成一个综合技能展示项目",
                )
            ]

        groups: list[tuple[str, list[str], int, str]] = []
        high_importance = [s for s in missing_skills if s.importance >= 0.7]
        medium_importance = [s for s in missing_skills if 0.4 <= s.importance < 0.7]
        low_importance = [s for s in missing_skills if s.importance < 0.4]

        if high_importance:
            skill_names = [s.skill_name for s in high_importance[:3]]
            groups.append(
                (
                    f"掌握核心技能：{'、'.join(skill_names)}",
                    skill_names,
                    3,
                    f"完成一个涉及{'、'.join(skill_names)}的综合Demo",
                )
            )

        if medium_importance:
            skill_names = [s.skill_name for s in medium_importance[:3]]
            groups.append(
                (
                    f"提升重要技能：{'、'.join(skill_names)}",
                    skill_names,
                    2,
                    f"在项目中应用{'、'.join(skill_names)}",
                )
            )

        if low_importance:
            skill_names = [s.skill_name for s in low_importance[:3]]
            groups.append(
                (
                    f"拓展辅助技能：{'、'.join(skill_names)}",
                    skill_names,
                    2,
                    f"了解{'、'.join(skill_names)}的基本使用",
                )
            )

        groups.append(
            (
                "综合项目实战",
                ["项目整合", "问题解决"],
                3,
                "完成一个符合目标岗位要求的完整项目",
            )
        )

        return groups


__all__ = [
    "CreateLearningPathCommand",
    "CreateRecommendationCommand",
    "GetLearningPathQuery",
    "GetRecommendationQuery",
    "LearningPathNotFoundError",
    "LearningPathResult",
    "LearningPathStepResult",
    "RecommendationItemResult",
    "RecommendationNotFoundError",
    "RecommendationResult",
    "RecommendationService",
]
