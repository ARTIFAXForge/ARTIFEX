from __future__ import annotations

import asyncio
from dataclasses import replace
from decimal import Decimal, ROUND_HALF_UP
import json

import pytest
from pydantic_ai.messages import ModelMessage, ModelResponse, UserPromptPart
from pydantic_ai.models import ModelRequestParameters
from pydantic_ai.models.test import TestModel
from pydantic_ai.settings import ModelSettings

from artifex.core.settings import Settings
from artifex.ontology.skill import normalize_ontology_name
from artifex.ontology.skill_abstain_reviewer import SkillAbstainReviewer
from artifex.ontology.skill_resolver import (
    JointOpenWorldSkillResolver,
    PairDecision,
    PairFeatures,
    ResolutionMetrics,
    SkillObservation,
    SkillProfile,
    SkillRelation,
    SkillResolutionPlan,
)


def make_settings(**overrides: object) -> Settings:
    values = {
        "llm_base_url": "https://llm.example.com/v1",
        "llm_api_key": "secret-key",
        "llm_model": "review-model",
        "llm_max_retries": 0,
        "neo4j_user": "neo4j",
        "neo4j_password": "neo4j-secret",
        "neo4j_db": "neo4j",
        "postgres_user": "artifex",
        "postgres_password": "postgres-secret",
        "postgres_db": "artifex",
    }
    values.update(overrides)
    return Settings(_env_file=None, **values)


def make_profile(
    skill_id: str,
    name: str,
    *,
    observations: tuple[SkillObservation, ...] = (),
) -> SkillProfile:
    return SkillProfile(
        skill_id=skill_id,
        name=name,
        normalized_name=normalize_ontology_name(name),
        category="engineering_practice",
        status="draft",
        observations=observations,
    )


def make_decision(
    left_skill_id: str,
    right_skill_id: str,
    *,
    relation: SkillRelation = SkillRelation.ABSTAIN,
    reason: str = "wording_variant_without_context",
    blockers: tuple[str, ...] = (),
    score: float = 0.82,
    category_score: float = 1.0,
) -> PairDecision:
    return PairDecision(
        left_skill_id=left_skill_id,
        right_skill_id=right_skill_id,
        relation=relation,
        confidence=0.74,
        reason=reason,
        features=PairFeatures(
            left_skill_id=left_skill_id,
            right_skill_id=right_skill_id,
            lexical_score=0.88,
            category_score=category_score,
            field_score=0.5,
            title_score=0.5,
            context_score=0.5,
            sense_score=0.5,
            left_sense_coverage=0.5,
            right_sense_coverage=0.5,
            score=score,
            rules=("test_candidate",),
            blockers=blockers,
            repeated_distinct_cooccurrence=0,
        ),
    )


def make_plan(
    profiles: tuple[SkillProfile, ...],
    decisions: tuple[PairDecision, ...],
) -> SkillResolutionPlan:
    return SkillResolutionPlan(
        clusters=(),
        decisions=decisions,
        metrics=ResolutionMetrics(
            skill_count=len(profiles),
            full_pair_count=len(decisions),
            candidate_pair_count=len(decisions),
            exact_pair_count=0,
            applied_edge_count=0,
            rejected_by_constraint=0,
            rejected_as_bridge=0,
            merged_cluster_count=0,
            merged_skill_count=0,
        ),
    )


def llm_review(
    pair_id: str,
    relation: SkillRelation,
    confidence: float,
) -> dict[str, object]:
    return {
        "pair_id": pair_id,
        "relation": relation.value,
        "confidence": confidence,
        "reason_code": "same_entity_alias",
        "rationale": "The two labels denote the same skill.",
    }


class CapturingTestModel(TestModel):
    def __init__(self, *, custom_output_args: object | None = None) -> None:
        super().__init__(custom_output_args=custom_output_args)
        self.request_count = 0
        self.prompts: list[str] = []

    async def request(
        self,
        messages: list[ModelMessage],
        model_settings: ModelSettings | None,
        model_request_parameters: ModelRequestParameters,
    ) -> ModelResponse:
        self.request_count += 1
        self.prompts.extend(
            part.content
            for message in messages
            if hasattr(message, "parts")
            for part in message.parts
            if isinstance(part, UserPromptPart)
            and isinstance(part.content, str)
        )
        return await super().request(
            messages,
            model_settings,
            model_request_parameters,
        )


