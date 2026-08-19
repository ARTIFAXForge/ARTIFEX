from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from artifex.models.job import Job
from artifex.models.matching import (
    LearningPath,
    LearningPathStep,
    MatchResult,
    Recommendation,
    RecommendationItem,
)


@dataclass(frozen=True, slots=True)
class MatchListItemRow:
    match: MatchResult
    job_title: str | None


@dataclass(frozen=True, slots=True)
class MatchListResult:
    items: list[MatchListItemRow]
    total: int
    page: int
    page_size: int


@dataclass(frozen=True, slots=True)
class RecommendationRow:
    recommendation_id: str
    match_id: str
    created_at: datetime
    items: list[RecommendationItem]


@dataclass(frozen=True, slots=True)
class LearningPathRow:
    learning_path_id: str
    match_id: str
    requested_time_budget_weeks: int | None
    total_weeks: int
    weekly_hours: int
    created_at: datetime
    steps: list[LearningPathStep]


class MatchingRepository:
    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    def add_match_result(self, match: MatchResult) -> None:
        self._session.add(match)

    def add_recommendation(self, recommendation: Recommendation) -> None:
        self._session.add(recommendation)

    def add_recommendation_items(self, items: list[RecommendationItem]) -> None:
        self._session.add_all(items)

    def add_learning_path(self, learning_path: LearningPath) -> None:
        self._session.add(learning_path)

    def add_learning_path_steps(self, steps: list[LearningPathStep]) -> None:
        self._session.add_all(steps)

    async def flush(self) -> None:
        await self._session.flush()

    async def get_match_by_id(self, match_id: str, workspace_id: str | None = None) -> MatchResult | None:
        query = select(MatchResult).where(MatchResult.match_id == match_id)
        if workspace_id is not None:
            query = query.where(MatchResult.workspace_id == workspace_id)
        return await self._session.scalar(query)

    async def list_matches(
        self,
        *,
        workspace_id: str,
        page: int,
        page_size: int,
        job_id: str | None = None,
        resume_id: str | None = None,
        status_filter: str | None = None,
    ) -> MatchListResult:
        query = select(MatchResult).where(MatchResult.workspace_id == workspace_id)
        count_query = select(func.count(MatchResult.match_id)).where(
            MatchResult.workspace_id == workspace_id
        )

        if job_id is not None:
            query = query.where(MatchResult.target_job_id == job_id)
            count_query = count_query.where(MatchResult.target_job_id == job_id)
        if resume_id is not None:
            query = query.where(MatchResult.resume_id == resume_id)
            count_query = count_query.where(MatchResult.resume_id == resume_id)
        if status_filter is not None:
            query = query.where(MatchResult.status == status_filter)
            count_query = count_query.where(MatchResult.status == status_filter)

        total = (await self._session.scalar(count_query)) or 0

        query = (
            query.options(selectinload(MatchResult.target_job).selectinload(Job.versions))
            .order_by(MatchResult.created_at.desc())
            .offset((page - 1) * page_size)
            .limit(page_size)
        )
        result = list((await self._session.scalars(query)).all())

        items: list[MatchListItemRow] = []
        for match in result:
            job_title = None
            if match.target_job and match.target_job.versions:
                job_title = match.target_job.versions[0].job_name
            items.append(MatchListItemRow(match=match, job_title=job_title))

        return MatchListResult(items=items, total=total, page=page, page_size=page_size)

    async def get_recommendation_by_id(
        self, recommendation_id: str, workspace_id: str | None = None
    ) -> RecommendationRow | None:
        query = select(Recommendation).where(
            Recommendation.recommendation_id == recommendation_id
        ).options(selectinload(Recommendation.items))
        if workspace_id is not None:
            query = query.where(Recommendation.workspace_id == workspace_id)
        recommendation = await self._session.scalar(query)
        if recommendation is None:
            return None
        return RecommendationRow(
            recommendation_id=recommendation.recommendation_id,
            match_id=recommendation.match_id,
            created_at=recommendation.created_at,
            items=list(recommendation.items),
        )

    async def get_learning_path_by_id(
        self, learning_path_id: str, workspace_id: str | None = None
    ) -> LearningPathRow | None:
        query = select(LearningPath).where(
            LearningPath.learning_path_id == learning_path_id
        ).options(selectinload(LearningPath.steps))
        if workspace_id is not None:
            query = query.where(LearningPath.workspace_id == workspace_id)
        learning_path = await self._session.scalar(query)
        if learning_path is None:
            return None
        return LearningPathRow(
            learning_path_id=learning_path.learning_path_id,
            match_id=learning_path.match_id,
            requested_time_budget_weeks=learning_path.requested_time_budget_weeks,
            total_weeks=learning_path.total_weeks,
            weekly_hours=learning_path.weekly_hours,
            created_at=learning_path.created_at,
            steps=list(learning_path.steps),
        )

    async def get_recommendations_by_match_id(
        self, match_id: str, workspace_id: str | None = None
    ) -> RecommendationRow | None:
        query = select(Recommendation).where(Recommendation.match_id == match_id)
        if workspace_id is not None:
            query = query.where(Recommendation.workspace_id == workspace_id)
        query = query.order_by(
            Recommendation.created_at.desc(), Recommendation.recommendation_id.desc()
        ).limit(1)
        recommendation = await self._session.scalar(query)
        if recommendation is None:
            return None
        return await self.get_recommendation_by_id(
            recommendation.recommendation_id,
            workspace_id=workspace_id,
        )

    async def get_learning_path_by_match_id(
        self, match_id: str, workspace_id: str | None = None
    ) -> LearningPathRow | None:
        query = select(LearningPath).where(LearningPath.match_id == match_id)
        if workspace_id is not None:
            query = query.where(LearningPath.workspace_id == workspace_id)
        query = query.order_by(
            LearningPath.created_at.desc(), LearningPath.learning_path_id.desc()
        ).limit(1)
        learning_path = await self._session.scalar(query)
        if learning_path is None:
            return None
        return await self.get_learning_path_by_id(
            learning_path.learning_path_id,
            workspace_id=workspace_id,
        )


__all__ = [
    "LearningPathRow",
    "MatchListItemRow",
    "MatchListResult",
    "MatchingRepository",
    "RecommendationRow",
]
