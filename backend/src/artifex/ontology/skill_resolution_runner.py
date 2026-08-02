from __future__ import annotations

import asyncio
from collections.abc import Sequence
from dataclasses import asdict, dataclass, replace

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
) -> SkillResolutionPlan:
    async with session_factory() as session:
        profiles = await SkillResolutionRepository(session).load_profiles()
    base_plan = await asyncio.to_thread(resolver.resolve, profiles)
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
    """Run each cluster in the same short transaction shape used by apply."""
    outcomes: list[ClusterExecutionOutcome] = []
    for cluster in clusters:
        if run_lease is not None:
            await run_lease.assert_owned()
        async with session_factory() as session:
            service = _resolution_service(session, resolver)
            try:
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
                if apply:
                    if run_lease is not None:
                        await run_lease.assert_owned()
                    await session.commit()
                    status = "applied"
                else:
                    await session.rollback()
                    status = "validated"
                outcomes.append(
                    ClusterExecutionOutcome(
                        status=status,
                        planned_cluster=cluster,
                        actual_cluster=applied.cluster,
                        merge_result=asdict(applied.merge_result),
                    )
                )
            except SkillResolutionRunLockLostError:
                await session.rollback()
                raise
            except Exception as error:
                await session.rollback()
                fatal = not isinstance(error, _RECOVERABLE_CLUSTER_ERRORS)
                outcomes.append(
                    ClusterExecutionOutcome(
                        status="failed",
                        planned_cluster=cluster,
                        error_type=type(error).__name__,
                        error_message=str(error),
                        fatal=fatal,
                    )
                )
                if fatal:
                    break
    return tuple(outcomes)


async def execute_resolution_run(
    session_factory: AsyncSessionFactory,
    resolver: JointOpenWorldSkillResolver,
    *,
    apply: bool,
    reviewer: SkillAbstainReviewer | None = None,
    run_lease: SkillResolutionRunLease | None = None,
) -> SkillResolutionRunResult:
    plan = await build_plan(session_factory, resolver, reviewer)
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