class BlockingTestModel(TestModel):
    def __init__(self) -> None:
        super().__init__()
        self.started = asyncio.Event()

    async def request(
        self,
        messages: list[ModelMessage],
        model_settings: ModelSettings | None,
        model_request_parameters: ModelRequestParameters,
    ) -> ModelResponse:
        del messages, model_settings, model_request_parameters
        self.started.set()
        await asyncio.Event().wait()
        raise AssertionError("unreachable")


class PartiallyFailingTestModel(TestModel):
    def __init__(self) -> None:
        super().__init__(
            custom_output_args={
                "reviews": [
                    llm_review("pair_0001", SkillRelation.EXACT, 0.99)
                ]
            }
        )
        self.failed_requests = 0

    async def request(
        self,
        messages: list[ModelMessage],
        model_settings: ModelSettings | None,
        model_request_parameters: ModelRequestParameters,
    ) -> ModelResponse:
        prompt = "\n".join(
            part.content
            for message in messages
            if hasattr(message, "parts")
            for part in message.parts
            if isinstance(part, UserPromptPart)
            and isinstance(part.content, str)
        )
        if '"pair_id":"pair_0002"' in prompt:
            self.failed_requests += 1
            raise TimeoutError("temporary provider timeout")
        return await super().request(
            messages,
            model_settings,
            model_request_parameters,
        )


def test_reviewer_promotes_high_confidence_exact_from_test_model() -> None:
    profiles = (
        make_profile("skill_excel", "Excel"),
        make_profile("skill_ms_excel", "MS Excel"),
    )
    plan = make_plan(
        profiles,
        (make_decision("skill_excel", "skill_ms_excel"),),
    )
    model = TestModel(
        custom_output_args={
            "reviews": [
                llm_review("pair_0001", SkillRelation.EXACT, 0.99)
            ]
        }
    )

    outcome = asyncio.run(
        SkillAbstainReviewer(model, make_settings()).review(profiles, plan)
    )

    assert outcome.eligible_pair_count == 1
    assert outcome.selected_pair_count == 1
    assert outcome.budget_skipped_pair_count == 0
    assert outcome.batch_count == 1
    assert outcome.failed_batch_count == 0
    assert outcome.llm_calls == 1
    assert outcome.input_tokens > 0
    assert outcome.output_tokens > 0
    assert len(outcome.reviews) == 1
    review = outcome.reviews[0]
    assert review.reported_relation == SkillRelation.EXACT
    assert review.relation == SkillRelation.EXACT
    assert review.confidence == 0.99
    assert review.model_name == "review-model"
    assert len(review.input_fingerprint) == 64


@pytest.mark.parametrize(
    ("raw_confidence", "expected_confidence"),
    ((0.95004, 0.95), (0.95005, 0.9501)),
)
def test_reviewer_quantizes_confidence_to_cache_precision(
    raw_confidence: float,
    expected_confidence: float,
) -> None:
    profiles = (
        make_profile("skill_excel", "Excel"),
        make_profile("skill_ms_excel", "MS Excel"),
    )
    plan = make_plan(
        profiles,
        (make_decision("skill_excel", "skill_ms_excel"),),
    )
    model = TestModel(
        custom_output_args={
            "reviews": [
                llm_review(
                    "pair_0001",
                    SkillRelation.EXACT,
                    raw_confidence,
                )
            ]
        }
    )

    outcome = asyncio.run(
        SkillAbstainReviewer(model, make_settings()).review(profiles, plan)
    )

    assert outcome.reviews[0].relation == SkillRelation.EXACT
    assert outcome.reviews[0].confidence == expected_confidence


