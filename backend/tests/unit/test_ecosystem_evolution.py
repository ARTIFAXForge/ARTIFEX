"""Effect-first tests for developer-ecosystem capability evolution."""

from __future__ import annotations

from dataclasses import replace
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace

from artifex.evolution.capability_engine import analyze_role_capabilities
from artifex.evolution.capability_schema import (
    ExtractionCohort,
    PostingObservation,
    SkillObservation,
    WindowStats,
)
from artifex.evolution.ecosystem_engine import (
    assess_role_impacts,
    build_trend_signals,
)
from artifex.evolution.ecosystem_schema import EcosystemEvidence
from artifex.evolution.ecosystem_topics import (
    RoleImpactRule,
    TopicDefinition,
    match_topic_definitions,
    resolve_role_family,
    select_change_type,
)
from artifex.evolution.hybrid_engine import combine_ecosystem_with_jd_analysis


NOW = datetime(2026, 8, 25, tzinfo=UTC)
COHORT = ExtractionCohort(
    model_name="fixture-model",
    prompt_version="fixture-prompt",
    schema_version="fixture-schema",
    normalizer_version="fixture-normalizer",
)


def _evidence(
    *,
    source_type: str,
    source_role: str,
    item: str,
    entity: str,
    text: str,
    window: str = "monthly",
    rank: int = 1,
    age_days: int = 5,
    metric: int = 500,
) -> EcosystemEvidence:
    return EcosystemEvidence(
        source_type=source_type,  # type: ignore[arg-type]
        source_role=source_role,  # type: ignore[arg-type]
        source_item_id=item,
        url=f"https://example.com/{source_type}/{item}",
        title=text,
        raw_text=f"{text}; production engineering discussion for {entity}",
        published_at=NOW - timedelta(days=age_days),
        collected_at=NOW,
        time_window=window,  # type: ignore[arg-type]
        rank=rank,
        metrics={"engagement": metric},
        canonical_entity=entity,
        entity_type="project",
        tags=("llm", "inference"),
        source_weight=0.9,
    )


def _inference_evidence() -> list[EcosystemEvidence]:
    return [
        _evidence(
            source_type="github",
            source_role="project_discovery",
            item="vllm-week",
            entity="vllm-project/vllm",
            text="vLLM high-throughput LLM inference server",
            window="weekly",
            metric=12_000,
        ),
        _evidence(
            source_type="hackernews",
            source_role="early_discussion",
            item="vllm-hn",
            entity="vllm-project/vllm",
            text="Deploying vLLM inference in production",
            window="weekly",
            metric=450,
        ),
        _evidence(
            source_type="devto",
            source_role="practitioner_adoption",
            item="sglang-practice",
            entity="sgl-project/sglang",
            text="SGLang production LLM inference deployment",
            window="monthly",
            age_days=18,
            metric=320,
        ),
        _evidence(
            source_type="npm",
            source_role="package_adoption",
            item="tensorrt-package",
            entity="nvidia/tensorrt-llm",
            text="TensorRT-LLM inference tooling",
            window="quarterly",
            age_days=45,
            metric=8_000,
        ),
        _evidence(
            source_type="stackoverflow",
            source_role="usage_confirmation",
            item="tensorrt-question",
            entity="nvidia/tensorrt-llm",
            text="Operating TensorRT-LLM inference servers",
            window="monthly",
            age_days=20,
            metric=80,
        ),
    ]


def test_reposts_of_one_project_are_one_event_and_not_a_rising_capability() -> None:
    rows = _inference_evidence()[:2]

    signal = build_trend_signals(rows, now=NOW)[0]

    assert signal.topic_id == "llm_inference_infrastructure"
    assert signal.independent_event_count == 1
    assert signal.entity_count == 1
    assert signal.source_count == 2
    assert signal.lifecycle_state == "emerging"
    assert not signal.robust_cross_source
    impact = assess_role_impacts(
        (signal,), role_name="MLOps Engineer", role_field="ai"
    )[0]
    assert not impact.publishable
    assert "independent_cross_source_support_low" in impact.reason_codes


