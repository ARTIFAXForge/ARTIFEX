"""Application service for role-capability analysis and profile publication."""

from __future__ import annotations

from dataclasses import dataclass, replace
from datetime import UTC, datetime, time
from uuid import uuid4

from sqlalchemy.ext.asyncio import AsyncSession

from artifex.api.schemas.evolution import TimeWindow
from artifex.evolution.capability_engine import analyze_role_capabilities
from artifex.evolution.capability_schema import CapabilityEvolutionConfig
from artifex.evolution.service_types import (
    CapabilityProfileRecord,
    CapabilityRunRecord,
)
from artifex.storage.postgres.role_capability import RoleCapabilityRepository
from artifex.storage.postgres.workspace_scope import get_workspace_scope


@dataclass(frozen=True, slots=True)
class AnalyzeTask:
    evolution_id: str
    ready: bool


class JobEvolutionService:
    """Orchestrate deterministic analysis without touching extraction rows."""

    def __init__(
        self,
        repository: RoleCapabilityRepository,
        session: AsyncSession,
    ) -> None:
        self._repository = repository
        self._session = session

    async def analyze(
        self,
        *,
        job_id: str,
        baseline_window: TimeWindow,
        current_window: TimeWindow,
        source_ids: list[str],
        min_confidence: float,
    ) -> AnalyzeTask | None:
        baseline_start, baseline_end = _datetime_window(baseline_window)
        current_start, current_end = _datetime_window(current_window)
        if baseline_end >= current_start:
            raise ValueError("基准窗口必须早于且不得重叠当前窗口")

        source = await self._repository.load_analysis_input(
            job_id=job_id,
            baseline_start=baseline_start,
            current_end=current_end,
            source_ids=source_ids or None,
        )
        if source is None:
            return None

        config = replace(
            CapabilityEvolutionConfig(),
            minimum_skill_confidence=min_confidence,
        )
        analysis = analyze_role_capabilities(
            source.observations,
            role_id=source.job_id,
            role_name=source.job_name,
            baseline_start=baseline_start,
            baseline_end=baseline_end,
            current_start=current_start,
            current_end=current_end,
            policies=source.policies,
            previous_items=source.previous_items,
            config=config,
        )
        evolution_id = f"evol_{uuid4().hex[:24]}"
        await self._repository.save_analysis(
            evolution_id=evolution_id,
            workspace_id=get_workspace_scope(self._session),
            source_ids=source_ids,
            base_job_version=source.base_job_version,
            min_confidence=min_confidence,
            analysis=analysis,
            config=config,
        )
        return AnalyzeTask(
            evolution_id=evolution_id,
            ready=analysis.diagnostics.ready,
        )

    async def get_latest(self, *, job_id: str) -> CapabilityRunRecord | None:
        return await self._repository.get_latest_run(job_id)

    async def approve(
        self,
        *,
        job_id: str,
        evolution_id: str,
        reviewer: str,
        approved_candidate_ids: list[str],
        rejected_candidate_ids: list[str],
        review_note: str | None,
    ) -> CapabilityProfileRecord | None:
        return await self._repository.publish_profile(
            job_id=job_id,
            evolution_id=evolution_id,
            reviewer=reviewer,
            approved_candidate_ids=approved_candidate_ids,
            rejected_candidate_ids=rejected_candidate_ids,
            review_note=review_note,
        )

    async def get_latest_profile(
        self, *, job_id: str
    ) -> CapabilityProfileRecord | None:
        return await self._repository.get_latest_profile(job_id)


def _datetime_window(value: TimeWindow) -> tuple[datetime, datetime]:
    return (
        datetime.combine(value.start, time.min, tzinfo=UTC),
        datetime.combine(value.end, time.max, tzinfo=UTC),
    )


__all__ = ["AnalyzeTask", "JobEvolutionService"]
