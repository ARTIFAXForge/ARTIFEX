from __future__ import annotations

import asyncio
from dataclasses import replace
from unittest.mock import AsyncMock, MagicMock

from artifex.ontology import skill_resolution_runner
from artifex.ontology.skill_abstain_reviewer import SkillAbstainReviewOutcome
from artifex.ontology.skill_resolver import (
    PairDecision,
    PairFeatures,
    ResolutionMetrics,
    SkillPairReview,
    SkillProfile,
    SkillRelation,
    SkillResolutionPlan,
    skill_pair_review_fingerprint,
)


class TrackingSessionFactory:
    def __init__(self) -> None:
        self.active = 0
        self.commit_count = 0
        self.rollback_count = 0

    def __call__(self):
        return self

    async def __aenter__(self):
        self.active += 1
        return self

    async def __aexit__(self, *_args):
        self.active -= 1

    async def commit(self):
        self.commit_count += 1

    async def rollback(self):
        self.rollback_count += 1


class FakeRepository:
    def __init__(self, _session) -> None:
        pass

    async def load_profiles(self):
        return ()


class FakePairReviewRepository:
    def __init__(self, _session) -> None:
        pass

    async def load(self, input_fingerprints, *, policy_fingerprint):
        assert input_fingerprints == ()
        assert policy_fingerprint == "policy-v1"
        return ()


def empty_plan() -> SkillResolutionPlan:
    return SkillResolutionPlan(
        clusters=(),
        decisions=(),
        metrics=ResolutionMetrics(
            skill_count=0,
            full_pair_count=0,
            candidate_pair_count=0,
            exact_pair_count=0,
            applied_edge_count=0,
            rejected_by_constraint=0,
            rejected_as_bridge=0,
            merged_cluster_count=0,
            merged_skill_count=0,
        ),
    )


def test_build_plan_closes_profile_session_before_llm_review(monkeypatch) -> None:
    sessions = TrackingSessionFactory()
    plan = empty_plan()
    resolver = MagicMock()
    resolver.resolve.return_value = plan
    resolver.apply_reviews.return_value = plan

    class Reviewer:
        enabled = True
        policy_fingerprint = "policy-v1"

        async def review(self, profiles, base_plan, cached_reviews=()):
            assert sessions.active == 0
            assert profiles == ()
            assert base_plan is plan
            assert cached_reviews == ()
            return SkillAbstainReviewOutcome(
                reviews=(),
                eligible_pair_count=3,
                batch_count=0,
                failed_batch_count=0,
                llm_calls=0,
                input_tokens=0,
                output_tokens=0,
                selected_pair_count=2,
                budget_skipped_pair_count=1,
                cached_pair_count=0,
            )

    monkeypatch.setattr(
        skill_resolution_runner,
        "SkillResolutionRepository",
        FakeRepository,
    )
    monkeypatch.setattr(
        skill_resolution_runner,
        "SkillPairReviewRepository",
        FakePairReviewRepository,
    )

    result = asyncio.run(
        skill_resolution_runner.build_plan(
            sessions,  # type: ignore[arg-type]
            resolver,
            Reviewer(),  # type: ignore[arg-type]
        )
    )

    assert result.metrics.llm_eligible_pair_count == 3
    assert result.metrics.llm_cached_pair_count == 0
    assert result.metrics.llm_selected_pair_count == 2
    assert result.metrics.llm_budget_skipped_pair_count == 1
    assert result.metrics.llm_reviewed_pair_count == 0
    assert sessions.active == 0


