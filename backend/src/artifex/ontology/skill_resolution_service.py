from __future__ import annotations

from dataclasses import dataclass

from artifex.ontology.skill_resolver import (
    JointOpenWorldSkillResolver,
    MergeCluster,
)
from artifex.ontology.skill_service import (
    MergeSkillsCommand,
    MergeSkillsResult,
    SkillService,
)
from artifex.storage.postgres.skill_resolution import SkillResolutionRepository
from artifex.storage.postgres.skills import SkillRepository


class StaleSkillResolutionPlanError(RuntimeError):
    pass


@dataclass(frozen=True, slots=True)
class AppliedSkillCluster:
    cluster: MergeCluster
    merge_result: MergeSkillsResult


class SkillResolutionService:
    """Revalidate one planned cluster and delegate its atomic persistence."""

    def __init__(
        self,
        repository: SkillResolutionRepository,
        skill_repository: SkillRepository,
        skill_service: SkillService,
        resolver: JointOpenWorldSkillResolver,
    ) -> None:
        self._repository = repository
        self._skill_repository = skill_repository
        self._skill_service = skill_service
        self._resolver = resolver

    async def revalidate_and_merge(
        self,
        planned_cluster: MergeCluster,
    ) -> AppliedSkillCluster:
        await self._skill_repository.lock_merge_candidates(
            sorted(planned_cluster.member_skill_ids)
        )
        profiles = await self._repository.load_profiles(
            sorted(planned_cluster.member_skill_ids)
        )
        if {profile.skill_id for profile in profiles} != set(
            planned_cluster.member_skill_ids
        ):
            raise StaleSkillResolutionPlanError(
                "技能集合已变化，拒绝应用过期的自动合并计划"
            )

        current_plan = self._resolver.resolve(profiles)
        current_cluster = next(
            (
                cluster
                for cluster in current_plan.clusters
                if cluster.member_skill_ids == planned_cluster.member_skill_ids
            ),
            None,
        )
        if current_cluster is None:
            raise StaleSkillResolutionPlanError(
                "当前上下文不再支持完整 EXACT 簇，拒绝自动合并"
            )
        if current_cluster.target_skill_id != planned_cluster.target_skill_id:
            raise StaleSkillResolutionPlanError(
                "规范技能目标已变化，拒绝应用过期的自动合并计划"
            )

        reason = (
            "joint_open_world_repair:auto_exact;"
            f"confidence={current_cluster.confidence:.4f};"
            f"rules={','.join(current_cluster.rules) or 'context'}"
        )
        result = await self._skill_service.merge_skills(
            MergeSkillsCommand(
                target_skill_id=current_cluster.target_skill_id,
                merged_skill_ids=list(current_cluster.source_skill_ids),
                reason=reason,
            ),
            resolution_run_lock_held=True,
        )
        return AppliedSkillCluster(cluster=current_cluster, merge_result=result)


__all__ = [
    "AppliedSkillCluster",
    "SkillResolutionService",
    "StaleSkillResolutionPlanError",
]
