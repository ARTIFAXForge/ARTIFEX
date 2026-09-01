from __future__ import annotations

from dataclasses import replace
from datetime import UTC, datetime

from artifex.evolution.ecosystem_schema import TrendTopicSignal
from artifex.evolution.ecosystem_skill_candidates import (
    build_ecosystem_skill_candidates,
)


NOW = datetime(2026, 9, 1, tzinfo=UTC)


def _signal() -> TrendTopicSignal:
    return TrendTopicSignal(
        topic_id="topic_novagraph",
        topic_name="NovaGraph 任务编排",
        capability_id="cap_novagraph_orchestration",
        capability_name="NovaGraph 任务编排",
        lifecycle_state="rising",
        weekly_score=0.86,
        monthly_score=0.78,
        quarterly_score=0.71,
        momentum=0.2,
        confidence=0.9,
        independent_event_count=3,
        source_count=3,
        source_role_count=2,
        practice_source_count=1,
        entity_count=3,
        evidence_ids=("eco_ev_novagraph",),
        event_ids=("event_novagraph",),
        source_types=("github", "juejin", "npm"),
        source_roles=(
            "project_discovery",
            "practitioner_adoption",
        ),
        entities=("NovaGraph", "project_a", "project_b"),
        first_seen_at=NOW,
        last_seen_at=NOW,
        aliases=("NovaGraph",),
        concepts=("任务编排",),
        use_cases=("企业自动化",),
        discovery_method="novelty_cluster",
        created_by="evidence_discovery",
    )


def test_unverified_ecosystem_observation_cannot_become_formal_skill_candidate() -> (
    None
):
    observed = replace(
        _signal(),
        confidence=0.5,
        independent_event_count=1,
        source_count=1,
        source_role_count=1,
        practice_source_count=0,
        entity_count=1,
        lifecycle_state="emerging",
    )

    candidates = build_ecosystem_skill_candidates((observed,), definitions=())

    assert len(candidates) == 1
    assert candidates[0].status == "observed"


def test_verified_novel_ecosystem_signal_is_promotable_without_old_jd_text() -> None:
    candidates = build_ecosystem_skill_candidates((_signal(),), definitions=())

    assert len(candidates) == 1
    candidate = candidates[0]
    assert candidate.status == "verified"
    assert candidate.evidence_ids == ("eco_ev_novagraph",)
    assert candidate.candidate_id.startswith("ecand_")


def test_declining_ecosystem_signal_is_not_promoted_as_a_new_formal_skill() -> None:
    declining = replace(_signal(), lifecycle_state="declining")

    candidates = build_ecosystem_skill_candidates((declining,), definitions=())

    assert len(candidates) == 1
    assert candidates[0].status == "observed"


def test_candidate_name_variants_share_the_durable_capability_identity() -> None:
    variant = replace(
        _signal(),
        topic_id="topic_novagraph_runtime",
        capability_name="NovaGraph Runtime",
        capability_id="cap_novagraph_orchestration",
        evidence_ids=("eco_ev_novagraph_runtime",),
    )

    candidates = build_ecosystem_skill_candidates((_signal(), variant), definitions=())
    single = build_ecosystem_skill_candidates((_signal(),), definitions=())

    assert len(candidates) == 1
    assert candidates[0].candidate_id == single[0].candidate_id
    assert "NovaGraph Runtime" in candidates[0].aliases
