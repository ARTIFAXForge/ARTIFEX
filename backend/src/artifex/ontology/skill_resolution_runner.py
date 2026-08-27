from __future__ import annotations

import asyncio
from collections.abc import Sequence
from dataclasses import asdict, dataclass, replace
from typing import Literal

from loguru import logger

from sqlalchemy.ext.asyncio import AsyncSession

from artifex.ontology.skill_resolution_service import (
    SkillResolutionService,
    StaleSkillResolutionPlanError,
)
from artifex.ontology.skill_abstain_reviewer import SkillAbstainReviewer
from artifex.ontology.skill_resolver import (
    JointOpenWorldSkillResolver,
    MergeCluster,
    SkillPairReview,
    SkillProfile,
    SkillResolutionPlan,
    is_llm_review_eligible,
    skill_pair_review_fingerprint,
)
from artifex.ontology.skill_service import (
    SkillConflictError,
    SkillMergeConflictError,
    SkillNotFoundError,
    SkillService,
    SkillValidationError,
)
from artifex.storage.postgres import AsyncSessionFactory
from artifex.storage.postgres.audit import AuditLogRepository
from artifex.storage.postgres.outbox import OutboxRepository
from artifex.storage.postgres.skill_resolution import (
    SkillResolutionRepository,
    SkillResolutionRunLease,
    SkillResolutionRunLock,
    SkillResolutionRunLockLostError,
)
from artifex.storage.postgres.skill_pair_reviews import (
    SkillPairReviewRepository,
)
from artifex.storage.postgres.workspace_scope import get_workspace_scope
from artifex.ontology.skill_semantic_candidates import SkillSemanticCandidateProvider
from artifex.storage.qdrant.catalog import CatalogSemanticUnavailable
from artifex.storage.postgres.skills import SkillRepository


class SkillResolutionRunInProgressError(RuntimeError):
    pass


@dataclass(frozen=True, slots=True)
class ClusterExecutionOutcome:
    status: str
    planned_cluster: MergeCluster
    actual_cluster: MergeCluster | None = None
    merge_result: dict[str, int | str | list[str]] | None = None
    error_type: str | None = None
    error_message: str | None = None
    fatal: bool = False


@dataclass(frozen=True, slots=True)
class SkillResolutionRunResult:
    plan: SkillResolutionPlan
    outcomes: tuple[ClusterExecutionOutcome, ...]

    @property
    def failed_count(self) -> int:
        return sum(outcome.status == "failed" for outcome in self.outcomes)

    @property
    def fatal_failure(self) -> bool:
        return any(outcome.fatal for outcome in self.outcomes)


_RECOVERABLE_CLUSTER_ERRORS = (
    SkillConflictError,
    SkillMergeConflictError,
    SkillNotFoundError,
    SkillValidationError,
    StaleSkillResolutionPlanError,
)