def test_multi_entity_trend_updates_mlops_without_a_jd_hard_gate() -> None:
    signal = build_trend_signals(_inference_evidence(), now=NOW)[0]

    impact = assess_role_impacts(
        (signal,),
        role_name="MLOps Engineer",
        role_field="artificial_intelligence",
        jd_items=(),
    )[0]

    assert signal.lifecycle_state in {"rising", "established"}
    assert impact.capability_name == "模型服务与推理运维"
    assert impact.relation == "DIRECT"
    assert impact.jd_posting_count == 0
    assert impact.jd_confirmation_score == 0
    assert impact.publishable


def test_jd_counts_are_soft_confirmation_not_a_candidate_veto() -> None:
    signal = build_trend_signals(_inference_evidence(), now=NOW)[0]
    jd_item = SimpleNamespace(
        item_id="skill_vllm",
        name="vLLM",
        current=WindowStats(
            prevalence=0.30,
            posting_support_count=6,
            company_support_count=3,
            source_support_count=1,
        ),
    )

    without_jd = assess_role_impacts(
        (signal,), role_name="MLOps Engineer", jd_items=()
    )[0]
    with_small_jd = assess_role_impacts(
        (signal,), role_name="MLOps Engineer", jd_items=(jd_item,)
    )[0]

    assert without_jd.publishable
    assert with_small_jd.publishable
    assert with_small_jd.jd_posting_count == 6
    assert with_small_jd.jd_company_count == 3
    assert with_small_jd.jd_source_count == 1
    assert with_small_jd.confidence > without_jd.confidence


def test_role_family_transfer_does_not_require_current_skill_keyword() -> None:
    signal = build_trend_signals(_inference_evidence(), now=NOW)[0]
    unrelated_skills = tuple(
        SimpleNamespace(
            item_id=f"skill_{name}",
            name=name,
            current=WindowStats(prevalence=1.0),
        )
        for name in ("Java", "Spring", "MyBatis")
    )

    impact = assess_role_impacts(
        (signal,),
        role_name="运维研发工程师",
        jd_items=unrelated_skills,
    )[0]

    assert impact.capability_name == "AI 工作负载部署与运维"
    assert impact.jd_confirmation_score == 0
    assert impact.publishable
    assert "role_family_transfer_without_current_keyword" in impact.reason_codes


def test_direct_role_mapping_can_transfer_beyond_current_skill_wording() -> None:
    signal = build_trend_signals(_inference_evidence(), now=NOW)[0]
    application_skill = SimpleNamespace(
        item_id="skill_llm_application",
        name="大模型应用开发",
        current=WindowStats(prevalence=1.0),
    )

    impact = assess_role_impacts(
        (signal,),
        role_name="AI Agent 研发工程师",
        jd_items=(application_skill,),
    )[0]

    assert impact.capability_name == "LLM 推理优化"
    assert impact.jd_confirmation_score == 0
    assert impact.publishable
    assert "role_family_transfer_without_current_keyword" in impact.reason_codes


