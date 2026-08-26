"""Regression coverage for evidence-first open-world ecosystem discovery."""

from __future__ import annotations

from dataclasses import replace
from datetime import UTC, datetime, timedelta

import pytest

import artifex.evolution.ecosystem_discovery as discovery_module
from artifex.evolution.ecosystem_discovery import (
    LOCAL_EMBEDDING_DIMENSION,
    discover_topics,
    understand_evidence,
)
from artifex.evolution.ecosystem_engine import (
    assess_role_impacts,
    build_trend_signals,
)
from artifex.evolution.ecosystem_schema import EcosystemEvidence
from artifex.evolution.job_optimizer import match_job_trends


NOW = datetime(2026, 8, 25, 8, tzinfo=UTC)


def _evidence(
    name: str,
    *,
    title: str | None = None,
    body: str | None = None,
    source: str = "github",
    role: str = "project_discovery",
    entity: str | None = None,
    metrics: dict[str, int | float | str | bool | None] | None = None,
    observed_at: datetime = NOW,
) -> EcosystemEvidence:
    text = body or title or f"{name} specialized engineering architecture"
    return EcosystemEvidence(
        source_type=source,  # type: ignore[arg-type]
        source_role=role,  # type: ignore[arg-type]
        source_item_id=name,
        url=f"https://example.test/{name}",
        title=title or text,
        raw_text=text,
        published_at=observed_at,
        collected_at=observed_at,
        time_window="weekly",
        rank=1,
        metrics=metrics or {},
        canonical_entity=entity or f"vendor/{name}",
        entity_type="project",
        source_weight=1.0,
    )


@pytest.mark.parametrize(
    ("entity", "expected_concepts"),
    (
        ("hashbrown", {"hash tables", "high-performance data structures"}),
        ("syn", {"procedural macros", "syntax parsing"}),
    ),
)
def test_crate_identity_reveals_rust_without_a_rust_keyword(
    entity: str,
    expected_concepts: set[str],
) -> None:
    evidence = _evidence(
        entity,
        title=f"{entity} 0.16 released",
        body="New release with improved package internals",
        source="crates",
        role="package_adoption",
        entity=entity,
        metrics={"downloads": 850},
    )

    analysis = understand_evidence(evidence)
    discovery = discover_topics((evidence,), now=NOW)
    dynamic = [item for item in discovery.definitions if item.created_by != "seed"]

    assert "rust" not in evidence.title.casefold()
    assert "rust" not in evidence.raw_text.casefold()
    assert analysis.ecosystems == ("Rust",)
    assert expected_concepts.issubset(analysis.concepts)
    assert len(analysis.embedding) == LOCAL_EMBEDDING_DIMENSION
    assert len(dynamic) == 1
    assert dynamic[0].parent_topic_id == "rust_systems_engineering"
    assert discovery.assignments[evidence.evidence_id] == (
        dynamic[0].topic_id,
        "rust_systems_engineering",
    )


def test_unfamiliar_evidence_is_retained_instead_of_being_discarded() -> None:
    evidence = _evidence("novaglide", entity="independent/novaglide")

    discovery = discover_topics((evidence,), now=NOW)

    assert len(discovery.analyses) == 1
    assert discovery.analyses[0].resolution_state == "novel_candidate"
    assert discovery.assignments == {}
    assert len(discovery.novelty_candidates) == 1
    assert discovery.novelty_candidates[0].status == "pending"
    assert discovery.novelty_candidates[0].evidence_id == evidence.evidence_id


def test_novelty_candidate_identity_does_not_depend_on_wall_clock_time() -> None:
    evidence = _evidence("novaglide", entity="independent/novaglide")

    first = discover_topics((evidence,), now=NOW)
    second = discover_topics((evidence,), now=NOW + timedelta(days=1))

    assert first.novelty_candidates[0].candidate_id == (
        second.novelty_candidates[0].candidate_id
    )


