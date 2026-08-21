from __future__ import annotations

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from artifex.models.job_quality import JobQualityEvaluation


class JobQualityEvaluationRepository:
    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    def add(self, evaluation: JobQualityEvaluation) -> None:
        self._session.add(evaluation)

    async def find_scored_snapshot(
        self,
        *,
        raw_posting_id: str,
        extraction_id: str,
        rubric_version: str,
    ) -> JobQualityEvaluation | None:
        return await self._session.scalar(
            select(JobQualityEvaluation)
            .where(
                JobQualityEvaluation.raw_posting_id == raw_posting_id,
                JobQualityEvaluation.extraction_id == extraction_id,
                JobQualityEvaluation.rubric_version == rubric_version,
                JobQualityEvaluation.score_status == "scored",
            )
            .order_by(JobQualityEvaluation.created_at.desc())
            .limit(1)
        )

    async def get_latest_for_job_version(
        self,
        job_version_id: str,
    ) -> JobQualityEvaluation | None:
        return await self._session.scalar(
            select(JobQualityEvaluation)
            .where(
                JobQualityEvaluation.job_version_id == job_version_id,
                JobQualityEvaluation.score_status == "scored",
            )
            .order_by(
                JobQualityEvaluation.created_at.desc(),
                JobQualityEvaluation.evaluation_id.desc(),
            )
            .limit(1)
        )


__all__ = ["JobQualityEvaluationRepository"]
