from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from artifex.models.job import Job
from artifex.models.matching import LearningPathStep, MatchResult, RecommendationItem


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
    items: list[RecommendationItem]


@dataclass(frozen=True, slots=True)
class LearningPathRow:
    learning_path_id: str
    match_id: str
    target_job_id: str
    steps: list[LearningPathStep]


class MatchingRepository:
    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    def add_match_result(self, match: MatchResult) -> None:
        self._session.add(match)

    def add_recommendation(self, recommendation_id: str, workspace_id: str, match_id: str) -> None:
        pass

    def add_recommendation_items(self, items: list[RecommendationItem]) -> None:
        self._session.add_all(items)

    def add_learning_path(self, learning_path_id: str, workspace_id: str, match_id: str) -> None:
        pass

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
                job_title = match.target_job.versions[0].title
            items.append(MatchListItemRow(match=match, job_title=job_title))

        return MatchListResult(items=items, total=total, page=page, page_size=page_size)

    async def get_recommendation_by_id(
        self, recommendation_id: str, workspace_id: str | None = None
    ) -> RecommendationRow | None:
        query = select(RecommendationItem).where(
            RecommendationItem.recommendation_id == recommendation_id
        )
        if workspace_id is not None:
            query = query.where(RecommendationItem.workspace_id == workspace_id)
        query = query.order_by(RecommendationItem.sort_order.asc())
        items = list((await self._session.scalars(query)).all())
        if not items:
            return None
        return RecommendationRow(
            recommendation_id=recommendation_id,
            match_id=items[0].match_id,
            items=items,
        )

    async def get_learning_path_by_id(
        self, learning_path_id: str, workspace_id: str | None = None
    ) -> LearningPathRow | None:
        query = select(LearningPathStep).where(
            LearningPathStep.learning_path_id == learning_path_id
        )
        if workspace_id is not None:
            query = query.where(LearningPathStep.workspace_id == workspace_id)
        query = query.order_by(LearningPathStep.step_order.asc())
        steps = list((await self._session.scalars(query)).all())
        if not steps:
            return None
        match = await self.get_match_by_id(steps[0].match_id, workspace_id=workspace_id)
        if match is None:
            return None
        return LearningPathRow(
            learning_path_id=learning_path_id,
            match_id=steps[0].match_id,
            target_job_id=match.target_job_id,
            steps=steps,
        )

    async def get_recommendations_by_match_id(
        self, match_id: str, workspace_id: str | None = None
    ) -> RecommendationRow | None:
        query = select(RecommendationItem).where(RecommendationItem.match_id == match_id)
        if workspace_id is not None:
            query = query.where(RecommendationItem.workspace_id == workspace_id)
        query = query.order_by(RecommendationItem.sort_order.asc())
        items = list((await self._session.scalars(query)).all())
        if not items:
            return None
        return RecommendationRow(
            recommendation_id=items[0].recommendation_id,
            match_id=match_id,
            items=items,
        )

    async def get_learning_path_by_match_id(
        self, match_id: str, workspace_id: str | None = None
    ) -> LearningPathRow | None:
        query = select(LearningPathStep).where(LearningPathStep.match_id == match_id)
        if workspace_id is not None:
            query = query.where(LearningPathStep.workspace_id == workspace_id)
        query = query.order_by(LearningPathStep.step_order.asc())
        steps = list((await self._session.scalars(query)).all())
        if not steps:
            return None
        match = await self.get_match_by_id(match_id, workspace_id=workspace_id)
        if match is None:
            return None
        return LearningPathRow(
            learning_path_id=steps[0].learning_path_id,
            match_id=match_id,
            target_job_id=match.target_job_id,
            steps=steps,
        )


__all__ = [
    "LearningPathRow",
    "MatchListItemRow",
    "MatchListResult",
    "MatchingRepository",
    "RecommendationRow",
]