def test_large_novelty_pool_uses_bounded_semantic_pair_candidates() -> None:
    evidence = tuple(
        _evidence(
            f"python-tool-{index:04d}",
            title=f"Python developer tool {index}",
            entity=f"vendor/tool-{index:04d}",
        )
        for index in range(600)
    )
    values = tuple((item, understand_evidence(item)) for item in evidence)

    pairs = discovery_module._analysis_candidate_pairs(values)

    assert pairs
    assert len(pairs) <= (
        len(values) * discovery_module._MAX_CLUSTER_PAIR_CANDIDATES
    )
    assert len(pairs) < len(values) * (len(values) - 1) // 2


@pytest.mark.parametrize(
    ("source", "role", "entity_type", "window", "metrics", "expected"),
    (
        (
            "github",
            "project_discovery",
            "repository",
            "weekly",
            {"period_stars": 7_019},
            True,
        ),
        (
            "github",
            "project_discovery",
            "repository",
            "monthly",
            {"period_stars": 2_100},
            False,
        ),
        (
            "crates",
            "package_adoption",
            "package",
            "monthly",
            {"recent_downloads": 492_103_077},
            True,
        ),
        (
            "npm",
            "package_adoption",
            "package",
            "monthly",
            {"weekly_downloads": 47_194_134},
            True,
        ),
        (
            "homebrew",
            "package_adoption",
            "package",
            "monthly",
            {"install_count": 292_053},
            True,
        ),
        (
            "huggingface",
            "ai_ecosystem",
            "model",
            "weekly",
            {"trending_score": 1_276, "downloads": 2_945_415},
            True,
        ),
    ),
)
def test_real_source_metrics_promote_authoritative_singletons(
    source: str,
    role: str,
    entity_type: str,
    window: str,
    metrics: dict[str, int],
    expected: bool,
) -> None:
    observed = replace(
        _evidence(
            "novaforge",
            title="novaforge",
            body="novaforge specialized engineering architecture",
            source=source,
            role=role,
            entity="vendor/novaforge"
            if source in {"github", "huggingface"}
            else "novaforge",
            metrics=metrics,
        ),
        entity_type=entity_type,
        time_window=window,  # type: ignore[arg-type]
    )

    analysis = understand_evidence(observed)
    discovery = discover_topics((observed,), now=NOW)

    assert analysis.strong_singleton is expected
    assert sum(
        item.created_by == "evidence_discovery" for item in discovery.definitions
    ) == int(expected)
    assert discovery.novelty_candidates[0].status == (
        "promoted" if expected else "pending"
    )


def test_generic_rust_alias_does_not_swallow_a_new_crate_entity() -> None:
    evidence = _evidence(
        "hashbrown",
        title="hashbrown",
        body="hashbrown; Rust crate; high performance collection implementation",
        source="crates",
        role="package_adoption",
        entity="hashbrown",
    )

    discovery = discover_topics((evidence,), now=NOW)

    assert discovery.analyses[0].resolution_state == "ambiguous"
    assert discovery.assignments[evidence.evidence_id] == ("rust_systems_engineering",)
    assert discovery.novelty_candidates[0].status == "pending"
    assert "unfamiliar_entity_retained_in_novelty_pool" in (
        discovery.analyses[0].reason_codes
    )


@pytest.mark.parametrize(
    ("source", "entity_type", "identity"),
    (
        ("cnblogs", "article", "cnblogs-article-22685032"),
        ("v2ex", "discussion", "v2ex-topic-1237186"),
    ),
)
def test_article_and_discussion_ids_are_not_technical_topic_entities(
    source: str,
    entity_type: str,
    identity: str,
) -> None:
    evidence = replace(
        _evidence(
            identity,
            title="ThreeJs frontend architecture implementation",
            source=source,
            role="community_discussion",
            entity=identity,
        ),
        entity_type=entity_type,
    )

    analysis = understand_evidence(evidence)

    assert all(entity.name != identity for entity in analysis.entities)
    assert "frontend architecture" in analysis.concepts