async def build_plan(
    session_factory: AsyncSessionFactory,
    resolver: JointOpenWorldSkillResolver,
    reviewer: SkillAbstainReviewer | None = None,
    *,
    task_ids: Sequence[str] | None = None,
    semantic_candidate_provider: SkillSemanticCandidateProvider | None = None,
    semantic_mode: Literal["off", "shadow", "candidate"] = "off",
) -> SkillResolutionPlan:
    async with session_factory() as session:
        repository = SkillResolutionRepository(session)
        profiles = await repository.load_profiles()
        focus_skill_ids = (
            None
            if task_ids is None
            else await repository.skill_ids_for_import_tasks(task_ids)
        )
        workspace_id = (
            get_workspace_scope(session)
            if semantic_candidate_provider is not None and semantic_mode != "off"
            else None
        )
    if focus_skill_ids is not None:
        active_skill_ids = {profile.skill_id for profile in profiles}
        focus_skill_ids = frozenset(focus_skill_ids & active_skill_ids)
    semantic_pairs: tuple[tuple[str, str], ...] = ()
    if semantic_candidate_provider is not None and semantic_mode != "off":
        if workspace_id is None:  # pragma: no cover - guarded above
            raise RuntimeError("semantic Skill resolution requires Workspace scope")
        try:
            recalled = await semantic_candidate_provider.candidates(
                profiles,
                workspace_id=workspace_id,
                focus_skill_ids=focus_skill_ids,
            )
        except CatalogSemanticUnavailable as error:
            logger.warning(
                "Skill semantic recall unavailable; using lexical candidates: {}",
                type(error).__name__,
            )
        else:
            logger.info(
                "Skill semantic recall: mode={} focus={} candidate_pairs={}",
                semantic_mode,
                len(focus_skill_ids or ()),
                len(recalled),
            )
            if semantic_mode == "candidate":
                semantic_pairs = recalled
    resolve_options: dict[str, object] = {"focus_skill_ids": focus_skill_ids}
    if semantic_pairs:
        resolve_options["semantic_candidate_pairs"] = semantic_pairs
    base_plan = await asyncio.to_thread(
        resolver.resolve,
        profiles,
        **resolve_options,
    )
    if reviewer is None:
        return base_plan
    if not reviewer.enabled:
        outcome = await reviewer.review(profiles, base_plan)
        return replace(
            base_plan,
            metrics=replace(
                base_plan.metrics,
                llm_eligible_pair_count=outcome.eligible_pair_count,
            ),
        )

    input_fingerprints = _eligible_review_fingerprints(profiles, base_plan)
    async with session_factory() as session:
        cached_reviews = await SkillPairReviewRepository(session).load(
            input_fingerprints,
            policy_fingerprint=reviewer.policy_fingerprint,
        )

    outcome = await reviewer.review(
        profiles,
        base_plan,
        cached_reviews=cached_reviews,
    )
    effective_reviews = (*cached_reviews, *outcome.reviews)
    reviewed_plan = await asyncio.to_thread(
        resolver.apply_reviews,
        profiles,
        base_plan,
        effective_reviews,
    )
    if outcome.reviews:
        async with session_factory() as session:
            repository = SkillPairReviewRepository(session)
            try:
                await repository.save(
                    outcome.reviews,
                    policy_fingerprint=reviewer.policy_fingerprint,
                )
                await session.commit()
            except BaseException:
                await session.rollback()
                raise
    return replace(
        reviewed_plan,
        metrics=replace(
            reviewed_plan.metrics,
            llm_calls=outcome.llm_calls,
            llm_eligible_pair_count=outcome.eligible_pair_count,
            llm_cached_pair_count=outcome.cached_pair_count,
            llm_selected_pair_count=outcome.selected_pair_count,
            llm_budget_skipped_pair_count=outcome.budget_skipped_pair_count,
            llm_reviewed_pair_count=len(outcome.reviews),
            llm_promoted_exact_pair_count=sum(
                review.relation.value == "EXACT"
                for review in effective_reviews
            ),
            llm_batch_count=outcome.batch_count,
            llm_failed_batch_count=outcome.failed_batch_count,
            llm_input_tokens=outcome.input_tokens,
            llm_output_tokens=outcome.output_tokens,
        ),
    )


def _eligible_review_fingerprints(
    profiles: Sequence[SkillProfile],
    plan: SkillResolutionPlan,
) -> tuple[str, ...]:
    profile_by_id = {profile.skill_id: profile for profile in profiles}
    return tuple(
        sorted(
            skill_pair_review_fingerprint(
                profile_by_id[decision.left_skill_id],
                profile_by_id[decision.right_skill_id],
                decision,
            )
            for decision in plan.decisions
            if is_llm_review_eligible(decision)
        )
    )


def _resolution_service(
    session: AsyncSession,
    resolver: JointOpenWorldSkillResolver,
) -> SkillResolutionService:
    skill_repository = SkillRepository(session)
    return SkillResolutionService(
        SkillResolutionRepository(session),
        skill_repository,
        SkillService(
            skill_repository,
            AuditLogRepository(session),
            OutboxRepository(session),
        ),
        resolver,
    )