def test_search_role_can_publish_rag_transfer_without_existing_rag_keyword() -> None:
    evidence = tuple(
        replace(item, tags=("rag", "retrieval"))
        for item in (
            _evidence(
                source_type="github",
                source_role="project_discovery",
                item="rag-retrieval",
                entity="project/rag-retrieval",
                text="RAG retrieval augmented generation with vector database",
                window="weekly",
                metric=8_000,
            ),
            _evidence(
                source_type="devto",
                source_role="practitioner_adoption",
                item="rag-ranking",
                entity="practice/rag-ranking",
                text="RAG semantic retrieval and reranking in production",
                window="monthly",
                metric=500,
            ),
            _evidence(
                source_type="stackoverflow",
                source_role="usage_confirmation",
                item="rag-evaluation",
                entity="question/rag-evaluation",
                text="RAG vector retrieval evaluation and ranking",
                window="monthly",
                metric=120,
            ),
        )
    )
    signal = next(
        item
        for item in build_trend_signals(evidence, now=NOW)
        if item.topic_id == "retrieval_augmented_systems"
    )
    current_skills = tuple(
        SimpleNamespace(
            item_id=f"skill_{name}",
            name=name,
            current=WindowStats(prevalence=1.0),
        )
        for name in ("Python", "机器学习", "在线实验设计")
    )

    impact = assess_role_impacts(
        (signal,),
        role_name="资深搜索算法工程师",
        role_field="artificial_intelligence",
        jd_items=current_skills,
    )[0]

    assert impact.capability_name == "大模型增强检索与排序"
    assert impact.relation == "ADJACENT"
    assert impact.jd_confirmation_score == 0
    assert impact.publishable
    assert "role_family_transfer_without_current_keyword" in impact.reason_codes


def test_inference_trend_does_not_pollute_frontend_or_add_model_training() -> None:
    signal = build_trend_signals(_inference_evidence(), now=NOW)[0]

    frontend = assess_role_impacts((signal,), role_name="Frontend Engineer")
    devops = assess_role_impacts((signal,), role_name="DevOps Engineer")

    assert frontend == ()
    assert len(devops) == 1
    assert devops[0].capability_name == "AI 工作负载部署与运维"
    assert "训练" not in devops[0].capability_name
    assert "Prompt" not in devops[0].capability_name


def test_chinese_data_development_and_model_infra_roles_are_classified() -> None:
    assert resolve_role_family("数据开发工程师", "data_analytics") == "data_engineer"
    assert (
        resolve_role_family("大模型Infra工程师", "artificial_intelligence") == "mlops"
    )
    assert (
        resolve_role_family(
            "AI Agent 研发工程师(视频创作方向)", "artificial_intelligence"
        )
        == "ai_engineer"
    )
    assert resolve_role_family("AI Agent Engineer") == "ai_engineer"


def test_chinese_ai_coding_skill_confirms_established_ecosystem_trend() -> None:
    evidence = [
        _evidence(
            source_type=source_type,
            source_role=source_role,
            item=f"coding-{index}",
            entity=entity,
            text=label,
            window="quarterly",
            metric=12_000,
        )
        for index, (source_type, source_role, entity, label) in enumerate(
            (
                (
                    "github",
                    "project_discovery",
                    "openai/codex",
                    "OpenAI Codex coding agent",
                ),
                (
                    "devto",
                    "practitioner_adoption",
                    "anthropics/claude-code",
                    "Claude Code AI coding agent",
                ),
                (
                    "stackoverflow",
                    "usage_confirmation",
                    "github/copilot",
                    "GitHub Copilot AI pair programming",
                ),
                (
                    "npm",
                    "package_adoption",
                    "cursor/cursor",
                    "Cursor editor AI coding agent",
                ),
            )
        )
    ]
    signal = next(
        item
        for item in build_trend_signals(evidence, now=NOW)
        if item.topic_id == "ai_coding_workflows"
    )
    jd_item = SimpleNamespace(
        item_id="skill_ai_coding",
        name="AI辅助编程",
        current=WindowStats(
            prevalence=0.75,
            posting_support_count=1,
            company_support_count=0,
            source_support_count=1,
        ),
        evidence_ids=("jd_evidence_1",),
        source_posting_ids=("posting_1",),
    )

    impact = assess_role_impacts(
        (signal,),
        role_name="后端开发工程师",
        jd_items=(jd_item,),
    )[0]

    assert signal.lifecycle_state == "established"
    assert impact.jd_posting_count == 1
    assert impact.jd_confirmation_score >= 0.50
    assert impact.publishable

    stable_impact = assess_role_impacts(
        (replace(signal, lifecycle_state="stable"),),
        role_name="后端开发工程师",
        jd_items=(jd_item,),
    )[0]
    assert stable_impact.lifecycle_state == "stable"
    assert stable_impact.publishable
    assert impact.jd_evidence_ids == ("jd_evidence_1",)