def test_stackoverflow_question_ids_are_not_topics_and_cpp_tags_are_grounded() -> None:
    evidence = tuple(
        replace(
            _evidence(
                f"stackoverflow-question-{index}",
                title=title,
                source="stackoverflow",
                role="usage_confirmation",
                entity=f"stackoverflow-question-{index}",
            ),
            entity_type="question",
            tags=("c++", f"c++{index}"),
        )
        for index, title in (
            (20, "Does C++20 chrono parse local time?"),
            (26, "Why does C++26 add CHAR_WIDTH?"),
        )
    )

    analyses = tuple(understand_evidence(item) for item in evidence)
    discovery = discover_topics(evidence, now=NOW)

    assert all(
        not any(
            entity.name.startswith("stackoverflow-question-")
            for entity in item.entities
        )
        for item in analyses
    )
    assert all("C / C++" in item.ecosystems for item in analyses)
    assert all("C++ systems programming" in item.concepts for item in analyses)
    assert any(
        item.topic_name == "C++ Systems Programming"
        for item in discovery.definitions
        if item.created_by == "evidence_discovery"
    )


def test_scoped_npm_packages_preserve_scope_and_group_real_package_families() -> None:
    names = (
        "@tanstack/devtools-client",
        "@tanstack/devtools-event-bus",
        "@tanstack/devtools-vite",
    )
    evidence = tuple(
        replace(
            _evidence(
                name,
                title=name,
                body=f"{name}; TanStack devtools plugin",
                source="npm",
                role="package_adoption",
                entity=name,
                metrics={"weekly_downloads": 15_000_000},
            ),
            entity_type="package",
            tags=("devtools",),
        )
        for name in names
    )

    analyses = tuple(understand_evidence(item) for item in evidence)
    discovery = discover_topics(evidence, now=NOW)
    dynamic = tuple(
        item
        for item in discovery.definitions
        if item.created_by == "evidence_discovery"
    )

    assert {item.entities[0].name for item in analyses} == set(names)
    assert len(dynamic) == 1
    assert dynamic[0].topic_name.startswith("@tanstack/")
    assert all(
        dynamic[0].topic_id in discovery.assignments[item.evidence_id]
        for item in evidence
    )


def test_versioned_models_form_a_distinct_family_instead_of_generic_llm_topic() -> None:
    names = (
        "Qwen/Qwen3.8-27B",
        "unsloth/Qwen3.8-27B-GGUF",
        "orcarouter/Qwen3.8-27B-Uncensored-MLX",
    )
    evidence = tuple(
        replace(
            _evidence(
                name,
                title=name,
                body=f"{name}; large language model; quantized inference",
                source="huggingface",
                role="ai_ecosystem",
                entity=name,
                metrics={"trending_score": 727, "downloads": 68_855},
            ),
            entity_type="model",
        )
        for name in names
    )

    discovery = discover_topics(evidence, now=NOW)
    dynamic = tuple(
        item
        for item in discovery.definitions
        if item.created_by == "evidence_discovery"
    )

    assert len(dynamic) == 1
    assert dynamic[0].topic_name == "Qwen3.8-27B"
    assert dynamic[0].topic_type == "model"
    assert all(
        dynamic[0].topic_id in discovery.assignments[item.evidence_id]
        for item in evidence
    )


def test_repeated_repo_observations_are_not_independent_novelty_evidence() -> None:
    original = _evidence(
        "gitlab-foss-weekly",
        title="gitlab-foss specialized engineering architecture",
        source="gitlab",
        role="project_discovery",
        entity="gitlab-org/gitlab-foss",
    )
    repeated = replace(
        original,
        source_item_id="gitlab-foss-monthly",
        time_window="monthly",
    )

    discovery = discover_topics((original, repeated), now=NOW)

    assert not any(
        item.created_by == "evidence_discovery" for item in discovery.definitions
    )
    assert len(discovery.novelty_candidates) == 2
    assert all(item.status == "pending" for item in discovery.novelty_candidates)
    assert all(
        "repeated_source_observation_not_independent" in item.reason_codes
        for item in discovery.novelty_candidates
    )


