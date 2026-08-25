#!/usr/bin/env python3
"""Reproducible old-vs-new, negative-case, and temporal replay evaluation.

The replay evidence is an explicitly curated engineering fixture.  It is not
presented as live-market ground truth.  Use ``evaluate_ecosystem_trends.py`` or
``run_ecosystem_trend_scan.py`` for live public-source measurements.
"""

from __future__ import annotations

import argparse
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
import json
from statistics import mean
from time import perf_counter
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
from artifex.evolution.hybrid_engine import combine_ecosystem_with_jd_analysis


NOW = datetime(2026, 8, 25, tzinfo=UTC)
BASELINE_START = NOW - timedelta(days=180)
BASELINE_END = NOW - timedelta(days=91)
CURRENT_START = NOW - timedelta(days=90)
CURRENT_END = NOW
COHORT = ExtractionCohort(
    model_name="replay-fixture-model",
    prompt_version="replay-fixture-prompt",
    schema_version="replay-fixture-schema",
    normalizer_version="replay-fixture-normalizer",
)
ROLES = (
    "Backend Engineer",
    "Frontend Engineer",
    "DevOps Engineer",
    "MLOps Engineer",
    "AI Engineer",
    "Data Engineer",
    "Data Analyst",
    "Cybersecurity Engineer",
    "Embedded Engineer",
    "Cloud Architect",
)


@dataclass(frozen=True, slots=True)
class TopicFixture:
    topic_id: str
    aliases: tuple[tuple[str, str], ...]


TOPIC_FIXTURES = (
    TopicFixture(
        "llm_inference_infrastructure",
        (
            ("vllm-project/vllm", "vLLM high-throughput LLM inference serving"),
            ("sgl-project/sglang", "SGLang production LLM inference serving"),
            ("nvidia/tensorrt-llm", "TensorRT-LLM model inference deployment"),
            ("huggingface/tgi", "Text Generation Inference production server"),
        ),
    ),
    TopicFixture(
        "agent_interoperability",
        (
            ("modelcontextprotocol/servers", "Model Context Protocol MCP server"),
            ("langchain-ai/langgraph", "LangGraph agent orchestration"),
            ("google/a2a", "Agent2Agent A2A protocol integration"),
            ("microsoft/autogen", "AutoGen LLM agent orchestration"),
        ),
    ),
    TopicFixture(
        "retrieval_augmented_systems",
        (
            ("qdrant/qdrant", "Qdrant vector database for RAG retrieval"),
            ("pgvector/pgvector", "pgvector retrieval augmented generation"),
            ("milvus-io/milvus", "Milvus vector database production retrieval"),
            ("weaviate/weaviate", "Weaviate vector database hybrid search"),
        ),
    ),
    TopicFixture(
        "modern_data_processing",
        (
            ("apache/iceberg", "Apache Iceberg lakehouse table format"),
            ("delta-io/delta", "Delta Lake modern data processing"),
            ("apache/flink", "Apache Flink streaming data engineering"),
            ("duckdb/duckdb", "DuckDB modern data stack analytics"),
        ),
    ),
    TopicFixture(
        "software_supply_chain_security",
        (
            ("sigstore/cosign", "Sigstore Cosign supply chain signing"),
            ("slsa-framework/slsa", "SLSA software supply chain security"),
            ("aquasecurity/trivy", "Trivy SBOM and supply chain scanning"),
            ("spdx/tools", "Software bill of materials SBOM production workflow"),
        ),
    ),
    TopicFixture(
        "rust_systems_engineering",
        (
            ("rust-lang/rust", "Rust language systems programming"),
            ("tokio-rs/tokio", "Tokio Rust async runtime adoption"),
            ("tokio-rs/axum", "Axum Rust backend framework"),
            ("rust-embedded/wg", "Embedded Rust production engineering"),
        ),
    ),
    TopicFixture(
        "edge_ai",
        (
            ("tensorflow/tflite-micro", "TensorFlow Lite Micro TinyML"),
            ("edge-ai/onnx-mobile", "ONNX Runtime Mobile edge AI"),
            ("tinyml/foundation", "TinyML edge AI production deployment"),
            ("embedded/edge-model", "Edge AI model quantization on devices"),
        ),
    ),
    TopicFixture(
        "frontend_application_architecture",
        (
            ("vercel/next.js", "Next.js React Server Components architecture"),
            ("sveltejs/kit", "SvelteKit frontend application architecture"),
            ("nuxt/nuxt", "Nuxt server components frontend architecture"),
            ("withastro/astro", "Islands architecture for frontend applications"),
        ),
    ),
    TopicFixture(
        "ai_coding_workflows",
        (
            ("openai/codex", "OpenAI Codex coding agent"),
            ("anthropics/claude-code", "Claude Code AI coding agent"),
            ("github/copilot", "GitHub Copilot AI pair programming"),
            ("cursor/cursor", "Cursor editor AI coding agent"),
        ),
    ),
)