def test_agent_protocol_trend_has_no_devops_model_rnd_side_effect() -> None:
    rows = [
        _evidence(
            source_type="github",
            source_role="project_discovery",
            item="mcp-server",
            entity="modelcontextprotocol/servers",
            text="Model Context Protocol MCP servers for LLM agents",
            window="quarterly",
        ),
        _evidence(
            source_type="devto",
            source_role="practitioner_adoption",
            item="langgraph-practice",
            entity="langchain-ai/langgraph",
            text="LangGraph agent orchestration in production",
            window="monthly",
        ),
        _evidence(
            source_type="stackoverflow",
            source_role="usage_confirmation",
            item="a2a-question",
            entity="google/a2a",
            text="Agent2Agent A2A protocol integration for LLM agents",
            window="monthly",
        ),
    ]
    signal = build_trend_signals(rows, now=NOW)[0]

    assert assess_role_impacts((signal,), role_name="DevOps Engineer") == ()
    backend = assess_role_impacts((signal,), role_name="Backend Engineer")
    assert backend[0].capability_name == "Agent 工具与服务集成"
    assert not backend[0].publishable
    assert "jd_confirmation_low" in backend[0].reason_codes

    actual_agent_skill = SimpleNamespace(
        item_id="skill_agent_orchestration",
        name="Agent 编排与执行",
        current=WindowStats(prevalence=0.60, posting_support_count=1),
    )
    relevant_backend = assess_role_impacts(
        (signal,),
        role_name="Backend Engineer",
        jd_items=(actual_agent_skill,),
    )

    assert relevant_backend[0].jd_confirmation_score >= 0.35
    assert relevant_backend[0].publishable


def test_one_short_lived_frontend_library_does_not_create_a_topic() -> None:
    row = _evidence(
        source_type="github",
        source_role="project_discovery",
        item="pretty-button",
        entity="example/pretty-button",
        text="PrettyButton React UI library reached 30k stars today",
        window="daily",
        metric=30_000,
    )

    signals = build_trend_signals((row,), now=NOW)

    assert signals == ()


def test_huggingface_model_compatibility_tag_is_not_inference_platform_adoption() -> (
    None
):
    row = replace(
        _evidence(
            source_type="huggingface",
            source_role="ai_ecosystem",
            item="model-release",
            entity="example/new-model-gguf",
            text="Example New Model GGUF release",
        ),
        title="example/new-model-gguf",
        raw_text="example/new-model-gguf; text-generation; llama.cpp; ollama",
        entity_type="model",
        tags=("text-generation", "llama.cpp", "ollama"),
    )

    assert match_topic_definitions(row) == ()


def test_repository_built_with_claude_code_is_not_ai_coding_trend_event() -> None:
    incidental = replace(
        _evidence(
            source_type="github",
            source_role="project_discovery",
            item="adhd-app",
            entity="example/i-have-adhd",
            text="example/i-have-adhd",
        ),
        title="example/i-have-adhd",
        raw_text="A personal ADHD application built with Claude Code",
        tags=("typescript",),
    )
    primary = replace(
        incidental,
        source_item_id="codex",
        canonical_entity="openai/codex",
        title="openai/codex",
        raw_text="OpenAI Codex coding agent",
    )

    assert match_topic_definitions(incidental) == ()
    assert [item.topic_id for item in match_topic_definitions(primary)] == [
        "ai_coding_workflows"
    ]


