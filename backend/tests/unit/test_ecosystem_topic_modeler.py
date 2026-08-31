"""Evidence-grounding and bounded-batch tests for LLM topic induction."""

from __future__ import annotations

import asyncio
from dataclasses import replace
from datetime import UTC, datetime

from pydantic import SecretStr
import pytest

from artifex.core.settings import LLMProfileSettings
from artifex.evolution import ecosystem_topic_modeler as topic_modeler_module
from artifex.evolution.ecosystem_discovery import discover_topics
from artifex.evolution.ecosystem_engine import build_trend_signals
from artifex.evolution.ecosystem_schema import EcosystemEvidence
from artifex.evolution.ecosystem_topic_modeler import (
    EcosystemTopicModeler,
    defer_unmodeled_topics,
)
from artifex.evolution.ecosystem_topics import TopicDefinition
from artifex.llm import LLMCapacityLimiter
from tests.fakes import FakeStructuredLLMRuntime


NOW = datetime(2026, 8, 25, 8, tzinfo=UTC)


def _profile() -> LLMProfileSettings:
    return LLMProfileSettings(
        base_url="https://llm.example.test/v1",
        api_key=SecretStr("unit-test"),
        model="topic-induction-test",
        timeout_seconds=30,
        max_retries=1,
        temperature=0,
    )


def _evidence(name: str, *, rust: bool = False) -> EcosystemEvidence:
    return EcosystemEvidence(
        source_type="crates" if rust else "github",
        source_role="package_adoption" if rust else "project_discovery",
        source_item_id=name,
        url=f"https://example.test/{name}",
        title=f"{name} released with a novel architecture",
        raw_text=(
            f"{name}; Rust crate; released with a novel architecture"
            if rust
            else f"{name} released with a novel architecture"
        ),
        published_at=NOW,
        collected_at=NOW,
        time_window="weekly",
        rank=1,
        metrics={"downloads": 900} if rust else {},
        canonical_entity=name if rust else f"openai/{name}",
        entity_type="project",
        source_weight=1.0,
    )


def _decision(
    definition: TopicDefinition,
    evidence: EcosystemEvidence,
    *,
    outcome: str = "KEEP",
) -> dict[str, object]:
    return {
        "candidate_id": definition.topic_id,
        "decision": outcome,
        "canonical_name": definition.topic_name,
        "display_name": definition.topic_name,
        "description": "An evidence-grounded technical ecosystem topic",
        "topic_type": definition.topic_type,
        "parent_topic_id": definition.parent_topic_id,
        "aliases": [definition.topic_name],
        "ecosystems": list(definition.ecosystems),
        "categories": list(definition.categories),
        "concepts": list(definition.concepts),
        "use_cases": list(definition.use_cases),
        "evidence_ids": [evidence.evidence_id],
        "confidence": 0.87,
    }


def test_keep_preserves_authoritative_singleton_observation_boundary() -> None:
    evidence = _evidence("hashbrown", rust=True)
    discovery = discover_topics((evidence,), now=NOW)
    candidate = next(
        item
        for item in discovery.definitions
        if item.created_by == "evidence_discovery"
    )
    runtime = FakeStructuredLLMRuntime({"decisions": [_decision(candidate, evidence)]})

    modeled = asyncio.run(
        EcosystemTopicModeler(runtime, _profile()).model(
            discovery,
            evidence=(evidence,),
        )
    )
    signal = next(
        item
        for item in build_trend_signals(
            (evidence,),
            now=NOW,
            discovery_report=modeled.discovery,
        )
        if item.topic_id == candidate.topic_id
    )

    assert signal.lifecycle_state == "discovered"
    assert signal.discovery_method == "llm_induction"
    assert signal.parent_topic_id == "rust_systems_engineering"
    assert modeled.metrics.requests == 1
    assert modeled.metrics.input_tokens == 10
    assert modeled.metrics.output_tokens == 5
    assert len(runtime.calls) == 1


def test_induction_disables_alibaba_thinking_and_uses_300_second_budget() -> None:
    evidence = _evidence("hashbrown", rust=True)
    discovery = discover_topics((evidence,), now=NOW)
    candidate = next(
        item
        for item in discovery.definitions
        if item.created_by == "evidence_discovery"
    )
    runtime = FakeStructuredLLMRuntime({"decisions": [_decision(candidate, evidence)]})
    profile = _profile().model_copy(
        update={
            "base_url": "https://dashscope.aliyuncs.com/compatible-mode/v1",
            "thinking_enabled": True,
        }
    )
    modeler = EcosystemTopicModeler(runtime, profile)

    asyncio.run(
        modeler.model(
            discovery,
            evidence=(evidence,),
        )
    )

    assert modeler._timeout_seconds == 300
    assert runtime.calls[0]["model_settings"]["extra_body"] == {
        "enable_thinking": False
    }