SOURCE_PATTERN = (
    ("github", "project_discovery"),
    ("devto", "practitioner_adoption"),
    ("stackoverflow", "usage_confirmation"),
    ("hackernews", "early_discussion"),
)

# This is an acceptance contract for the curated fixture, not a claimed market
# label set.  It intentionally covers all ten requested role families.
EXPECTED_PUBLISHABLE = frozenset(
    {
        ("Backend Engineer", "cap_agent_tool_integration"),
        ("Backend Engineer", "cap_vector_retrieval_integration"),
        ("Frontend Engineer", "cap_frontend_application_architecture"),
        ("DevOps Engineer", "cap_ai_workload_operations"),
        ("DevOps Engineer", "cap_secure_software_delivery"),
        ("MLOps Engineer", "cap_model_serving_operations"),
        ("AI Engineer", "cap_llm_inference_optimization"),
        ("AI Engineer", "cap_agent_system_engineering"),
        ("AI Engineer", "cap_retrieval_augmented_systems"),
        ("AI Engineer", "cap_edge_model_optimization"),
        ("Data Engineer", "cap_embedding_data_pipeline"),
        ("Data Engineer", "cap_modern_data_processing"),
        ("Data Analyst", "cap_lakehouse_analytics"),
        ("Cybersecurity Engineer", "cap_software_supply_chain_security"),
        ("Cybersecurity Engineer", "cap_memory_safe_systems"),
        ("Embedded Engineer", "cap_embedded_rust"),
        ("Embedded Engineer", "cap_edge_ai_deployment"),
        ("Cloud Architect", "cap_ai_infrastructure_architecture"),
        ("Cloud Architect", "cap_cloud_supply_chain_governance"),
    }
)

FORBIDDEN = frozenset(
    {
        ("Frontend Engineer", "cap_llm_inference_optimization"),
        ("Frontend Engineer", "cap_model_serving_operations"),
        ("Frontend Engineer", "cap_rust_backend_engineering"),
        ("DevOps Engineer", "cap_agent_system_engineering"),
        ("DevOps Engineer", "cap_llm_inference_optimization"),
        ("DevOps Engineer", "cap_ai_assisted_development"),
        ("Backend Engineer", "cap_rust_backend_engineering"),
        ("Backend Engineer", "cap_ai_assisted_development"),
    }
)


def _evidence_for_topic(
    fixture: TopicFixture,
    *,
    now: datetime = NOW,
    limit: int | None = None,
) -> tuple[EcosystemEvidence, ...]:
    aliases = fixture.aliases[:limit]
    values: list[EcosystemEvidence] = []
    for index, (entity, text) in enumerate(aliases):
        source_type, source_role = SOURCE_PATTERN[index % len(SOURCE_PATTERN)]
        age_days = (2, 12, 38, 70)[index % 4]
        window = ("weekly", "monthly", "quarterly", "quarterly")[index % 4]
        values.append(
            EcosystemEvidence(
                source_type=source_type,  # type: ignore[arg-type]
                source_role=source_role,  # type: ignore[arg-type]
                source_item_id=f"{fixture.topic_id}-{index}",
                url=f"https://fixture.invalid/{fixture.topic_id}/{index}",
                title=text,
                raw_text=f"{text}; production engineering adoption for {entity}",
                published_at=now - timedelta(days=age_days),
                collected_at=now,
                time_window=window,  # type: ignore[arg-type]
                rank=index + 1,
                metrics={"engagement": 2000 - index * 250},
                canonical_entity=entity,
                entity_type="project",
                tags=(fixture.topic_id, "production"),
                source_weight=0.9,
            )
        )
    return tuple(values)