def test_homebrew_ai_coding_formula_requires_its_own_tool_identity() -> None:
    incidental = replace(
        _evidence(
            source_type="homebrew",
            source_role="package_adoption",
            item="ripgrep",
            entity="ripgrep",
            text="ripgrep",
        ),
        title="ripgrep",
        raw_text="ripgrep; dependency used by the OpenCode coding agent",
        tags=("homebrew",),
        entity_type="package",
    )
    primary = replace(
        incidental,
        source_item_id="30d:anomalyco/tap/opencode",
        canonical_entity="anomalyco/tap/opencode",
        title="anomalyco/tap/opencode",
        raw_text="anomalyco/tap/opencode; Homebrew formula; 30-day install count 88,314",
    )

    assert match_topic_definitions(incidental) == ()
    assert [item.topic_id for item in match_topic_definitions(primary)] == [
        "ai_coding_workflows"
    ]


def test_aliases_do_not_match_across_word_boundaries_or_negative_telemetry() -> None:
    chauffeur = replace(
        _evidence(
            source_type="lobsters",
            source_role="early_discussion",
            item="chauffeur",
            entity="article/chauffeur",
            text="AI and Chauffeur Knowledge",
        ),
        raw_text="AI and Chauffeur Knowledge; vibecoding",
        tags=("vibecoding",),
    )
    no_telemetry = replace(
        _evidence(
            source_type="github",
            source_role="project_discovery",
            item="mouse-driver",
            entity="example/mouse-driver",
            text="Local mouse driver",
        ),
        raw_text="No account and no telemetry; written in Rust",
        tags=("rust",),
    )

    assert match_topic_definitions(chauffeur) == ()
    assert match_topic_definitions(no_telemetry) == ()


def test_package_compatibility_is_not_framework_adoption_and_plugins_deduplicate() -> (
    None
):
    iron_session = replace(
        _evidence(
            source_type="npm",
            source_role="package_adoption",
            item="iron-session",
            entity="iron-session",
            text="iron-session",
        ),
        raw_text="Secure session library; security next.js node.js",
        tags=("security", "next.js"),
        entity_type="package",
    )
    generic_crate = replace(
        _evidence(
            source_type="crates",
            source_role="package_adoption",
            item="cc",
            entity="cc",
            text="cc",
        ),
        raw_text="Rust crate for Cargo build scripts and native C compilation",
        tags=("rust",),
        entity_type="package",
    )
    vite_plugins = tuple(
        replace(
            _evidence(
                source_type="npm",
                source_role="package_adoption",
                item=f"vite-plugin-{index}",
                entity=f"vite-plugin-{index}",
                text=f"vite-plugin-{index}",
                window="monthly",
            ),
            raw_text=f"vite-plugin-{index}; Vite plugin for developer tooling",
            entity_type="package",
        )
        for index in range(3)
    )

    assert match_topic_definitions(iron_session) == ()
    assert match_topic_definitions(generic_crate) == ()
    signal = build_trend_signals(vite_plugins, now=NOW)[0]
    assert signal.topic_id == "frontend_application_architecture"
    assert signal.independent_event_count == 1
    assert signal.lifecycle_state == "emerging"


def test_rust_is_not_automatically_required_for_every_backend_role() -> None:
    rows = [
        replace(
            _evidence(
                source_type="github",
                source_role="project_discovery",
                item="rustlang",
                entity="rust-lang/rust",
                text="Rust language systems programming",
                window="quarterly",
            ),
            tags=("rust", "systems"),
        ),
        replace(
            _evidence(
                source_type="crates",
                source_role="package_adoption",
                item="tokio",
                entity="tokio-rs/tokio",
                text="Tokio Rust async runtime adoption",
                window="monthly",
            ),
            tags=("rust", "async"),
        ),
        replace(
            _evidence(
                source_type="stackoverflow",
                source_role="usage_confirmation",
                item="axum",
                entity="tokio-rs/axum",
                text="Axum Rust backend engineering questions",
                window="monthly",
            ),
            tags=("rust", "axum"),
        ),
    ]
    signal = build_trend_signals(rows, now=NOW)[0]

    backend = assess_role_impacts((signal,), role_name="Backend Engineer")[0]
    embedded = assess_role_impacts((signal,), role_name="Embedded Engineer")[0]

    assert not backend.publishable
    assert "jd_confirmation_low" in backend.reason_codes
    assert embedded.relation == "DIRECT"