def test_homebrew_mirrors_are_not_independent_package_discovery_events() -> None:
    original = replace(
        _evidence(
            "30d:openssl@3",
            title="openssl@3",
            body="openssl@3; Homebrew formula; 30-day install count 2500",
            source="homebrew",
            role="package_adoption",
            entity="openssl@3",
        ),
        entity_type="package",
        url="https://primary.example.cn/homebrew/formula/openssl@3.json",
    )
    mirrored = replace(
        original,
        url="https://backup.example.cn/homebrew/formula/openssl@3.json",
    )

    discovery = discover_topics((original, mirrored), now=NOW)

    assert original.canonical_url != mirrored.canonical_url
    assert not any(
        item.created_by == "evidence_discovery" for item in discovery.definitions
    )
    assert len(discovery.novelty_candidates) == 2
    assert all(item.status == "pending" for item in discovery.novelty_candidates)
    assert all(
        "repeated_source_observation_not_independent" in item.reason_codes
        for item in discovery.novelty_candidates
    )


@pytest.mark.parametrize(("name", "source"), (("gh", "homebrew"), ("pg", "npm")))
def test_authoritative_two_character_packages_are_retained(
    name: str, source: str
) -> None:
    evidence = replace(
        _evidence(
            name,
            title=name,
            body=f"{name} official package registry entry",
            source=source,
            role="package_adoption",
            entity=name,
        ),
        entity_type="package",
    )

    analysis = understand_evidence(evidence)
    discovery = discover_topics((evidence,), now=NOW)

    assert analysis.entities[0].name == name
    assert discovery.analyses[0].resolution_state != "noise"
    assert discovery.novelty_candidates[0].status == "pending"


def test_technical_discussion_tags_keep_unknown_subjects_in_novelty_pool() -> None:
    evidence = replace(
        _evidence(
            "networking-post",
            title="An interactive introduction to the spanning tree protocol",
            source="lobsters",
            role="community_discussion",
            entity="lobsters-discussion-123",
        ),
        canonical_entity=None,
        entity_type="discussion",
        tags=("networking",),
    )

    analysis = understand_evidence(evidence)
    discovery = discover_topics((evidence,), now=NOW)

    assert analysis.ecosystems == ("Networking",)
    assert discovery.analyses[0].resolution_state == "novel_candidate"
    assert discovery.novelty_candidates[0].status == "pending"


def test_agent_concept_contributes_to_seed_while_preserving_entity_novelty() -> None:
    evidence = _evidence(
        "agent-memory",
        title="TencentDB-Agent-Memory",
        body="Agent memory and tool orchestration for production systems",
        entity="TencentCloud/TencentDB-Agent-Memory",
    )

    discovery = discover_topics((evidence,), now=NOW)
    signal = next(
        item
        for item in build_trend_signals(
            (evidence,), now=NOW, discovery_report=discovery
        )
        if item.topic_id == "agent_interoperability"
    )

    assert discovery.assignments[evidence.evidence_id] == ("agent_interoperability",)
    assert discovery.novelty_candidates[0].status == "pending"
    assert signal.evidence_ids == (evidence.evidence_id,)


def test_repeated_project_does_not_rename_unrelated_frontend_articles() -> None:
    repository = _evidence(
        "gitlab-weekly",
        title="gitlab-org/gitlab",
        body="GitLab frontend architecture development",
        source="gitlab",
        entity="gitlab-org/gitlab",
    )
    repeated = replace(repository, source_item_id="gitlab-monthly")
    articles = tuple(
        replace(
            _evidence(
                f"frontend-{index}",
                title=f"Frontend architecture state management example {index}",
                source="devto",
                role="practitioner_adoption",
                entity=f"article-{index}",
            ),
            entity_type="article",
        )
        for index in range(2)
    )

    discovery = discover_topics((repository, repeated, *articles), now=NOW)
    candidates = [
        item
        for item in discovery.definitions
        if item.created_by == "evidence_discovery"
    ]

    assert len(candidates) == 1
    assert candidates[0].topic_name == "Frontend Architecture"
    assert candidates[0].parent_topic_id == "frontend_application_architecture"
    assert all(
        "frontend_application_architecture" in discovery.assignments[item.evidence_id]
        for item in (repository, repeated, *articles)
    )