def test_merge_resolves_candidate_into_existing_approved_parent() -> None:
    evidence = _evidence("hashbrown", rust=True)
    discovery = discover_topics((evidence,), now=NOW)
    candidate = next(
        item
        for item in discovery.definitions
        if item.created_by == "evidence_discovery"
    )
    candidate = replace(candidate, topic_type="technology")
    discovery = replace_discovery_definition(discovery, candidate)
    runtime = FakeStructuredLLMRuntime(
        {"decisions": [_decision(candidate, evidence, outcome="MERGE")]}
    )

    modeled = asyncio.run(
        EcosystemTopicModeler(runtime, _profile()).model(
            discovery,
            evidence=(evidence,),
        )
    )

    assert candidate.topic_id not in {
        item.topic_id for item in modeled.discovery.definitions
    }
    assert modeled.discovery.assignments[evidence.evidence_id] == (
        "rust_systems_engineering",
    )
    assert modeled.discovery.novelty_candidates[0].proposed_topic_id == (
        "rust_systems_engineering"
    )


def test_defer_returns_candidate_to_pool_without_relabeling_noise() -> None:
    evidence = _evidence("hashbrown", rust=True)
    noise = EcosystemEvidence(
        source_type="github",
        source_role="project_discovery",
        source_item_id="spam",
        url="https://example.test/spam",
        title="casino giveaway",
        raw_text="casino giveaway",
        published_at=NOW,
        collected_at=NOW,
        time_window="weekly",
        rank=2,
        canonical_entity="vendor/roulette",
    )
    discovery = discover_topics((evidence, noise), now=NOW)
    candidate = next(
        item
        for item in discovery.definitions
        if item.created_by == "evidence_discovery"
    )
    runtime = FakeStructuredLLMRuntime(
        {"decisions": [_decision(candidate, evidence, outcome="DEFER")]}
    )

    modeled = asyncio.run(
        EcosystemTopicModeler(runtime, _profile()).model(
            discovery,
            evidence=(evidence, noise),
        )
    )
    states = {
        item.evidence_id: item.resolution_state for item in modeled.discovery.analyses
    }
    statuses = {
        item.evidence_id: item.status for item in modeled.discovery.novelty_candidates
    }

    assert states[evidence.evidence_id] == "ambiguous"
    assert statuses[evidence.evidence_id] == "pending"
    assert modeled.discovery.assignments[evidence.evidence_id] == (
        "rust_systems_engineering",
    )
    assert states[noise.evidence_id] == "noise"
    assert statuses[noise.evidence_id] == "noise"


def test_unavailable_model_preserves_evidence_and_defers_unreviewed_topic() -> None:
    evidence = _evidence("hashbrown", rust=True)
    discovery = discover_topics((evidence,), now=NOW)

    deferred = defer_unmodeled_topics(discovery)

    assert not any(
        item.created_by == "evidence_discovery" for item in deferred.definitions
    )
    assert deferred.assignments[evidence.evidence_id] == ("rust_systems_engineering",)
    assert deferred.novelty_candidates[0].status == "pending"
    assert deferred.novelty_candidates[0].proposed_topic_id is None
    assert "topic_modeling_unavailable" in deferred.novelty_candidates[0].reason_codes
    assert "topic_modeling_unavailable" in deferred.analyses[0].reason_codes


