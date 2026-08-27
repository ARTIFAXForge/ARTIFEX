from __future__ import annotations

from itertools import combinations

from dataclasses import dataclass

from artifex.ontology.skill_resolver import (
    InvalidSkillPairReviewError,
    JointOpenWorldSkillResolver,
    MergeCluster,
    SkillPairReview,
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
        *,
        reviews: tuple[SkillPairReview, ...] = (),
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

        semantic_candidate_pairs: tuple[tuple[str, str], ...] = ()
        if "semantic_recall" in planned_cluster.rules:
            semantic_candidate_pairs = tuple(
                combinations(sorted(planned_cluster.member_skill_ids), 2)
            )
        current_plan = self._resolver.resolve(
            profiles,
            semantic_candidate_pairs=semantic_candidate_pairs,
        )
        if reviews:
            try:
                current_plan = self._resolver.apply_reviews(
                    profiles,
                    current_plan,
                    reviews,
                )
            except InvalidSkillPairReviewError as error:
                raise StaleSkillResolutionPlanError(
                    "LLM 复核上下文已变化，拒绝应用过期的自动合并计划"
                ) from error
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

        merge_mode = "llm_reviewed_exact" if reviews else "auto_exact"
        reason = (
            f"joint_open_world_repair:{merge_mode};"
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
