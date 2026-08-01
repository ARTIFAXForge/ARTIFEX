from __future__ import annotations

import asyncio
from collections.abc import Sequence
from dataclasses import asdict, dataclass

from sqlalchemy.ext.asyncio import AsyncSession

from artifex.ontology.skill_resolution_service import (
    SkillResolutionService,
    StaleSkillResolutionPlanError,
)
from artifex.ontology.skill_resolver import (
    JointOpenWorldSkillResolver,
    MergeCluster,
    SkillResolutionPlan,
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
from artifex.storage.postgres.skill_resolution import SkillResolutionRepository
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
) -> SkillResolutionPlan:
    async with session_factory() as session:
        profiles = await SkillResolutionRepository(session).load_profiles()
    return await asyncio.to_thread(resolver.resolve, profiles)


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
) -> tuple[ClusterExecutionOutcome, ...]:
    """Run each cluster in the same short transaction shape used by apply."""
    outcomes: list[ClusterExecutionOutcome] = []
    for cluster in clusters:
        async with session_factory() as session:
            service = _resolution_service(session, resolver)
            try:
                applied = await service.revalidate_and_merge(cluster)
                if apply:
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
) -> SkillResolutionRunResult:
    plan = await build_plan(session_factory, resolver)
    outcomes = await execute_plan(
        session_factory,
        resolver,
        plan.clusters,
        apply=apply,
    )
    return SkillResolutionRunResult(plan=plan, outcomes=outcomes)


async def execute_resolution_run_with_lock(
    session_factory: AsyncSessionFactory,
    resolver: JointOpenWorldSkillResolver,
    *,
    apply: bool,
) -> SkillResolutionRunResult:
    async with session_factory() as lock_session:
        repository = SkillResolutionRepository(lock_session)
        if not await repository.try_lock_run():
            await lock_session.rollback()
            raise SkillResolutionRunInProgressError(
                "另一个技能解析任务正在运行"
            )
        try:
            return await execute_resolution_run(
                session_factory,
                resolver,
                apply=apply,
            )
        finally:
            await lock_session.rollback()


__all__ = [
    "ClusterExecutionOutcome",
    "SkillResolutionRunInProgressError",
    "SkillResolutionRunResult",
    "build_plan",
    "execute_plan",
    "execute_resolution_run",
    "execute_resolution_run_with_lock",
]