@pytest.mark.parametrize(
    "change",
    (
        "unknown_evidence",
        "unknown_parent",
        "hallucinated_alias",
        "merge_domain",
        "merge_distinct_child",
    ),
)
def test_ungrounded_model_claims_defer_candidate_without_applying_them(
    change: str,
) -> None:
    evidence = _evidence("hashbrown", rust=True)
    discovery = discover_topics((evidence,), now=NOW)
    candidate = next(
        item
        for item in discovery.definitions
        if item.created_by == "evidence_discovery"
    )
    decision = _decision(candidate, evidence)
    if change == "unknown_evidence":
        decision["evidence_ids"] = ["eco_ev_never_observed"]
    elif change == "unknown_parent":
        decision["parent_topic_id"] = "topic_never_observed"
    elif change == "hallucinated_alias":
        decision["aliases"] = ["invented-private-product"]
    elif change == "merge_domain":
        decision["decision"] = "MERGE"
        candidate = next(
            item
            for item in discovery.registry_definitions
            if item.topic_id == "domain_systems"
        )
        parent = next(
            item
            for item in discovery.definitions
            if item.created_by == "evidence_discovery"
        )
        discovery = replace_discovery_definition(
            discovery,
            replace(parent, parent_topic_id=candidate.topic_id),
        )
        decision["parent_topic_id"] = candidate.topic_id
    else:
        decision["decision"] = "MERGE"
    runtime = FakeStructuredLLMRuntime({"decisions": [decision]})

    modeled = asyncio.run(
        EcosystemTopicModeler(runtime, _profile()).model(
            discovery,
            evidence=(evidence,),
        )
    )

    assert modeled.error is None
    assert not any(
        item.created_by == "llm_topic_modeler" for item in modeled.discovery.definitions
    )
    deferred = modeled.discovery.novelty_candidates[0]
    assert deferred.status == "pending"
    assert deferred.proposed_topic_id is None
    assert "llm_requested_more_evidence" in deferred.reason_codes
    assert "topic_modeling_unavailable" not in deferred.reason_codes


def test_ungrounded_decision_does_not_discard_grounded_sibling() -> None:
    evidence = (_evidence("amberflux"), _evidence("bronzelight"))
    by_name = {item.canonical_entity.rsplit("/", 1)[-1]: item for item in evidence}
    discovery = discover_topics(evidence, now=NOW)
    candidates = tuple(
        item
        for item in discovery.definitions
        if item.created_by == "evidence_discovery"
    )
    invalid = _decision(candidates[1], by_name[candidates[1].topic_name])
    invalid["aliases"] = ["invented-private-product"]
    runtime = FakeStructuredLLMRuntime(
        {
            "decisions": [
                _decision(candidates[0], by_name[candidates[0].topic_name]),
                invalid,
            ]
        }
    )

    modeled = asyncio.run(
        EcosystemTopicModeler(runtime, _profile()).model(
            discovery,
            evidence=evidence,
        )
    )

    assert modeled.error is None
    retained = {
        item.topic_id
        for item in modeled.discovery.definitions
        if item.created_by == "llm_topic_modeler"
    }
    assert retained == {candidates[0].topic_id}
    invalid_evidence = by_name[candidates[1].topic_name]
    deferred = next(
        item
        for item in modeled.discovery.novelty_candidates
        if item.evidence_id == invalid_evidence.evidence_id
    )
    assert deferred.status == "pending"
    assert deferred.proposed_topic_id is None
    assert "llm_requested_more_evidence" in deferred.reason_codes


def replace_discovery_definition(discovery, changed: TopicDefinition):
    return replace(
        discovery,
        definitions=tuple(
            changed if item.topic_id == changed.topic_id else item
            for item in discovery.definitions
        ),
        registry_definitions=tuple(
            changed if item.topic_id == changed.topic_id else item
            for item in discovery.registry_definitions
        ),
    )


def test_induction_batches_without_capping_the_number_of_topics() -> None:
    names = (
        "amberflux",
        "bronzelight",
        "cinderwave",
        "dawnthread",
        "emberloom",
        "frostmesh",
        "glassforge",
        "harborleaf",
        "indigovault",
        "juniperbeam",
    )
    evidence = tuple(_evidence(name) for name in names)
    by_name = {item.canonical_entity.rsplit("/", 1)[-1]: item for item in evidence}
    discovery = discover_topics(evidence, now=NOW)
    candidates = tuple(
        item
        for item in discovery.definitions
        if item.created_by == "evidence_discovery"
    )
    responses = [
        {
            "decisions": [
                _decision(item, by_name[item.topic_name])
                for item in candidates[index : index + 5]
            ]
        }
        for index in range(0, len(candidates), 5)
    ]
    runtime = FakeStructuredLLMRuntime(responses=responses)

    modeled = asyncio.run(
        EcosystemTopicModeler(runtime, _profile()).model(
            discovery,
            evidence=evidence,
        )
    )

    assert len(candidates) == 10
    assert modeled.metrics.requests == 2
    assert modeled.metrics.input_tokens == 20
    assert modeled.metrics.output_tokens == 10
    assert len(runtime.calls) == 2
    assert (
        sum(
            item.created_by == "llm_topic_modeler"
            for item in modeled.discovery.definitions
        )
        == 10
    )