def _all_evidence() -> tuple[EcosystemEvidence, ...]:
    values = tuple(
        item for fixture in TOPIC_FIXTURES for item in _evidence_for_topic(fixture)
    )
    # A one-day React component burst must remain outside the stable topic pool.
    noise = EcosystemEvidence(
        source_type="github",
        source_role="project_discovery",
        source_item_id="pretty-button",
        url="https://fixture.invalid/noise/pretty-button",
        title="PrettyButton React UI library reached 30k stars today",
        raw_text="A newly launched visual button component library",
        published_at=NOW - timedelta(days=1),
        collected_at=NOW,
        time_window="daily",
        rank=1,
        metrics={"stars": 30_000},
        canonical_entity="fixture/pretty-button",
        entity_type="project",
        tags=("react", "ui"),
        source_weight=0.9,
    )
    return (*values, noise)


def _small_mlops_jd() -> tuple[PostingObservation, ...]:
    skill = SkillObservation(
        skill_id="skill_vllm",
        skill_name="vLLM",
        confidence=0.95,
        requirement_type="required",
        evidence_ids=("jd_evidence_vllm",),
    )
    baseline = tuple(
        PostingObservation(
            posting_id=f"posting_mlops_baseline_{index}",
            role_id="role_mlops_engineer",
            role_name="MLOps Engineer",
            parent_role_id=None,
            published_at=BASELINE_START + timedelta(days=index * 20),
            collected_at=BASELINE_START + timedelta(days=index * 20, hours=1),
            source_id="jd_source_1",
            source_weight=1.0,
            company=f"baseline_company_{index}",
            content_hash=f"mlops_baseline_hash_{index}",
            role_confidence=0.95,
            cohort=COHORT,
            skills=(),
            title="MLOps Engineer",
        )
        for index in range(3)
    )
    current = tuple(
        PostingObservation(
            posting_id=f"posting_mlops_{index}",
            role_id="role_mlops_engineer",
            role_name="MLOps Engineer",
            parent_role_id=None,
            published_at=CURRENT_START + timedelta(days=index * 5),
            collected_at=CURRENT_START + timedelta(days=index * 5, hours=1),
            source_id="jd_source_1",
            source_weight=1.0,
            company=f"company_{index % 3}",
            content_hash=f"mlops_hash_{index}",
            role_confidence=0.95,
            cohort=COHORT,
            skills=(skill,),
            title="MLOps Engineer",
        )
        for index in range(6)
    )
    return (*baseline, *current)


def _old_analysis(role: str):
    observations = _small_mlops_jd() if role == "MLOps Engineer" else ()
    return analyze_role_capabilities(
        observations,
        role_id="role_" + role.casefold().replace(" ", "_"),
        role_name=role,
        baseline_start=BASELINE_START,
        baseline_end=BASELINE_END,
        current_start=CURRENT_START,
        current_end=CURRENT_END,
    )


def _backend_agent_confirmation() -> SimpleNamespace:
    """An adjacent capability needs an actual role-context bridge."""

    return SimpleNamespace(
        item_id="skill_backend_agent_orchestration",
        name="Agent 编排与工具集成",
        current=WindowStats(
            prevalence=1.0,
            posting_support_count=1,
            company_support_count=1,
            source_support_count=1,
        ),
        evidence_ids=("jd_evidence_backend_agent",),
        source_posting_ids=("posting_backend_agent",),
    )


def _backend_retrieval_confirmation() -> SimpleNamespace:
    """A backend RAG capability needs its own current-role evidence."""

    return SimpleNamespace(
        item_id="skill_backend_vector_retrieval",
        name="RAG 检索增强与向量检索",
        current=WindowStats(
            prevalence=1.0,
            posting_support_count=1,
            company_support_count=1,
            source_support_count=1,
        ),
        evidence_ids=("jd_evidence_backend_retrieval",),
        source_posting_ids=("posting_backend_retrieval",),
    )