def test_change_model_supports_replace_merge_split_and_decline() -> None:
    rule = RoleImpactRule(
        role_family="data_engineer",
        capability_id="cap_new",
        capability_name="New",
        relation="DIRECT",
        usage_scenario="scenario",
        responsibility="responsibility",
        relevance_score=0.9,
    )
    definition = TopicDefinition(
        topic_id="transition",
        topic_name="Transition",
        capability_id="cap_new",
        capability_name="New",
        aliases=("newtech",),
        impacts=(rule,),
        replaces_capability_ids=("cap_old",),
        merges_capability_ids=("cap_a", "cap_b"),
        splits_capability_ids=("cap_monolith",),
    )

    assert select_change_type(
        lifecycle_state="rising",
        capability_id="cap_new",
        previous_capability_ids=frozenset({"cap_old"}),
        definition=definition,
    ) == ("REPLACE", ("cap_old",))
    assert select_change_type(
        lifecycle_state="stable",
        capability_id="cap_new",
        previous_capability_ids=frozenset({"cap_old"}),
        definition=definition,
    ) == ("REPLACE", ("cap_old",))
    assert select_change_type(
        lifecycle_state="established",
        capability_id="cap_new",
        previous_capability_ids=frozenset({"cap_a", "cap_b"}),
        definition=definition,
    ) == ("MERGE", ("cap_a", "cap_b"))
    assert select_change_type(
        lifecycle_state="rising",
        capability_id="cap_new",
        previous_capability_ids=frozenset({"cap_monolith"}),
        definition=definition,
    ) == ("SPLIT", ("cap_monolith",))
    assert (
        select_change_type(
            lifecycle_state="declining",
            capability_id="cap_new",
            previous_capability_ids=frozenset({"cap_new"}),
            definition=TopicDefinition(
                topic_id="decline",
                topic_name="Decline",
                capability_id="cap_new",
                capability_name="New",
                aliases=("newtech",),
                impacts=(rule,),
            ),
        )[0]
        == "DOWNGRADE"
    )
    assert (
        select_change_type(
            lifecycle_state="obsolete",
            capability_id="cap_new",
            previous_capability_ids=frozenset({"cap_new"}),
            definition=TopicDefinition(
                topic_id="obsolete",
                topic_name="Obsolete",
                capability_id="cap_new",
                capability_name="New",
                aliases=("newtech",),
                impacts=(rule,),
            ),
        )[0]
        == "REMOVE"
    )


def test_established_topic_needs_two_complete_quiet_scans_before_removal() -> None:
    established = replace(
        build_trend_signals(_inference_evidence(), now=NOW)[0],
        lifecycle_state="established",
        confidence=0.90,
    )

    first_quiet = build_trend_signals((), now=NOW, previous_signals=(established,))[0]
    second_quiet = build_trend_signals(
        (),
        now=NOW + timedelta(days=1),
        previous_signals=(first_quiet,),
    )[0]

    assert first_quiet.lifecycle_state == "declining"
    assert first_quiet.reason_codes == ("quarterly_signal_collapsed",)
    assert first_quiet.evidence_ids == established.evidence_ids
    downgrade = assess_role_impacts(
        (first_quiet,),
        role_name="MLOps Engineer",
        previous_capability_ids=("cap_model_serving_operations",),
    )[0]
    assert downgrade.change_type == "DOWNGRADE"
    assert downgrade.publishable

    assert second_quiet.lifecycle_state == "obsolete"
    removal = assess_role_impacts(
        (second_quiet,),
        role_name="MLOps Engineer",
        previous_capability_ids=("cap_model_serving_operations",),
    )[0]
    assert removal.change_type == "REMOVE"
    assert removal.publishable