def test_fresh_and_cached_review_plans_match_database_confidence_precision(
) -> None:
    profiles = (
        make_profile("skill_a", "Alpha"),
        make_profile("skill_b", "Beta"),
        make_profile("skill_c", "Gamma"),
    )
    plan = make_plan(
        profiles,
        (
            make_decision("skill_a", "skill_b", score=0.80),
            make_decision("skill_b", "skill_c", score=0.90),
            make_decision(
                "skill_a",
                "skill_c",
                relation=SkillRelation.DIFFERENT,
                reason="different_entity",
                score=0.70,
            ),
        ),
    )
    reviewer = SkillAbstainReviewer(
        TestModel(
            custom_output_args={
                "reviews": [
                    llm_review("pair_0001", SkillRelation.EXACT, 0.95003),
                    llm_review("pair_0002", SkillRelation.EXACT, 0.95004),
                ]
            }
        ),
        make_settings(skill_resolution_llm_batch_size=2),
    )
    resolver = JointOpenWorldSkillResolver()

    outcome = asyncio.run(reviewer.review(profiles, plan))
    fresh_plan = resolver.apply_reviews(profiles, plan, outcome.reviews)
    cached_reviews = tuple(
        replace(
            review,
            confidence=float(
                Decimal(str(review.confidence)).quantize(
                    Decimal("0.0001"),
                    rounding=ROUND_HALF_UP,
                )
            ),
        )
        for review in outcome.reviews
    )
    cached_plan = resolver.apply_reviews(profiles, plan, cached_reviews)

    assert {review.confidence for review in outcome.reviews} == {0.95}
    assert fresh_plan == cached_plan
    assert len(fresh_plan.clusters) == 1
    assert fresh_plan.clusters[0].member_skill_ids == {
        "skill_b",
        "skill_c",
    }


def test_reviewer_downgrades_low_confidence_exact_to_abstain() -> None:
    profiles = (
        make_profile("skill_excel", "Excel"),
        make_profile("skill_ms_excel", "MS Excel"),
    )
    plan = make_plan(
        profiles,
        (make_decision("skill_excel", "skill_ms_excel"),),
    )
    model = TestModel(
        custom_output_args={
            "reviews": [
                llm_review("pair_0001", SkillRelation.EXACT, 0.94)
            ]
        }
    )

    outcome = asyncio.run(
        SkillAbstainReviewer(
            model,
            make_settings(skill_resolution_llm_exact_threshold=0.95),
        ).review(profiles, plan)
    )

    assert outcome.failed_batch_count == 0
    assert len(outcome.reviews) == 1
    assert outcome.reviews[0].reported_relation == SkillRelation.EXACT
    assert outcome.reviews[0].relation == SkillRelation.ABSTAIN


def test_reviewer_downgrades_exact_with_non_equivalence_reason() -> None:
    profiles = (
        make_profile("skill_python", "Python"),
        make_profile("skill_python_tooling", "Python tooling"),
    )
    plan = make_plan(
        profiles,
        (make_decision("skill_python", "skill_python_tooling"),),
    )
    output = llm_review("pair_0001", SkillRelation.EXACT, 0.99)
    output["reason_code"] = "scope_specialization"
    model = TestModel(custom_output_args={"reviews": [output]})

    outcome = asyncio.run(
        SkillAbstainReviewer(model, make_settings()).review(profiles, plan)
    )

    assert outcome.reviews[0].reported_relation == SkillRelation.EXACT
    assert outcome.reviews[0].relation == SkillRelation.ABSTAIN


def test_reviewer_excludes_related_and_hard_abstain_decisions() -> None:
    profiles = (
        make_profile("skill_python", "Python"),
        make_profile("skill_python_analysis", "Python data analysis"),
        make_profile("skill_alias_a", "Alias A"),
        make_profile("skill_alias_b", "Alias B"),
    )
    decisions = (
        make_decision(
            "skill_python",
            "skill_python_analysis",
            relation=SkillRelation.RELATED,
            reason="scope_specialization",
        ),
        make_decision(
            "skill_alias_a",
            "skill_alias_b",
            reason="overlarge_alias_component",
        ),
        make_decision(
            "skill_python",
            "skill_alias_a",
            blockers=("cross_category",),
        ),
        make_decision(
            "skill_python_analysis",
            "skill_alias_b",
            category_score=0.0,
        ),
    )
    plan = make_plan(profiles, decisions)
    model = CapturingTestModel()

    outcome = asyncio.run(
        SkillAbstainReviewer(model, make_settings()).review(profiles, plan)
    )

    assert outcome.eligible_pair_count == 0
    assert outcome.batch_count == 0
    assert outcome.llm_calls == 0
    assert outcome.reviews == ()
    assert model.request_count == 0


def test_reviewer_reports_total_selected_and_budget_skipped_pairs() -> None:
    profiles = tuple(
        make_profile(f"skill_{index}", f"Skill variant {index}")
        for index in range(6)
    )
    decisions = tuple(
        make_decision(
            f"skill_{index * 2}",
            f"skill_{index * 2 + 1}",
            score=0.90 - index / 100,
        )
        for index in range(3)
    )
    model = TestModel(
        custom_output_args={
            "reviews": [
                llm_review("pair_0001", SkillRelation.ABSTAIN, 0.70),
                llm_review("pair_0002", SkillRelation.RELATED, 0.96),
            ]
        }
    )

    outcome = asyncio.run(
        SkillAbstainReviewer(
            model,
            make_settings(
                skill_resolution_llm_max_pairs=2,
                skill_resolution_llm_batch_size=2,
            ),
        ).review(profiles, make_plan(profiles, decisions))
    )

    assert outcome.eligible_pair_count == 3
    assert outcome.selected_pair_count == 2
    assert outcome.budget_skipped_pair_count == 1
    assert len(outcome.reviews) == 2