def test_partial_candidate_coverage_defers_only_omitted_topics() -> None:
    evidence = (_evidence("amberflux"), _evidence("bronzelight"))
    by_name = {item.canonical_entity.rsplit("/", 1)[-1]: item for item in evidence}
    discovery = discover_topics(evidence, now=NOW)
    candidates = tuple(
        item
        for item in discovery.definitions
        if item.created_by == "evidence_discovery"
    )
    runtime = FakeStructuredLLMRuntime(
        {"decisions": [_decision(candidates[0], by_name[candidates[0].topic_name])]}
    )

    modeled = asyncio.run(
        EcosystemTopicModeler(runtime, _profile()).model(
            discovery,
            evidence=evidence,
        )
    )

    assert modeled.error is None
    retained = {
        item.topic_id
        for item in modeled.discovery.definitions
        if item.created_by == "llm_topic_modeler"
    }
    assert retained == {candidates[0].topic_id}
    omitted_evidence = by_name[candidates[1].topic_name]
    omitted = next(
        item
        for item in modeled.discovery.novelty_candidates
        if item.evidence_id == omitted_evidence.evidence_id
    )
    assert omitted.status == "pending"
    assert omitted.proposed_topic_id is None
    assert "llm_requested_more_evidence" in omitted.reason_codes
    assert "topic_modeling_unavailable" not in omitted.reason_codes


@pytest.mark.parametrize("coverage_error", ("duplicate", "unknown"))
def test_conflicting_or_unknown_candidate_ids_are_conservatively_deferred(
    coverage_error: str,
) -> None:
    evidence = (_evidence("amberflux"), _evidence("bronzelight"))
    by_name = {item.canonical_entity.rsplit("/", 1)[-1]: item for item in evidence}
    discovery = discover_topics(evidence, now=NOW)
    candidates = tuple(
        item
        for item in discovery.definitions
        if item.created_by == "evidence_discovery"
    )
    decision = _decision(candidates[0], by_name[candidates[0].topic_name])
    decisions = [decision, dict(decision)]
    if coverage_error == "unknown":
        decisions[1]["candidate_id"] = "eco_topic_unknown"
    runtime = FakeStructuredLLMRuntime({"decisions": decisions})

    modeled = asyncio.run(
        EcosystemTopicModeler(runtime, _profile()).model(
            discovery,
            evidence=evidence,
        )
    )

    assert modeled.error is None
    retained = {
        item.topic_id
        for item in modeled.discovery.definitions
        if item.created_by == "llm_topic_modeler"
    }
    assert retained == (
        {candidates[0].topic_id} if coverage_error == "unknown" else set()
    )
    deferred_indexes = (1,) if coverage_error == "unknown" else (0, 1)
    for index in deferred_indexes:
        omitted_evidence = by_name[candidates[index].topic_name]
        omitted = next(
            item
            for item in modeled.discovery.novelty_candidates
            if item.evidence_id == omitted_evidence.evidence_id
        )
        assert omitted.status == "pending"
        assert omitted.proposed_topic_id is None
        assert "llm_requested_more_evidence" in omitted.reason_codes
        assert "topic_modeling_unavailable" not in omitted.reason_codes


def test_failed_batch_does_not_stop_later_induction_batches(monkeypatch) -> None:
    monkeypatch.setattr(topic_modeler_module, "_MAX_PARALLEL_BATCHES", 1)
    names = (
        "amberflux",
        "bronzelight",
        "cinderwave",
        "dawnthread",
        "emberloom",
        "frostmesh",
        "glassforge",
        "harborleaf",
        "indigovault",
        "juniperbeam",
        "kelpbridge",
    )
    evidence = tuple(_evidence(name) for name in names)
    by_name = {item.canonical_entity.rsplit("/", 1)[-1]: item for item in evidence}
    discovery = discover_topics(evidence, now=NOW)
    candidates = tuple(
        item
        for item in discovery.definitions
        if item.created_by == "evidence_discovery"
    )
    assert len(candidates) == 11
    runtime = FakeStructuredLLMRuntime(
        responses=[
            {
                "decisions": [
                    _decision(candidate, by_name[candidate.topic_name])
                    for candidate in candidates[:5]
                ]
            },
            TimeoutError("provider timeout"),
            {
                "decisions": [
                    _decision(candidate, by_name[candidate.topic_name])
                    for candidate in candidates[10:]
                ]
            },
        ]
    )

    modeled = asyncio.run(
        EcosystemTopicModeler(runtime, _profile()).model(
            discovery,
            evidence=evidence,
        )
    )

    assert isinstance(modeled.error, TimeoutError)
    assert str(modeled.error) == "provider timeout"
    assert modeled.metrics.requests == 2
    assert modeled.metrics.input_tokens == 20
    assert modeled.metrics.output_tokens == 10
    assert len(runtime.calls) == 3

    retained = {
        item.topic_id
        for item in modeled.discovery.definitions
        if item.created_by == "llm_topic_modeler"
    }
    assert retained == {item.topic_id for item in (*candidates[:5], *candidates[10:])}
    assert not retained.intersection(item.topic_id for item in candidates[5:10])

    deferred_evidence = by_name[candidates[5].topic_name]
    deferred = next(
        item
        for item in modeled.discovery.novelty_candidates
        if item.evidence_id == deferred_evidence.evidence_id
    )
    assert deferred.status == "pending"
    assert deferred.proposed_topic_id is None
    assert "topic_modeling_unavailable" in deferred.reason_codes