def _evaluate_once() -> dict[str, object]:
    evidence = _all_evidence()
    signals = build_trend_signals(evidence, now=NOW)
    old_by_role = {role: _old_analysis(role) for role in ROLES}
    new_by_role = {
        role: combine_ecosystem_with_jd_analysis(
            old_by_role[role],
            topic_signals=signals,
            jd_confirmation_items=(
                (
                    _backend_agent_confirmation(),
                    _backend_retrieval_confirmation(),
                )
                if role == "Backend Engineer"
                else None
            ),
        )
        for role in ROLES
    }
    old_publishable = {
        (role, item.item_id)
        for role, analysis in old_by_role.items()
        for item in analysis.items
        if item.publishable
    }
    new_publishable = {
        (role, item.item_id)
        for role, analysis in new_by_role.items()
        for item in analysis.items
        if item.publishable and item.ecosystem_signal is not None
    }
    true_positive = len(new_publishable & EXPECTED_PUBLISHABLE)
    precision = true_positive / len(new_publishable) if new_publishable else 0.0
    recall = true_positive / len(EXPECTED_PUBLISHABLE)
    false_positive = new_publishable & FORBIDDEN

    cases = []
    for role in ROLES:
        old = old_by_role[role]
        new = new_by_role[role]
        cases.append(
            {
                "role": role,
                "old_ready": old.diagnostics.ready,
                "new_ready": new.diagnostics.ready,
                "evidence_mode": new.diagnostics.evidence_mode,
                "old_publishable": sorted(
                    item.item_id for item in old.items if item.publishable
                ),
                "new_publishable": sorted(
                    {
                        item.item_id
                        for item in new.items
                        if item.publishable and item.ecosystem_signal is not None
                    }
                ),
                "observation_only": sorted(
                    {
                        item.item_id
                        for item in new.items
                        if not item.publishable and item.ecosystem_signal is not None
                    }
                ),
            }
        )

    mlops = new_by_role["MLOps Engineer"]
    mlops_item = next(
        item for item in mlops.items if item.item_id == "cap_model_serving_operations"
    )
    temporal = _temporal_replay()
    return {
        "evaluation_scope": "curated_deterministic_replay_not_live_ground_truth",
        "fixture_time": NOW.isoformat(),
        "roles": list(ROLES),
        "source_types": sorted({item.source_type for item in evidence}),
        "raw_evidence_count": len(evidence),
        "topic_count": len(signals),
        "topics": [
            {
                "topic_id": item.topic_id,
                "lifecycle_state": item.lifecycle_state,
                "confidence": round(item.confidence, 6),
                "independent_event_count": item.independent_event_count,
                "source_role_count": item.source_role_count,
            }
            for item in signals
        ],
        "old_vs_new": cases,
        "metrics": {
            "expected_publishable_count": len(EXPECTED_PUBLISHABLE),
            "observed_publishable_count": len(new_publishable),
            "true_positive_count": true_positive,
            "precision": round(precision, 6),
            "recall": round(recall, 6),
            "forbidden_false_positive_count": len(false_positive),
            "forbidden_false_positives": sorted(
                f"{role}:{capability}" for role, capability in false_positive
            ),
            "old_publishable_count": len(old_publishable),
            "new_publishable_count": len(new_publishable),
            "role_topic_cartesian_pairs": len(ROLES) * len(signals),
            "retrieved_role_impacts": sum(
                len(assess_role_impacts(signals, role_name=role)) for role in ROLES
            ),
            "llm_request_count": 0,
            "llm_tokens": 0,
        },
        "sparse_jd_case": {
            "role": "MLOps Engineer",
            "jd_posting_count": mlops_item.jd_confirmation["posting_count"],
            "jd_company_count": mlops_item.jd_confirmation["company_count"],
            "jd_source_count": mlops_item.jd_confirmation["source_count"],
            "old_ready": old_by_role["MLOps Engineer"].diagnostics.ready,
            "new_ready": mlops.diagnostics.ready,
            "new_capability": mlops_item.item_id,
            "publishable": mlops_item.publishable,
        },
        "temporal_replay": temporal,
        "error_taxonomy_assertions": {
            "TREND_NOISE": "single PrettyButton burst creates no topic",
            "ROLE_MISMATCH": "frontend receives no inference capability",
            "ROLE_CONTEXT_BRIDGE": (
                "backend Agent integration needs an actual Agent skill"
            ),
            "TOOL_OVERFITTING": "AI coding products remain observation-only without JD",
            "JD_COUNT_GATE_REMOVED": (
                "6 JD / 3 companies / 1 source remains analyzable without a count gate"
            ),
            "SOURCE_DUPLICATION": "event count is entity-deduplicated",
            "SHORT_TERM_HYPE": "one daily repository cannot become rising",
            "WRONG_GRANULARITY": "products map to stable capability IDs",
            "LLM_HALLUCINATION": "deterministic replay makes zero LLM calls",
        },
        "acceptance_passed": bool(
            precision == 1.0
            and recall == 1.0
            and not false_positive
            and mlops_item.publishable
            and temporal["acceptance_passed"]
        ),
    }