def test_reviewer_reuses_cached_non_exact_without_another_llm_call() -> None:
    profiles = (
        make_profile("skill_python", "Python"),
        make_profile("skill_python_tooling", "Python tooling"),
    )
    plan = make_plan(
        profiles,
        (make_decision("skill_python", "skill_python_tooling"),),
    )
    model = CapturingTestModel(
        custom_output_args={
            "reviews": [
                llm_review("pair_0001", SkillRelation.ABSTAIN, 0.72)
            ]
        }
    )
    reviewer = SkillAbstainReviewer(model, make_settings())

    async def review_twice():
        first = await reviewer.review(profiles, plan)
        second = await reviewer.review(
            profiles,
            plan,
            cached_reviews=first.reviews,
        )
        return first, second

    first, second = asyncio.run(review_twice())

    assert len(first.reviews) == 1
    assert first.reviews[0].relation == SkillRelation.ABSTAIN
    assert first.reviews[0].policy_fingerprint == reviewer.policy_fingerprint
    assert model.request_count == 1
    assert second.eligible_pair_count == 1
    assert second.cached_pair_count == 1
    assert second.selected_pair_count == 0
    assert second.budget_skipped_pair_count == 0
    assert second.llm_calls == 0
    assert second.reviews == ()


def test_reviewer_applies_budget_after_excluding_cached_pairs() -> None:
    profiles = tuple(
        make_profile(f"skill_{index}", f"Skill variant {index}")
        for index in range(6)
    )
    decisions = tuple(
        make_decision(
            f"skill_{index * 2}",
            f"skill_{index * 2 + 1}",
            score=0.90 - index / 100,
        )
        for index in range(3)
    )
    plan = make_plan(profiles, decisions)
    settings = make_settings(
        skill_resolution_llm_max_pairs=2,
        skill_resolution_llm_batch_size=2,
    )
    first_reviewer = SkillAbstainReviewer(
        TestModel(
            custom_output_args={
                "reviews": [
                    llm_review("pair_0001", SkillRelation.ABSTAIN, 0.70),
                    llm_review("pair_0002", SkillRelation.RELATED, 0.96),
                ]
            }
        ),
        settings,
    )
    second_model = CapturingTestModel(
        custom_output_args={
            "reviews": [
                llm_review("pair_0001", SkillRelation.DIFFERENT, 0.98)
            ]
        }
    )
    second_reviewer = SkillAbstainReviewer(second_model, settings)

    first = asyncio.run(first_reviewer.review(profiles, plan))
    second = asyncio.run(
        second_reviewer.review(
            profiles,
            plan,
            cached_reviews=first.reviews,
        )
    )

    assert first.selected_pair_count == 2
    assert first.budget_skipped_pair_count == 1
    assert second.eligible_pair_count == 3
    assert second.cached_pair_count == 2
    assert second.selected_pair_count == 1
    assert second.budget_skipped_pair_count == 0
    assert second_model.request_count == 1
    assert len(second.reviews) == 1
    assert second.reviews[0].left_skill_id == "skill_4"
    assert second.reviews[0].right_skill_id == "skill_5"


def test_reviewer_rechecks_cached_pair_after_profile_changes() -> None:
    profiles = (
        make_profile("skill_excel", "Excel"),
        make_profile("skill_ms_excel", "MS Excel"),
    )
    plan = make_plan(
        profiles,
        (make_decision("skill_excel", "skill_ms_excel"),),
    )
    first_reviewer = SkillAbstainReviewer(
        TestModel(
            custom_output_args={
                "reviews": [
                    llm_review("pair_0001", SkillRelation.ABSTAIN, 0.70)
                ]
            }
        ),
        make_settings(),
    )
    first = asyncio.run(first_reviewer.review(profiles, plan))
    changed_profiles = (
        make_profile("skill_excel", "Microsoft Excel"),
        profiles[1],
    )
    second_model = CapturingTestModel(
        custom_output_args={
            "reviews": [
                llm_review("pair_0001", SkillRelation.EXACT, 0.99)
            ]
        }
    )
    second_reviewer = SkillAbstainReviewer(second_model, make_settings())

    second = asyncio.run(
        second_reviewer.review(
            changed_profiles,
            plan,
            cached_reviews=first.reviews,
        )
    )

    assert second.cached_pair_count == 0
    assert second.selected_pair_count == 1
    assert second_model.request_count == 1
    assert len(second.reviews) == 1
    assert second.reviews[0].input_fingerprint != first.reviews[0].input_fingerprint