@pytest.mark.parametrize(("capacity", "expected_peak"), ((None, 4), (2, 2)))
def test_induction_parallelism_is_bounded_by_local_and_global_capacity(
    capacity: int | None,
    expected_peak: int,
) -> None:
    names = (
        "amberflux",
        "bronzelight",
        "cinderwave",
        "dawnthread",
        "emberloom",
        "frostmesh",
        "glassforge",
        "harborleaf",
        "indigovault",
        "juniperbeam",
        "kelpbridge",
        "lunarforge",
        "maplecloud",
        "northweave",
        "opalstream",
        "pinecrest",
    )
    evidence = tuple(_evidence(name) for name in names)
    by_name = {item.canonical_entity.rsplit("/", 1)[-1]: item for item in evidence}
    discovery = discover_topics(evidence, now=NOW)
    candidates = tuple(
        item
        for item in discovery.definitions
        if item.created_by == "evidence_discovery"
    )
    responses = [
        {
            "decisions": [
                _decision(item, by_name[item.topic_name])
                for item in candidates[index : index + 5]
            ]
        }
        for index in range(0, len(candidates), 5)
    ]

    class TrackingRuntime(FakeStructuredLLMRuntime):
        def __init__(self) -> None:
            super().__init__(responses=responses)
            self.active = 0
            self.peak = 0

        async def run(self, **kwargs):
            self.active += 1
            self.peak = max(self.peak, self.active)
            try:
                await asyncio.sleep(0.01)
                return await super().run(**kwargs)
            finally:
                self.active -= 1

    runtime = TrackingRuntime()
    limiter = LLMCapacityLimiter(capacity) if capacity is not None else None

    modeled = asyncio.run(
        EcosystemTopicModeler(runtime, _profile(), limiter).model(
            discovery,
            evidence=evidence,
        )
    )

    assert len(candidates) == 16
    assert modeled.metrics.requests == 4
    assert len(runtime.calls) == 4
    assert runtime.peak == expected_peak


def test_induction_splits_multi_evidence_clusters_by_prompt_budget() -> None:
    names = ("amberflux", "bronzelight", "cinderwave")
    observations: list[EcosystemEvidence] = []
    for name in names:
        primary = _evidence(name, rust=True)
        observations.extend(
            (
                primary,
                replace(
                    primary,
                    source_type="github",
                    source_role="project_discovery",
                    source_item_id=f"{name}-repository",
                    url=f"https://example.test/repositories/{name}",
                ),
            )
        )
    evidence = tuple(observations)
    discovery = discover_topics(evidence, now=NOW)
    candidates = tuple(
        item
        for item in discovery.definitions
        if item.created_by == "evidence_discovery"
    )
    evidence_by_topic = {
        item.topic_id: next(
            observed
            for observed in evidence
            if observed.canonical_entity == item.topic_name
        )
        for item in candidates
    }
    responses = [
        {
            "decisions": [
                _decision(candidate, evidence_by_topic[candidate.topic_id])
                for candidate in batch
            ]
        }
        for batch in (candidates[:2], candidates[2:])
    ]
    runtime = FakeStructuredLLMRuntime(responses=responses)

    modeled = asyncio.run(
        EcosystemTopicModeler(runtime, _profile()).model(
            discovery,
            evidence=evidence,
        )
    )

    assert len(candidates) == 3
    assert modeled.metrics.requests == 2
    assert len(runtime.calls) == 2