def test_source_failure_freezes_established_topic_instead_of_declining() -> None:
    established = replace(
        build_trend_signals(_inference_evidence(), now=NOW)[0],
        lifecycle_state="established",
        confidence=0.90,
    )

    frozen = build_trend_signals(
        (),
        now=NOW + timedelta(days=1),
        previous_signals=(established,),
        unavailable_source_types=("github",),
    )[0]

    assert frozen.lifecycle_state == "established"
    assert "source_coverage_incomplete" in frozen.reason_codes


def test_partial_topic_modeling_freezes_unobserved_previous_topic() -> None:
    established = replace(
        build_trend_signals(_inference_evidence(), now=NOW)[0],
        lifecycle_state="established",
        confidence=0.90,
    )

    frozen = build_trend_signals(
        (),
        now=NOW + timedelta(days=1),
        previous_signals=(established,),
        freeze_unobserved_topics=True,
    )[0]

    assert frozen.lifecycle_state == "established"
    assert frozen.confidence == established.confidence
    assert "topic_modeling_incomplete" in frozen.reason_codes


def _small_jd_analysis(role_name: str):
    observations = tuple(
        PostingObservation(
            posting_id=f"posting-{index}",
            role_id="role-target",
            role_name=role_name,
            parent_role_id=None,
            published_at=(
                datetime(2026, 1, 10, tzinfo=UTC)
                if index == 0
                else datetime(2026, 7, 10, tzinfo=UTC)
            ),
            collected_at=NOW,
            source_id="single-source",
            source_weight=1.0,
            company=f"company-{index}",
            content_hash=f"hash-{index}",
            role_confidence=0.95,
            cohort=COHORT,
            skills=(),
            title=role_name,
        )
        for index in range(2)
    )
    return analyze_role_capabilities(
        observations,
        role_id="role-target",
        role_name=role_name,
        baseline_start=datetime(2026, 1, 1, tzinfo=UTC),
        baseline_end=datetime(2026, 3, 31, tzinfo=UTC),
        current_start=datetime(2026, 6, 1, tzinfo=UTC),
        current_end=datetime(2026, 8, 24, 23, 59, tzinfo=UTC),
    )


def test_two_jds_are_not_blocked_by_count_company_or_source_gates() -> None:
    jd_analysis = _small_jd_analysis("MLOps Engineer")
    signal = build_trend_signals(_inference_evidence(), now=NOW)[0]

    hybrid = combine_ecosystem_with_jd_analysis(
        jd_analysis,
        topic_signals=(signal,),
        role_field="artificial_intelligence",
    )

    assert jd_analysis.diagnostics.ready
    assert hybrid.diagnostics.ready
    assert hybrid.diagnostics.jd_ready is True
    assert hybrid.diagnostics.ecosystem_ready
    assert hybrid.diagnostics.evidence_mode == "hybrid"
    candidate = next(
        item for item in hybrid.items if item.item_id == "cap_model_serving_operations"
    )
    assert candidate.publishable
    assert candidate.evidence_ids
    assert candidate.jd_confirmation is not None
    assert candidate.jd_confirmation["role"] == "lagging_confirmation_signal"
    assert len(hybrid.profile_hash) == 64