def test_build_plan_resolves_only_active_skills_touched_by_tasks(
    monkeypatch,
) -> None:
    sessions = TrackingSessionFactory()
    profiles = (
        SkillProfile(
            skill_id="skill_focus",
            name="Excel",
            normalized_name="excel",
            category="digital_tools",
            status="draft",
        ),
        SkillProfile(
            skill_id="skill_old",
            name="Microsoft Excel",
            normalized_name="microsoft excel",
            category="digital_tools",
            status="published",
        ),
    )

    class TaskScopedRepository:
        def __init__(self, _session) -> None:
            pass

        async def load_profiles(self):
            return profiles

        async def skill_ids_for_import_tasks(self, task_ids):
            assert task_ids == ("task_2", "task_1")
            return frozenset({"skill_focus", "skill_archived"})

    resolver = MagicMock()
    resolver.resolve.return_value = empty_plan()
    monkeypatch.setattr(
        skill_resolution_runner,
        "SkillResolutionRepository",
        TaskScopedRepository,
    )

    asyncio.run(
        skill_resolution_runner.build_plan(
            sessions,  # type: ignore[arg-type]
            resolver,
            task_ids=("task_2", "task_1"),
        )
    )

    resolver.resolve.assert_called_once_with(
        profiles,
        focus_skill_ids=frozenset({"skill_focus"}),
    )
    assert sessions.active == 0


def test_build_plan_replays_cache_and_persists_only_new_reviews(
    monkeypatch,
) -> None:
    sessions = TrackingSessionFactory()
    profiles = tuple(
        SkillProfile(
            skill_id=f"skill_{name}",
            name=name,
            normalized_name=name.lower(),
            category="science_engineering",
            status="draft",
        )
        for name in ("Alpha", "Alfa", "Beta", "Béta")
    )

    def decision(left: str, right: str, score: float) -> PairDecision:
        return PairDecision(
            left_skill_id=left,
            right_skill_id=right,
            relation=SkillRelation.ABSTAIN,
            confidence=0.7,
            reason="wording_variant_without_context",
            features=PairFeatures(
                left_skill_id=left,
                right_skill_id=right,
                lexical_score=score,
                category_score=1.0,
                field_score=0.0,
                title_score=0.0,
                context_score=0.0,
                sense_score=0.0,
                left_sense_coverage=0.0,
                right_sense_coverage=0.0,
                score=score,
                rules=("test",),
                blockers=(),
                repeated_distinct_cooccurrence=0,
            ),
        )

    decisions = (
        decision("skill_Alpha", "skill_Alfa", 0.9),
        decision("skill_Beta", "skill_Béta", 0.8),
    )
    base_plan = replace(empty_plan(), decisions=decisions)
    profile_by_id = {profile.skill_id: profile for profile in profiles}

    def review_for(pair_decision: PairDecision, relation: SkillRelation):
        return SkillPairReview(
            left_skill_id=pair_decision.left_skill_id,
            right_skill_id=pair_decision.right_skill_id,
            input_fingerprint=skill_pair_review_fingerprint(
                profile_by_id[pair_decision.left_skill_id],
                profile_by_id[pair_decision.right_skill_id],
                pair_decision,
            ),
            reported_relation=relation,
            relation=relation,
            confidence=0.98,
            reason_code="same_entity_alias",
            rationale="test",
            model_name="review-model",
            prompt_version="1.0.0",
            policy_fingerprint="policy-v1",
        )

    cached_review = review_for(decisions[0], SkillRelation.RELATED)
    new_review = review_for(decisions[1], SkillRelation.EXACT)

    class ProfileRepository:
        def __init__(self, _session) -> None:
            pass

        async def load_profiles(self):
            return profiles

    class PairReviewRepository:
        saved: tuple[SkillPairReview, ...] = ()

        def __init__(self, _session) -> None:
            pass

        async def load(self, input_fingerprints, *, policy_fingerprint):
            assert set(input_fingerprints) == {
                cached_review.input_fingerprint,
                new_review.input_fingerprint,
            }
            assert policy_fingerprint == "policy-v1"
            return (cached_review,)

        async def save(self, reviews, *, policy_fingerprint):
            assert policy_fingerprint == "policy-v1"
            type(self).saved = tuple(reviews)

    resolver = MagicMock()
    resolver.resolve.return_value = base_plan
    resolver.apply_reviews.side_effect = lambda _profiles, _plan, reviews: replace(
        base_plan,
        reviews=tuple(reviews),
    )

    class Reviewer:
        enabled = True
        policy_fingerprint = "policy-v1"

        async def review(self, _profiles, _plan, cached_reviews=()):
            assert sessions.active == 0
            assert cached_reviews == (cached_review,)
            return SkillAbstainReviewOutcome(
                reviews=(new_review,),
                eligible_pair_count=2,
                cached_pair_count=1,
                selected_pair_count=1,
                budget_skipped_pair_count=0,
                batch_count=1,
                failed_batch_count=0,
                llm_calls=1,
                input_tokens=10,
                output_tokens=5,
            )

    monkeypatch.setattr(
        skill_resolution_runner,
        "SkillResolutionRepository",
        ProfileRepository,
    )
    monkeypatch.setattr(
        skill_resolution_runner,
        "SkillPairReviewRepository",
        PairReviewRepository,
    )

    result = asyncio.run(
        skill_resolution_runner.build_plan(
            sessions,  # type: ignore[arg-type]
            resolver,
            Reviewer(),  # type: ignore[arg-type]
        )
    )

    assert result.reviews == (cached_review, new_review)
    assert result.metrics.llm_cached_pair_count == 1
    assert result.metrics.llm_reviewed_pair_count == 1
    assert result.metrics.llm_promoted_exact_pair_count == 1
    assert PairReviewRepository.saved == (new_review,)
    assert sessions.commit_count == 1
    assert sessions.rollback_count == 0
    assert sessions.active == 0