def test_disabled_reviewer_reports_only_eligible_pairs() -> None:
    profiles = tuple(
        make_profile(f"skill_{index}", f"Skill variant {index}")
        for index in range(6)
    )
    decisions = tuple(
        make_decision(f"skill_{index * 2}", f"skill_{index * 2 + 1}")
        for index in range(3)
    )
    model = CapturingTestModel()

    outcome = asyncio.run(
        SkillAbstainReviewer(
            model,
            make_settings(
                skill_resolution_llm_enabled=False,
                skill_resolution_llm_max_pairs=2,
            ),
        ).review(profiles, make_plan(profiles, decisions))
    )

    assert outcome.eligible_pair_count == 3
    assert outcome.cached_pair_count == 0
    assert outcome.selected_pair_count == 0
    assert outcome.budget_skipped_pair_count == 0
    assert outcome.batch_count == 0
    assert outcome.llm_calls == 0
    assert outcome.reviews == ()
    assert model.request_count == 0


def test_policy_fingerprint_is_stable_secret_free_and_config_sensitive() -> None:
    baseline = SkillAbstainReviewer(TestModel(), make_settings())
    changed_secret = SkillAbstainReviewer(
        TestModel(),
        make_settings(llm_api_key="different-secret"),
    )

    assert len(baseline.policy_fingerprint) == 64
    assert baseline.policy_fingerprint == changed_secret.policy_fingerprint
    for overrides in (
        {"llm_model": "other-model"},
        {"llm_base_url": "https://other.example.com/v1"},
        {"llm_thinking_enabled": True},
        {"skill_resolution_llm_exact_threshold": 0.97},
        {"skill_resolution_llm_batch_size": 8},
    ):
        changed = SkillAbstainReviewer(
            TestModel(),
            make_settings(**overrides),
        )
        assert changed.policy_fingerprint != baseline.policy_fingerprint


@pytest.mark.parametrize(
    "returned_reviews",
    [
        [llm_review("pair_0001", SkillRelation.EXACT, 0.99)],
        [
            llm_review("pair_0001", SkillRelation.EXACT, 0.99),
            llm_review("pair_0001", SkillRelation.RELATED, 0.97),
        ],
    ],
    ids=("missing_pair_id", "duplicate_pair_id"),
)
def test_reviewer_rejects_entire_batch_for_missing_or_duplicate_output(
    returned_reviews: list[dict[str, object]],
) -> None:
    profiles = (
        make_profile("skill_a", "Alpha tool"),
        make_profile("skill_b", "Alpha tooling"),
        make_profile("skill_c", "Beta tool"),
        make_profile("skill_d", "Beta tooling"),
    )
    decisions = (
        make_decision("skill_a", "skill_b", score=0.91),
        make_decision("skill_c", "skill_d", score=0.90),
    )
    plan = make_plan(profiles, decisions)
    model = TestModel(custom_output_args={"reviews": returned_reviews})

    outcome = asyncio.run(
        SkillAbstainReviewer(
            model,
            make_settings(skill_resolution_llm_batch_size=2),
        ).review(profiles, plan)
    )

    assert outcome.eligible_pair_count == 2
    assert outcome.batch_count == 1
    assert outcome.failed_batch_count == 1
    assert outcome.llm_calls == 1
    assert outcome.reviews == ()


