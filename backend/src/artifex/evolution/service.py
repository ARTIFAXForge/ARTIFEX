"""Application service for role-capability analysis and profile publication."""

from __future__ import annotations

import asyncio
from dataclasses import dataclass, replace
from datetime import UTC, datetime, time
from hashlib import sha256
import json
from uuid import uuid4

from sqlalchemy.ext.asyncio import AsyncSession
from loguru import logger

from artifex.api.schemas.evolution import MAX_EVOLUTION_SPAN_DAYS, TimeWindow
from artifex.core.settings import Settings
from artifex.evolution.capability_engine import analyze_role_capabilities
from artifex.evolution.capability_schema import (
    CapabilityEvolutionConfig,
    CapabilityProfileAnalysis,
    ExtractionCohort,
    ProfileItemCandidate,
)
from artifex.evolution.errors import (
    JobEvolutionAnalysisConflictError,
    JobEvolutionSemanticReviewUnavailableError,
)
from artifex.evolution.hybrid_engine import combine_ecosystem_with_jd_analysis
from artifex.evolution.ecosystem_reviewer import EcosystemImpactReviewer
from artifex.extraction import NORMALIZER_VERSION, PROMPT_VERSION, SCHEMA_VERSION
from artifex.evolution.service_types import (
    CapabilityAnalysisInput,
    CapabilityProfileRecord,
    CapabilityRunRecord,
    CapabilitySupplementRecord,
)
from artifex.storage.postgres.role_capability import RoleCapabilityRepository
from artifex.storage.postgres.ecosystem_trends import EcosystemTrendRepository
from artifex.storage.postgres.workspace_scope import get_workspace_scope


@dataclass(frozen=True, slots=True)
class AnalyzeTask:
    evolution_id: str
    ready: bool
    task_id: str
    status: str
    supplement_run_id: str | None = None


class JobEvolutionService:
    """Orchestrate deterministic analysis without touching extraction rows."""

    def __init__(
        self,
        repository: RoleCapabilityRepository,
        session: AsyncSession,
        settings: Settings | None = None,
        ecosystem_repository: EcosystemTrendRepository | None = None,
        ecosystem_reviewer: EcosystemImpactReviewer | None = None,
    ) -> None:
        self._repository = repository
        self._session = session
        self._settings = settings
        self._ecosystem_repository = ecosystem_repository
        self._ecosystem_reviewer = ecosystem_reviewer

    async def analyze(
        self,
        *,
        job_id: str,
        baseline_window: TimeWindow,
        current_window: TimeWindow,
        source_ids: list[str],
        min_confidence: float,
        allow_web_supplement: bool = True,
        preferred_cohort: ExtractionCohort | None = None,
    ) -> AnalyzeTask | None:
        baseline_start, baseline_end = _datetime_window(baseline_window)
        current_start, current_end = _datetime_window(current_window)
        if baseline_end >= current_start:
            raise ValueError("基准窗口必须早于且不得重叠当前窗口")
        if (
            current_window.end - baseline_window.start
        ).days + 1 > MAX_EVOLUTION_SPAN_DAYS:
            raise ValueError(
                f"基准开始到当前结束不得超过 {MAX_EVOLUTION_SPAN_DAYS} 天"
            )

        source = await self._repository.load_analysis_input(
            job_id=job_id,
            baseline_start=baseline_start,
            current_end=current_end,
            source_ids=source_ids or None,
        )
        if source is None:
            return None

        topic_signals = (
            await self._ecosystem_repository.load_latest_signals()
            if self._ecosystem_repository is not None
            else ()
        )
        # Everything above is copied into immutable DTOs. Release the read
        # transaction before CPU-heavy analysis and any provider wait.
        await self._session.rollback()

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
            preferred_cohort=preferred_cohort,
        )
        if self._ecosystem_repository is not None:
            analysis = combine_ecosystem_with_jd_analysis(
                analysis,
                topic_signals=topic_signals,
                role_field=source.role_field,
                previous_items=source.previous_items,
                jd_confirmation_items=_ecosystem_jd_confirmation_items(
                    analysis,
                    source=source,
                    baseline_start=baseline_start,
                    baseline_end=baseline_end,
                    current_start=current_start,
                    current_end=current_end,
                    config=config,
                ),
            )
            if (
                self._settings is not None
                and self._settings.ecosystem_trend_semantic_review_enabled
            ):
                if self._ecosystem_reviewer is None:
                    raise JobEvolutionSemanticReviewUnavailableError(
                        "岗位能力演化的 LLM 语义审核不可用：审核器未配置"
                    )
                try:
                    review = await self._ecosystem_reviewer.review(
                        analysis,
                        repository=self._ecosystem_repository,
                        release_before_model=self._session.rollback,
                    )
                except asyncio.CancelledError:
                    raise
                except Exception as error:
                    logger.warning(
                        "Ecosystem semantic review unavailable for role_id={}: {}",
                        source.job_id,
                        type(error).__name__,
                    )
                    raise JobEvolutionSemanticReviewUnavailableError(
                        "岗位能力演化的 LLM 语义审核不可用，请稍后重试"
                    ) from error
                else:
                    analysis = review.analysis
        if not await self._repository.lock_job_for_analysis(
            job_id=source.job_id,
            expected_version=source.base_job_version,
        ):
            raise JobEvolutionAnalysisConflictError(
                "分析期间岗位版本已变化，请基于最新版本重试"
            )
        existing = await self._repository.get_run_for_analysis(
            source_ids=source_ids,
            base_job_version=source.base_job_version,
            analysis=analysis,
            config=config,
        )
        evolution_id = (
            existing.evolution_id
            if existing is not None
            else f"evol_{uuid4().hex[:24]}"
        )
        if existing is None:
            await self._repository.save_analysis(
                evolution_id=evolution_id,
                workspace_id=get_workspace_scope(self._session),
                source_ids=source_ids,
                base_job_version=source.base_job_version,
                min_confidence=min_confidence,
                analysis=analysis,
                config=config,
            )
        task = AnalyzeTask(
            evolution_id=evolution_id,
            ready=analysis.diagnostics.ready,
            task_id=evolution_id,
            status="succeeded",
        )
        if not self._should_supplement(
            source=source,
            source_ids=source_ids,
            ready=analysis.diagnostics.ready,
            allow_web_supplement=allow_web_supplement,
        ):
            return task
        workspace_id = get_workspace_scope(self._session)
        target_cohort = _target_extraction_cohort(self._settings)
        dedupe_key = _supplement_dedupe_key(
            workspace_id=workspace_id,
            job_id=job_id,
            profile_hash=analysis.profile_hash,
            baseline_start=baseline_start,
            baseline_end=baseline_end,
            current_start=current_start,
            current_end=current_end,
            min_confidence=min_confidence,
            target_cohort=target_cohort.to_dict(),
        )
        supplement = await self._repository.enqueue_supplement(
            workspace_id=workspace_id,
            source_evolution_id=evolution_id,
            job_id=source.job_id,
            job_name=source.job_name,
            role_field=source.role_field,
            role_level=source.role_level,
            baseline_start=baseline_start,
            baseline_end=baseline_end,
            current_start=current_start,
            current_end=current_end,
            min_confidence=min_confidence,
            target_cohort=target_cohort,
            dedupe_key=dedupe_key,
            trigger_reason_codes=analysis.diagnostics.reason_codes,
            trigger_diagnostics=analysis.diagnostics.to_dict(),
            now=datetime.now(UTC),
        )
        return AnalyzeTask(
            evolution_id=evolution_id,
            ready=False,
            task_id=supplement.supplement_run_id,
            status=_task_status(supplement.status),
            supplement_run_id=supplement.supplement_run_id,
        )

    def _should_supplement(
        self,
        *,
        source: CapabilityAnalysisInput,
        source_ids: list[str],
        ready: bool,
        allow_web_supplement: bool,
    ) -> bool:
        settings = self._settings
        return bool(
            allow_web_supplement
            and not ready
            and source.is_leaf_role
            and not source_ids
            and settings is not None
            and settings.role_capability_web_supplement_enabled
            and settings.agent_websearch_enabled
            and settings.agent_websearch_provider != "offline"
        )

    async def get_latest(self, *, job_id: str) -> CapabilityRunRecord | None:
        return await self._repository.get_latest_run(job_id)

    async def get_supplement(
        self,
        *,
        job_id: str,
        supplement_run_id: str,
    ) -> CapabilitySupplementRecord | None:
        return await self._repository.get_supplement(
            job_id=job_id,
            supplement_run_id=supplement_run_id,
        )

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