def test_generic_rust_alias_still_allows_authoritative_child_discovery() -> None:
    evidence = _evidence(
        "hashbrown",
        title="hashbrown 0.16 released",
        body="hashbrown; Rust crate; new release of high performance collections",
        source="crates",
        role="package_adoption",
        entity="hashbrown",
        metrics={"downloads": 850},
    )

    discovery = discover_topics((evidence,), now=NOW)
    child = next(item for item in discovery.definitions if item.created_by != "seed")

    assert child.parent_topic_id == "rust_systems_engineering"
    assert discovery.assignments[evidence.evidence_id] == (
        child.topic_id,
        "rust_systems_engineering",
    )
    assert discovery.novelty_candidates[0].status == "promoted"


def test_noise_is_explicitly_audited_rather_than_silently_discarded() -> None:
    evidence = _evidence("roulette", title="casino giveaway and crypto airdrop")

    discovery = discover_topics((evidence,), now=NOW)

    assert discovery.analyses[0].resolution_state == "noise"
    assert discovery.novelty_candidates[0].status == "noise"
    assert discovery.novelty_candidates[0].evidence_id == evidence.evidence_id


def test_authoritative_singleton_is_discovered_but_not_publishable() -> None:
    evidence = _evidence(
        "amberflux",
        title="AmberFlux released with quantum lattice architecture",
        entity="openai/amberflux",
    )

    discovery = discover_topics((evidence,), now=NOW)
    signals = build_trend_signals(
        (evidence,),
        now=NOW,
        discovery_report=discovery,
    )

    assert discovery.analyses[0].strong_singleton is True
    assert len(signals) == 1
    assert signals[0].lifecycle_state == "discovered"
    assert signals[0].discovery_method == "strong_singleton"
    assert assess_role_impacts(signals, role_name="Backend Engineer") == ()


def test_dynamic_topic_count_is_not_capped_by_seed_taxonomy() -> None:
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
        "kineticraft",
        "lunarshard",
        "marblerise",
        "nightquill",
        "opalstream",
    )
    evidence = tuple(
        _evidence(
            name,
            title=f"{name} released with independently developed architecture",
            entity=f"openai/{name}",
        )
        for name in names
    )

    discovery = discover_topics(evidence, now=NOW)
    dynamic = [item for item in discovery.definitions if item.created_by != "seed"]

    assert len(dynamic) == len(names)
    assert len(dynamic) > 11
    assert len({item.topic_id for item in dynamic}) == len(names)


def test_complete_linkage_does_not_join_a_transitive_similarity_chain() -> None:
    evidence = (
        _evidence("amber", title="Amber hash table data structure"),
        _evidence("bronze", title="Bronze hash table procedural macro"),
        _evidence("cobalt", title="Cobalt procedural macro syntax parsing"),
    )

    discovery = discover_topics(
        evidence,
        now=NOW,
        semantic_vectors={item.evidence_id: (1.0, 0.0, 0.0) for item in evidence},
        embedding_model="unit-test/3d",
    )
    promoted = [
        item for item in discovery.novelty_candidates if item.status == "promoted"
    ]
    pending = [
        item for item in discovery.novelty_candidates if item.status == "pending"
    ]

    assert len(promoted) == 2
    assert len(pending) == 1
    assert len({item.cluster_id for item in promoted}) == 1
    dynamic = next(item for item in discovery.definitions if item.created_by != "seed")
    assert len(dynamic.embedding) == 3


def test_parent_and_child_topics_produce_one_role_capability() -> None:
    evidence = (
        _evidence(
            "hashbrown-package",
            title="hashbrown hash table data structure",
            source="crates",
            role="package_adoption",
            entity="hashbrown",
        ),
        _evidence(
            "hashbrown-project",
            title="hashbrown hash table data structure",
            entity="rust-lang/hashbrown",
        ),
    )
    discovery = discover_topics(evidence, now=NOW)
    signals = build_trend_signals(evidence, now=NOW, discovery_report=discovery)

    impacts = assess_role_impacts(signals, role_name="Backend Engineer")

    assert {item.parent_topic_id for item in signals} >= {
        "domain_systems",
        "rust_systems_engineering",
    }
    assert len(impacts) == 1
    assert impacts[0].capability_id == "cap_rust_backend_engineering"
    assert "hierarchical_topic_capability_deduplicated" in impacts[0].reason_codes
    assert assess_role_impacts(signals, role_name="Frontend Engineer") == ()


