from __future__ import annotations

import asyncio
from dataclasses import replace
from unittest.mock import AsyncMock, MagicMock

import pytest

from artifex.models.skill import Skill
from artifex.ontology.skill import normalize_ontology_name
from artifex.ontology.skill_resolution_service import (
    SkillResolutionService,
    StaleSkillResolutionPlanError,
)
from artifex.ontology.skill_resolver import (
    JointOpenWorldSkillResolver,
    SkillObservation,
    SkillPairReview,
    SkillProfile,
    SkillRelation,
    skill_pair_review_fingerprint,
)
from artifex.ontology.skill_service import MergeSkillsResult
from artifex.storage.postgres.skill_resolution import SkillResolutionRepository


def make_skill(
    skill_id: str,
    name: str,
    *,
    status: str = "draft",
) -> Skill:
    return Skill(
        skill_id=skill_id,
        name=name,
        normalized_name=normalize_ontology_name(name),
        category="science_engineering",
        status=status,
    )


def make_profile(skill_id: str, name: str) -> SkillProfile:
    return SkillProfile(
        skill_id=skill_id,
        name=name,
        normalized_name=normalize_ontology_name(name),
        category="science_engineering",
        status="draft",
    )


def test_repository_loads_one_observation_with_all_evidence_ids() -> None:
    session = MagicMock()
    skill_result = MagicMock()
    skill_result.all.return_value = [make_skill("skill_excel", "Excel")]
    session.scalars = AsyncMock(return_value=skill_result)
    rows = MagicMock()
    rows.all.return_value = [
        (
            "jobvs_skill_excel",
            "skill_excel",
            "jobv_001",
            "software_engineering",
            "数据工程师",
            "ev_001",
        ),
        (
            "jobvs_skill_excel",
            "skill_excel",
            "jobv_001",
            "software_engineering",
            "数据工程师",
            "ev_002",
        ),
    ]
    alias_rows = MagicMock()
    alias_rows.all.return_value = []
    session.execute = AsyncMock(side_effect=[alias_rows, rows])

    profiles = asyncio.run(SkillResolutionRepository(session).load_profiles())

    assert len(profiles) == 1
    assert len(profiles[0].observations) == 1
    observation = profiles[0].observations[0]
    assert observation.job_version_id == "jobv_001"
    assert observation.evidence_ids == {"ev_001", "ev_002"}
    query = session.execute.await_args_list[-1].args[0]
    assert "job_versions.version = jobs.current_version" in str(query)
    assert "jobs.status IN" in str(query)
    assert "job_versions.review_status IN" in str(query)


def test_repository_returns_early_for_empty_explicit_skill_ids() -> None:
    session = MagicMock()
    session.scalars = AsyncMock()
    session.execute = AsyncMock()

    profiles = asyncio.run(
        SkillResolutionRepository(session).load_profiles(skill_ids=[])
    )

    assert profiles == ()
    session.scalars.assert_not_awaited()
    session.execute.assert_not_awaited()


def test_repository_finds_skills_touched_by_import_tasks() -> None:
    session = MagicMock()
    result = MagicMock()
    result.all.return_value = ["skill_excel", "skill_python"]
    session.scalars = AsyncMock(return_value=result)

    skill_ids = asyncio.run(
        SkillResolutionRepository(session).skill_ids_for_import_tasks(
            ["task_2", "task_1", "task_1"]
        )
    )

    assert skill_ids == {"skill_excel", "skill_python"}
    statement = session.scalars.await_args.args[0]
    compiled = str(statement)
    assert "job_version_skills" in compiled
    assert "job_version_sources" in compiled
    assert "import_task_items" in compiled
    assert "import_task_items.task_id IN" in compiled
    assert "DISTINCT" in compiled


def test_repository_returns_no_task_skills_without_querying() -> None:
    session = MagicMock()
    session.scalars = AsyncMock()

    skill_ids = asyncio.run(
        SkillResolutionRepository(session).skill_ids_for_import_tasks([])
    )

    assert skill_ids == frozenset()
    session.scalars.assert_not_awaited()


def test_repository_uses_nonblocking_cross_process_run_lock() -> None:
    session = MagicMock()
    session.scalar = AsyncMock(return_value=True)

    acquired = asyncio.run(SkillResolutionRepository(session).try_lock_run())

    assert acquired is True
    statement = session.scalar.await_args.args[0]
    assert "pg_try_advisory_xact_lock" in str(statement)
    assert "skill-resolution-run" in str(statement)


class FakeResolutionRepository:
    def __init__(
        self,
        profiles: tuple[SkillProfile, ...],
        events: list[str] | None = None,
    ) -> None:
        self.profiles = profiles
        self.requested_ids: list[str] | None = None
        self.events = events

    async def load_profiles(self, skill_ids=None):
        if self.events is not None:
            self.events.append("load_profiles")
        self.requested_ids = list(skill_ids) if skill_ids is not None else None
        return self.profiles


class FakeLockingSkillRepository:
    def __init__(self, events: list[str] | None = None) -> None:
        self.locked_ids: list[str] | None = None
        self.events = events

    async def lock_merge_candidates(self, skill_ids):
        if self.events is not None:
            self.events.append("lock_merge_candidates")
        self.locked_ids = list(skill_ids)
        return ()