def _ecosystem_jd_confirmation_items(
    analysis: CapabilityProfileAnalysis,
    *,
    source: CapabilityAnalysisInput,
    baseline_start: datetime,
    baseline_end: datetime,
    current_start: datetime,
    current_end: datetime,
    config: CapabilityEvolutionConfig,
) -> tuple[ProfileItemCandidate, ...]:
    """Preserve real current-window JD evidence without claiming a comparison.

    A role with no baseline cannot support JD-derived trend publication, but its
    evidence-backed current skills remain valid confirmation for an independent
    ecosystem trend. Pin only one actual current extraction cohort so normal
    confidence, deduplication, provenance and workspace safeguards still apply.
    """
    if analysis.diagnostics.selected_cohort is not None:
        return analysis.items

    cohort_hashes: dict[ExtractionCohort, set[str]] = {}
    for observation in source.observations:
        if (
            observation.published_at is None
            or not current_start <= observation.published_at <= current_end
            or observation.role_confidence < config.minimum_role_confidence
            or observation.cohort is None
            or (
                observation.role_id != source.job_id
                and observation.parent_role_id != source.job_id
            )
        ):
            continue
        cohort_hashes.setdefault(observation.cohort, set()).add(
            observation.content_hash
        )

    if not cohort_hashes:
        return analysis.items

    cohort = min(
        cohort_hashes,
        key=lambda value: (-len(cohort_hashes[value]), value.key),
    )
    confirmation = analyze_role_capabilities(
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
        preferred_cohort=cohort,
    )
    return confirmation.items


def _datetime_window(value: TimeWindow) -> tuple[datetime, datetime]:
    return (
        datetime.combine(value.start, time.min, tzinfo=UTC),
        datetime.combine(value.end, time.max, tzinfo=UTC),
    )


def _supplement_dedupe_key(**values: object) -> str:
    encoded = json.dumps(
        {"policy": "role-capability-web-supplement/1.3", **values},
        default=str,
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
    ).encode("utf-8")
    return sha256(encoded).hexdigest()


def _target_extraction_cohort(settings: Settings | None) -> ExtractionCohort:
    if settings is None:
        raise RuntimeError("岗位能力补齐缺少 LLM 配置，无法固定目标 cohort")
    return ExtractionCohort(
        model_name=settings.llm_profile("job_extraction").model,
        prompt_version=PROMPT_VERSION,
        schema_version=SCHEMA_VERSION,
        normalizer_version=NORMALIZER_VERSION,
    )


def _task_status(value: str) -> str:
    if value in {"pending", "running", "waiting_imports"}:
        return "pending"
    if value == "succeeded":
        return "succeeded"
    return "failed"


__all__ = ["AnalyzeTask", "JobEvolutionService"]