async def execute_plan(
    session_factory: AsyncSessionFactory,
    resolver: JointOpenWorldSkillResolver,
    clusters: Sequence[MergeCluster],
    *,
    apply: bool,
    reviews: Sequence[SkillPairReview] = (),
    run_lease: SkillResolutionRunLease | None = None,
) -> tuple[ClusterExecutionOutcome, ...]:
    """Revalidate every cluster, then commit the complete plan once."""
    if not clusters:
        return ()
    outcomes: list[ClusterExecutionOutcome] = []
    current_cluster = clusters[0]
    async with session_factory() as session:
        service = _resolution_service(session, resolver)
        try:
            for cluster in clusters:
                current_cluster = cluster
                if run_lease is not None:
                    await run_lease.assert_owned()
                cluster_reviews = tuple(
                    review
                    for review in reviews
                    if {
                        review.left_skill_id,
                        review.right_skill_id,
                    }.issubset(cluster.member_skill_ids)
                )
                applied = await service.revalidate_and_merge(
                    cluster,
                    reviews=cluster_reviews,
                )
                outcomes.append(
                    ClusterExecutionOutcome(
                        status="applied" if apply else "validated",
                        planned_cluster=cluster,
                        actual_cluster=applied.cluster,
                        merge_result=asdict(applied.merge_result),
                    )
                )
            if apply:
                if run_lease is not None:
                    await run_lease.assert_owned()
                await session.commit()
            else:
                await session.rollback()
            return tuple(outcomes)
        except SkillResolutionRunLockLostError:
            await session.rollback()
            raise
        except Exception as error:
            await session.rollback()
            fatal = not isinstance(error, _RECOVERABLE_CLUSTER_ERRORS)
            return (
                ClusterExecutionOutcome(
                    status="failed",
                    planned_cluster=current_cluster,
                    error_type=type(error).__name__,
                    error_message=str(error),
                    fatal=fatal,
                ),
            )


async def execute_resolution_run(
    session_factory: AsyncSessionFactory,
    resolver: JointOpenWorldSkillResolver,
    *,
    apply: bool,
    reviewer: SkillAbstainReviewer | None = None,
    run_lease: SkillResolutionRunLease | None = None,
    task_ids: Sequence[str] | None = None,
    semantic_candidate_provider: SkillSemanticCandidateProvider | None = None,
    semantic_mode: Literal["off", "shadow", "candidate"] = "off",
) -> SkillResolutionRunResult:
    plan = await build_plan(
        session_factory,
        resolver,
        reviewer,
        task_ids=task_ids,
        semantic_candidate_provider=semantic_candidate_provider,
        semantic_mode=semantic_mode,
    )
    if (
        plan.metrics.llm_failed_batch_count
        or plan.metrics.llm_budget_skipped_pair_count
    ):
        return SkillResolutionRunResult(plan=plan, outcomes=())
    outcomes = await execute_plan(
        session_factory,
        resolver,
        plan.clusters,
        apply=apply,
        reviews=plan.reviews,
        run_lease=run_lease,
    )
    return SkillResolutionRunResult(plan=plan, outcomes=outcomes)


async def execute_resolution_run_with_lock(
    session_factory: AsyncSessionFactory,
    resolver: JointOpenWorldSkillResolver,
    run_lock: SkillResolutionRunLock,
    *,
    apply: bool,
    reviewer: SkillAbstainReviewer | None = None,
    task_ids: Sequence[str] | None = None,
    semantic_candidate_provider: SkillSemanticCandidateProvider | None = None,
    semantic_mode: Literal["off", "shadow", "candidate"] = "off",
) -> SkillResolutionRunResult:
    async with run_lock.try_acquire() as lease:
        if lease is None:
            raise SkillResolutionRunInProgressError(
                "另一个技能解析任务正在运行"
            )
        return await execute_resolution_run(
            session_factory,
            resolver,
            apply=apply,
            reviewer=reviewer,
            run_lease=lease,
            task_ids=task_ids,
            semantic_candidate_provider=semantic_candidate_provider,
            semantic_mode=semantic_mode,
        )


__all__ = [
    "ClusterExecutionOutcome",
    "SkillResolutionRunInProgressError",
    "SkillResolutionRunResult",
    "build_plan",
    "execute_plan",
    "execute_resolution_run",
    "execute_resolution_run_with_lock",
]