def test_reviewer_preserves_successful_batches_when_another_batch_fails() -> None:
    profiles = (
        make_profile("skill_a", "Alpha tool"),
        make_profile("skill_b", "Alpha tooling"),
        make_profile("skill_c", "Beta tool"),
        make_profile("skill_d", "Beta tooling"),
    )
    decisions = (
        make_decision("skill_a", "skill_b", score=0.91),
        make_decision("skill_c", "skill_d", score=0.90),
    )
    model = PartiallyFailingTestModel()

    outcome = asyncio.run(
        SkillAbstainReviewer(
            model,
            make_settings(skill_resolution_llm_batch_size=1),
        ).review(profiles, make_plan(profiles, decisions))
    )

    assert outcome.eligible_pair_count == 2
    assert outcome.batch_count == 2
    assert outcome.failed_batch_count == 1
    assert model.failed_requests == 1
    assert len(outcome.reviews) == 1
    assert outcome.reviews[0].left_skill_id == "skill_a"
    assert outcome.reviews[0].right_skill_id == "skill_b"
    assert outcome.reviews[0].relation == SkillRelation.EXACT


def test_reviewer_aggregates_contexts_and_respects_prompt_character_cap() -> None:
    repeated = tuple(
        SkillObservation(
            job_version_id=f"job_repeat_{index}",
            field_name="data_engineering",
            title="Data Engineer",
        )
        for index in range(3)
    )
    left_unique = tuple(
        SkillObservation(
            job_version_id=f"job_left_{index}",
            field_name=f"left-field-{index}-" + "f" * 100,
            title=f"left-title-{index}-" + "t" * 220,
        )
        for index in range(12)
    )
    right_unique = tuple(
        SkillObservation(
            job_version_id=f"job_right_{index}",
            field_name=f"right-field-{index}-" + "f" * 100,
            title=f"right-title-{index}-" + "t" * 220,
        )
        for index in range(12)
    )
    profiles = (
        make_profile(
            "skill_left",
            "A" * 220,
            observations=(*repeated, *left_unique),
        ),
        make_profile(
            "skill_right",
            "B" * 220,
            observations=right_unique,
        ),
    )
    plan = make_plan(
        profiles,
        (make_decision("skill_left", "skill_right"),),
    )
    model = CapturingTestModel(
        custom_output_args={
            "reviews": [
                llm_review("pair_0001", SkillRelation.EXACT, 0.99)
            ]
        }
    )

    outcome = asyncio.run(
        SkillAbstainReviewer(
            model,
            make_settings(
                skill_resolution_llm_contexts_per_skill=10,
                skill_resolution_llm_max_prompt_chars=4000,
            ),
        ).review(profiles, plan)
    )

    assert outcome.failed_batch_count == 0
    assert model.request_count == 1
    assert len(model.prompts) == 1
    prompt = model.prompts[0]
    assert len(prompt) <= 4000
    payload = json.loads(prompt.split("\n", maxsplit=1)[1])
    pair = payload["pairs"][0]
    left_contexts = pair["left"]["contexts"]
    right_contexts = pair["right"]["contexts"]
    assert len(left_contexts) < 10 or len(right_contexts) < 10
    assert {
        "field": "data_engineering",
        "job_title": "Data Engineer",
        "count": 3,
    } in left_contexts
    assert len(pair["left"]["name"]) == 200
    assert pair["left"]["name"].endswith("…")


def test_reviewer_uses_deterministic_bounded_batches() -> None:
    profiles = tuple(
        make_profile(f"skill_{index:02d}", f"Skill variant {index:02d}")
        for index in range(66)
    )
    decisions = tuple(
        make_decision(
            f"skill_{index * 2:02d}",
            f"skill_{index * 2 + 1:02d}",
            score=0.99 - index / 1000,
        )
        for index in range(33)
    )
    reviewer = SkillAbstainReviewer(
        TestModel(),
        make_settings(
            skill_resolution_llm_max_pairs=33,
            skill_resolution_llm_batch_size=16,
        ),
    )

    candidates = reviewer._select_candidates(
        profiles,
        make_plan(profiles, decisions),
    )
    batches = reviewer._build_batches(candidates)

    assert [len(batch) for batch in batches] == [16, 16, 1]
    assert [candidate.pair_id for candidate in candidates[:2]] == [
        "pair_0001",
        "pair_0002",
    ]


def test_reviewer_propagates_cancellation() -> None:
    profiles = (
        make_profile("skill_excel", "Excel"),
        make_profile("skill_ms_excel", "MS Excel"),
    )
    plan = make_plan(
        profiles,
        (make_decision("skill_excel", "skill_ms_excel"),),
    )
    model = BlockingTestModel()
    reviewer = SkillAbstainReviewer(model, make_settings())

    async def run_and_cancel() -> None:
        task = asyncio.create_task(reviewer.review(profiles, plan))
        await asyncio.wait_for(model.started.wait(), timeout=1)
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task

    asyncio.run(run_and_cancel())