def test_dynamic_ai_product_does_not_apply_to_a_normal_java_crud_job() -> None:
    evidence = _evidence(
        "foolm",
        title="FooLM model inference serving released",
        body="FooLM released with high throughput model inference serving",
        entity="openai/foolm",
    )
    discovery = discover_topics((evidence,), now=NOW)
    candidate = next(
        item for item in discovery.definitions if item.created_by != "seed"
    )
    signal = replace(
        next(
            item
            for item in build_trend_signals(
                (evidence,),
                now=NOW,
                discovery_report=discovery,
            )
            if item.topic_id == candidate.topic_id
        ),
        lifecycle_state="rising",
        confidence=0.90,
    )
    ordinary_payload = {
        "definition": {"text": "负责 Java 企业业务系统与 CRUD 开发"},
        "skills": [{"name": "Java"}, {"name": "Spring Boot"}],
        "responsibilities": [{"text": "实现订单接口和业务流程"}],
        "application_scenarios": [{"text": "企业后台管理系统"}],
    }
    ai_payload = {
        "definition": {"text": "负责 Java 大模型推理服务集成与稳定性治理"},
        "skills": [{"name": "Java"}, {"name": "LLM 服务集成"}],
        "responsibilities": [{"text": "实现模型推理服务接入与鉴权"}],
        "application_scenarios": [{"text": "企业私有化大模型推理"}],
    }

    ordinary = match_job_trends(
        role_name="Java开发工程师",
        role_field="software_development",
        payload=ordinary_payload,
        signals=(signal,),
    )
    relevant = match_job_trends(
        role_name="Java开发工程师",
        role_field="software_development",
        payload=ai_payload,
        signals=(signal,),
    )

    assert signal.parent_topic_id == "llm_inference_infrastructure"
    assert ordinary == ()
    assert len(relevant) == 1
    assert relevant[0].capability_id == "cap_llm_service_integration"
    assert relevant[0].matched_skills == ("LLM 服务集成",)


def test_dynamic_topics_become_dormant_after_persistent_decline() -> None:
    evidence = _evidence(
        "amberflux",
        title="AmberFlux released with quantum lattice architecture",
        entity="openai/amberflux",
    )
    discovery = discover_topics((evidence,), now=NOW)
    signal = build_trend_signals(
        (evidence,),
        now=NOW,
        discovery_report=discovery,
    )[0]
    established = replace(
        signal,
        lifecycle_state="established",
        quarterly_score=0.9,
        monthly_score=0.8,
        confidence=0.9,
    )

    declining = build_trend_signals(
        (),
        now=NOW + timedelta(days=30),
        previous_signals=(established,),
        definitions=discovery.definitions,
    )[0]
    dormant = build_trend_signals(
        (),
        now=NOW + timedelta(days=60),
        previous_signals=(declining,),
        definitions=discovery.definitions,
    )[0]

    assert declining.lifecycle_state == "declining"
    assert dormant.lifecycle_state == "dormant"
    assert "dynamic_topic_retained_for_future_reactivation" in dormant.reason_codes


def test_interpretable_trend_score_exposes_novelty_and_source_quality() -> None:
    evidence = _evidence(
        "amberflux",
        title="AmberFlux released with quantum lattice architecture",
        entity="openai/amberflux",
        metrics={"stars_today": 350},
    )

    signal = build_trend_signals((evidence,), now=NOW)[0]
    scores = signal.score_breakdown.to_dict()

    assert set(scores) == {
        "volume_score",
        "velocity_score",
        "acceleration_score",
        "source_diversity_score",
        "engagement_score",
        "novelty_score",
        "persistence_score",
        "source_quality_score",
        "total_score",
    }
    assert scores["novelty_score"] > 0
    assert scores["source_quality_score"] > 0
    assert scores["engagement_score"] > 0