def test_build_plan_reports_eligible_pairs_when_reviewer_is_disabled(
    monkeypatch,
) -> None:
    sessions = TrackingSessionFactory()
    plan = empty_plan()
    resolver = MagicMock()
    resolver.resolve.return_value = plan

    class Reviewer:
        enabled = False

        async def review(self, profiles, base_plan):
            assert sessions.active == 0
            assert profiles == ()
            assert base_plan is plan
            return SkillAbstainReviewOutcome(
                reviews=(),
                eligible_pair_count=3,
                cached_pair_count=0,
                selected_pair_count=0,
                budget_skipped_pair_count=0,
                batch_count=0,
                failed_batch_count=0,
                llm_calls=0,
                input_tokens=0,
                output_tokens=0,
            )

    class UnexpectedCacheRepository:
        def __init__(self, _session) -> None:
            raise AssertionError("disabled reviewer must not read the cache")

    monkeypatch.setattr(
        skill_resolution_runner,
        "SkillResolutionRepository",
        FakeRepository,
    )
    monkeypatch.setattr(
        skill_resolution_runner,
        "SkillPairReviewRepository",
        UnexpectedCacheRepository,
    )

    result = asyncio.run(
        skill_resolution_runner.build_plan(
            sessions,  # type: ignore[arg-type]
            resolver,
            Reviewer(),  # type: ignore[arg-type]
        )
    )

    assert result.metrics.llm_eligible_pair_count == 3
    assert result.metrics.llm_selected_pair_count == 0
    assert result.metrics.llm_budget_skipped_pair_count == 0
    assert sessions.active == 0


def test_resolution_run_does_not_write_before_llm_plan_is_complete(
    monkeypatch,
) -> None:
    sessions = TrackingSessionFactory()
    plan = replace(
        empty_plan(),
        metrics=replace(
            empty_plan().metrics,
            llm_failed_batch_count=1,
            llm_budget_skipped_pair_count=3,
        ),
    )
    build = AsyncMock(return_value=plan)
    execute = AsyncMock()
    monkeypatch.setattr(skill_resolution_runner, "build_plan", build)
    monkeypatch.setattr(skill_resolution_runner, "execute_plan", execute)

    result = asyncio.run(
        skill_resolution_runner.execute_resolution_run(
            sessions,  # type: ignore[arg-type]
            MagicMock(),
            apply=True,
            task_ids=("task_1",),
        )
    )

    assert result.plan is plan
    assert result.outcomes == ()
    execute.assert_not_awaited()