class FakeSkillService:
    def __init__(self) -> None:
        self.command = None
        self.resolution_run_lock_held = False

    async def merge_skills(
        self,
        command,
        *,
        resolution_run_lock_held=False,
    ):
        self.command = command
        self.resolution_run_lock_held = resolution_run_lock_held
        return MergeSkillsResult(
            target_skill_id=command.target_skill_id,
            merged_skill_ids=command.merged_skill_ids,
            status="succeeded",
            migrated_alias_count=len(command.merged_skill_ids),
            migrated_relation_count=0,
            migrated_evidence_count=0,
            collapsed_relation_count=0,
        )


def test_service_revalidates_cluster_before_delegating_atomic_merge() -> None:
    profiles = (
        make_profile("skill_excel", "Excel"),
        make_profile("skill_microsoft_excel", "Microsoft Excel"),
    )
    resolver = JointOpenWorldSkillResolver()
    cluster = resolver.resolve(profiles).clusters[0]
    events: list[str] = []
    repository = FakeResolutionRepository(profiles, events)
    locking_repository = FakeLockingSkillRepository(events)
    skill_service = FakeSkillService()

    result = asyncio.run(
        SkillResolutionService(
            repository,
            locking_repository,
            skill_service,
            resolver,
        ).revalidate_and_merge(cluster)
    )

    assert repository.requested_ids == ["skill_excel", "skill_microsoft_excel"]
    assert locking_repository.locked_ids == [
        "skill_excel",
        "skill_microsoft_excel",
    ]
    assert events[:2] == ["lock_merge_candidates", "load_profiles"]
    assert result.cluster == cluster
    assert skill_service.command.target_skill_id == "skill_excel"
    assert skill_service.command.merged_skill_ids == ["skill_microsoft_excel"]
    assert skill_service.resolution_run_lock_held is True
    assert "joint_open_world_repair:auto_exact" in skill_service.command.reason


def test_service_rejects_cluster_when_current_context_no_longer_matches() -> None:
    initial_profiles = (
        make_profile("skill_excel", "Excel"),
        make_profile("skill_microsoft_excel", "Microsoft Excel"),
    )
    resolver = JointOpenWorldSkillResolver()
    cluster = resolver.resolve(initial_profiles).clusters[0]
    stale_profiles = (initial_profiles[0],)
    skill_service = FakeSkillService()

    with pytest.raises(StaleSkillResolutionPlanError, match="技能集合已变化"):
        asyncio.run(
            SkillResolutionService(
                FakeResolutionRepository(stale_profiles),
                FakeLockingSkillRepository(),
                skill_service,
                resolver,
            ).revalidate_and_merge(cluster)
        )

    assert skill_service.command is None


def _llm_review_for(
    profiles: tuple[SkillProfile, ...],
    resolver: JointOpenWorldSkillResolver,
) -> SkillPairReview:
    plan = resolver.resolve(profiles)
    decision = plan.decisions[0]
    return SkillPairReview(
        left_skill_id=decision.left_skill_id,
        right_skill_id=decision.right_skill_id,
        input_fingerprint=skill_pair_review_fingerprint(
            profiles[0],
            profiles[1],
            decision,
        ),
        reported_relation=SkillRelation.EXACT,
        relation=SkillRelation.EXACT,
        confidence=0.98,
        reason_code="same_entity_alias",
        rationale="名称在给定语境中可互换",
        model_name="test-model",
        prompt_version="1.0.0",
    )


def test_service_replays_llm_review_without_calling_llm_inside_transaction() -> None:
    profiles = (
        make_profile("skill_communication", "沟通"),
        make_profile("skill_communication_ability", "沟通能力"),
    )
    resolver = JointOpenWorldSkillResolver()
    review = _llm_review_for(profiles, resolver)
    plan = resolver.apply_reviews(
        profiles,
        resolver.resolve(profiles),
        [review],
    )
    skill_service = FakeSkillService()

    result = asyncio.run(
        SkillResolutionService(
            FakeResolutionRepository(profiles),
            FakeLockingSkillRepository(),
            skill_service,
            resolver,
        ).revalidate_and_merge(plan.clusters[0], reviews=(review,))
    )

    assert result.cluster.member_skill_ids == {
        "skill_communication",
        "skill_communication_ability",
    }
    assert "llm_review" in skill_service.command.reason


def test_service_rejects_llm_review_when_observation_fingerprint_changed() -> None:
    profiles = (
        make_profile("skill_communication", "沟通"),
        make_profile("skill_communication_ability", "沟通能力"),
    )
    resolver = JointOpenWorldSkillResolver()
    review = _llm_review_for(profiles, resolver)
    reviewed_plan = resolver.apply_reviews(
        profiles,
        resolver.resolve(profiles),
        [review],
    )
    stale_profiles = (
        replace(
            profiles[0],
            observations=(
                SkillObservation(
                    job_version_id="jobv_new",
                    field_name="sales",
                    title="销售经理",
                ),
            ),
        ),
        profiles[1],
    )
    skill_service = FakeSkillService()

    with pytest.raises(StaleSkillResolutionPlanError, match="LLM 复核上下文已变化"):
        asyncio.run(
            SkillResolutionService(
                FakeResolutionRepository(stale_profiles),
                FakeLockingSkillRepository(),
                skill_service,
                resolver,
            ).revalidate_and_merge(reviewed_plan.clusters[0], reviews=(review,))
        )

    assert skill_service.command is None