def test_stable_trend_with_strong_jd_confirmation_remains_a_common_capability() -> None:
    jd_analysis = _small_jd_analysis("MLOps Engineer")
    signal = replace(
        build_trend_signals(_inference_evidence(), now=NOW)[0],
        lifecycle_state="stable",
    )
    jd_confirmation = SimpleNamespace(
        item_id="skill_vllm",
        name="vLLM",
        current=WindowStats(
            prevalence=0.70,
            posting_support_count=8,
            company_support_count=5,
            source_support_count=2,
        ),
        evidence_ids=("confirmed_jd_evidence",),
        source_posting_ids=("confirmed_posting",),
    )

    hybrid = combine_ecosystem_with_jd_analysis(
        jd_analysis,
        topic_signals=(signal,),
        jd_confirmation_items=(jd_confirmation,),
    )
    capability = next(
        item for item in hybrid.items if item.item_id == "cap_model_serving_operations"
    )

    assert capability.trend_state == "stable"
    assert capability.requirement_level == "common"
    assert capability.publishable
    assert "confirmed_jd_evidence" in capability.evidence_ids


def test_irrelevant_ecosystem_topic_does_not_create_role_candidate() -> None:
    jd_analysis = _small_jd_analysis("Frontend Engineer")
    signal = build_trend_signals(_inference_evidence(), now=NOW)[0]

    hybrid = combine_ecosystem_with_jd_analysis(
        jd_analysis,
        topic_signals=(signal,),
    )

    assert hybrid.diagnostics.ready
    assert not hybrid.diagnostics.ecosystem_ready
    assert hybrid.diagnostics.ecosystem_candidate_count == 0


def test_emerging_single_project_is_visible_but_cannot_publish() -> None:
    jd_analysis = _small_jd_analysis("MLOps Engineer")
    signal = build_trend_signals(_inference_evidence()[:2], now=NOW)[0]

    hybrid = combine_ecosystem_with_jd_analysis(
        jd_analysis,
        topic_signals=(signal,),
    )

    assert hybrid.diagnostics.ready
    assert hybrid.diagnostics.ecosystem_candidate_count == 1
    candidate = next(
        item for item in hybrid.items if item.item_id == "cap_model_serving_operations"
    )
    assert candidate.trend_state == "emerging"
    assert not candidate.publishable


def test_single_current_jd_can_confirm_trend_without_comparative_jd_readiness() -> None:
    observation = PostingObservation(
        posting_id="posting-current",
        role_id="role-target",
        role_name="MLOps Engineer",
        parent_role_id=None,
        published_at=datetime(2026, 7, 10, tzinfo=UTC),
        collected_at=NOW,
        source_id="single-source",
        source_weight=1.0,
        company="one-company",
        content_hash="single-current-hash",
        role_confidence=0.95,
        cohort=COHORT,
        skills=(
            SkillObservation(
                skill_id="skill_vllm",
                skill_name="vLLM",
                confidence=0.95,
                requirement_type="required",
                evidence_ids=("jd_evidence_1",),
            ),
        ),
        title="MLOps Engineer",
    )
    parameters = {
        "role_id": "role-target",
        "role_name": "MLOps Engineer",
        "baseline_start": datetime(2026, 1, 1, tzinfo=UTC),
        "baseline_end": datetime(2026, 3, 31, tzinfo=UTC),
        "current_start": datetime(2026, 6, 1, tzinfo=UTC),
        "current_end": datetime(2026, 8, 24, 23, 59, tzinfo=UTC),
    }
    jd_analysis = analyze_role_capabilities((observation,), **parameters)
    confirmation = analyze_role_capabilities(
        (observation,),
        **parameters,
        preferred_cohort=COHORT,
    )
    signal = build_trend_signals(_inference_evidence(), now=NOW)[0]

    hybrid = combine_ecosystem_with_jd_analysis(
        jd_analysis,
        topic_signals=(signal,),
        jd_confirmation_items=confirmation.items,
    )

    candidate = next(
        item for item in hybrid.items if item.item_id == "cap_model_serving_operations"
    )
    assert not jd_analysis.diagnostics.ready
    assert not hybrid.diagnostics.jd_ready
    assert hybrid.diagnostics.ecosystem_ready
    assert candidate.publishable
    assert candidate.jd_confirmation is not None
    assert candidate.jd_confirmation["posting_count"] == 1
    assert "jd_evidence_1" in candidate.evidence_ids