def _temporal_replay() -> dict[str, object]:
    fixture = next(
        item
        for item in TOPIC_FIXTURES
        if item.topic_id == "llm_inference_infrastructure"
    )
    early_time = datetime(2024, 8, 25, tzinfo=UTC)
    adoption_time = datetime(2025, 8, 25, tzinfo=UTC)
    jd_time = datetime(2026, 8, 25, tzinfo=UTC)
    early_signal = build_trend_signals(
        _evidence_for_topic(fixture, now=early_time, limit=1),
        now=early_time,
    )[0]
    adoption_signal = build_trend_signals(
        _evidence_for_topic(fixture, now=adoption_time),
        now=adoption_time,
        previous_signals=(early_signal,),
    )[0]
    early_impact = assess_role_impacts((early_signal,), role_name="MLOps Engineer")[0]
    adoption_impact = assess_role_impacts(
        (adoption_signal,), role_name="MLOps Engineer"
    )[0]
    jd_item = type(
        "ReplayJDItem",
        (),
        {
            "item_id": "skill_vllm",
            "name": "vLLM",
            "current": type(
                "ReplayWindow",
                (),
                {
                    "prevalence": 0.30,
                    "posting_support_count": 6,
                    "company_support_count": 3,
                    "source_support_count": 1,
                },
            )(),
            "evidence_ids": ("jd_replay_evidence",),
            "source_posting_ids": tuple(f"jd_{index}" for index in range(6)),
        },
    )()
    confirmed_impact = assess_role_impacts(
        (adoption_signal,),
        role_name="MLOps Engineer",
        jd_items=(jd_item,),
    )[0]
    declining = build_trend_signals(
        (),
        now=jd_time + timedelta(days=91),
        previous_signals=(adoption_signal,),
    )[0]
    obsolete = build_trend_signals(
        (),
        now=jd_time + timedelta(days=182),
        previous_signals=(declining,),
    )[0]
    return {
        "2024_early": {
            "lifecycle": early_signal.lifecycle_state,
            "publishable": early_impact.publishable,
            "independent_events": early_signal.independent_event_count,
        },
        "2025_ecosystem_adoption": {
            "lifecycle": adoption_signal.lifecycle_state,
            "publishable": adoption_impact.publishable,
            "jd_posting_count": 0,
        },
        "2026_jd_confirmation": {
            "lifecycle": adoption_signal.lifecycle_state,
            "publishable": confirmed_impact.publishable,
            "jd_posting_count": confirmed_impact.jd_posting_count,
            "confidence_before_jd": round(adoption_impact.confidence, 6),
            "confidence_after_jd": round(confirmed_impact.confidence, 6),
        },
        "lead_time_days_in_fixture": (jd_time - adoption_time).days,
        "quiet_scan_lifecycle": [declining.lifecycle_state, obsolete.lifecycle_state],
        "acceptance_passed": bool(
            not early_impact.publishable
            and adoption_impact.publishable
            and confirmed_impact.confidence > adoption_impact.confidence
            and [declining.lifecycle_state, obsolete.lifecycle_state]
            == ["declining", "obsolete"]
        ),
    }


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--repeats", type=int, default=20)
    args = parser.parse_args()
    if not 1 <= args.repeats <= 1000:
        parser.error("--repeats must be between 1 and 1000")

    durations: list[float] = []
    report: dict[str, object] | None = None
    for _ in range(args.repeats):
        started = perf_counter()
        report = _evaluate_once()
        durations.append((perf_counter() - started) * 1000)
    assert report is not None
    report["performance"] = {
        "repeats": args.repeats,
        "mean_end_to_end_ms": round(mean(durations), 3),
        "min_end_to_end_ms": round(min(durations), 3),
        "max_end_to_end_ms": round(max(durations), 3),
        "web_request_count": 0,
        "llm_request_count": 0,
        "llm_tokens": 0,
        "cache_hit_count": 0,
    }
    print(json.dumps(report, ensure_ascii=False, indent=2, sort_keys=True))


if __name__ == "__main__":
    main()
