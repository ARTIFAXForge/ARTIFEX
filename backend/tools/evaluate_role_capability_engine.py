#!/usr/bin/env python3
"""Run reproducible adversarial-effect checks and throughput benchmarks.

This is a synthetic engineering evaluation, not evidence of real-market
quality.  It performs no network or database writes and emits strict JSON.
"""

from __future__ import annotations

import argparse
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
import json
import random
from statistics import mean
from time import perf_counter

from artifex.evolution.capability_engine import analyze_role_capabilities
from artifex.evolution.capability_schema import (
    CapabilityProfileAnalysis,
    ExtractionCohort,
    PostingObservation,
    SkillObservation,
)


START = datetime(2026, 1, 1, tzinfo=UTC)
BASELINE_START = START
BASELINE_END = START + timedelta(days=90) - timedelta(microseconds=1)
CURRENT_START = START + timedelta(days=90)
CURRENT_END = START + timedelta(days=180) - timedelta(microseconds=1)
COHORT = ExtractionCohort(
    model_name="stealth/ox-alpha",
    prompt_version="job-extraction/1.3.1",
    schema_version="1.3.0",
    normalizer_version="extraction-normalizer/1.1",
)


@dataclass(frozen=True, slots=True)
class ScenarioResult:
    scenario_id: str
    passed: bool
    observed: dict[str, object]


def _skill(skill_id: str, name: str) -> SkillObservation:
    return SkillObservation(
        skill_id=skill_id,
        skill_name=name,
        confidence=0.95,
        requirement_type="required",
        evidence_ids=(f"evidence_{skill_id}",),
    )


def _posting(
    *,
    role_id: str,
    role_name: str,
    parent_role_id: str | None,
    month: int,
    index: int,
    skills: tuple[SkillObservation, ...],
    company: str | None = None,
    source_id: str | None = None,
    content_hash: str | None = None,
) -> PostingObservation:
    published_at = START + timedelta(days=month * 30 + index % 29)
    source = source_id or f"source_{index % 2}"
    return PostingObservation(
        posting_id=f"posting_{role_id}_{month}_{index}_{source}",
        role_id=role_id,
        role_name=role_name,
        parent_role_id=parent_role_id,
        published_at=published_at,
        collected_at=published_at + timedelta(hours=1),
        source_id=source,
        source_weight=1.0,
        company=company or f"company_{(month * 7 + index) % 30}",
        content_hash=content_hash or f"hash_{role_id}_{month}_{index}_{source}",
        role_confidence=0.95,
        cohort=COHORT,
        skills=skills,
        title=role_name,
    )


def _series(
    *,
    role_id: str,
    role_name: str,
    prevalence: tuple[float, float, float, float, float, float],
    skill: SkillObservation,
    parent_role_id: str | None = None,
    per_month: int = 20,
) -> list[PostingObservation]:
    values: list[PostingObservation] = []
    for month, share in enumerate(prevalence):
        support = round(per_month * share)
        for index in range(per_month):
            values.append(
                _posting(
                    role_id=role_id,
                    role_name=role_name,
                    parent_role_id=parent_role_id,
                    month=month,
                    index=index,
                    skills=(skill,) if index < support else (),
                )
            )
    return values


def _analyze(
    observations: list[PostingObservation],
    *,
    role_id: str,
    role_name: str,
) -> CapabilityProfileAnalysis:
    return analyze_role_capabilities(
        observations,
        role_id=role_id,
        role_name=role_name,
        baseline_start=BASELINE_START,
        baseline_end=BASELINE_END,
        current_start=CURRENT_START,
        current_end=CURRENT_END,
    )


def _effect_scenarios() -> tuple[list[ScenarioResult], dict[str, object]]:
    results: list[ScenarioResult] = []

    stable = _analyze(
        _series(
            role_id="role_platform",
            role_name="平台工程师",
            prevalence=(0.60,) * 6,
            skill=_skill("skill_python", "Python"),
        ),
        role_id="role_platform",
        role_name="平台工程师",
    )
    stable_item = next(item for item in stable.items if item.item_id == "skill_python")
    results.append(
        ScenarioResult(
            "stable_real_skill_publishes",
            stable_item.publishable and stable_item.requirement_level == "core",
            {
                "requirement_level": stable_item.requirement_level,
                "evidence_confidence": round(stable_item.confidence, 6),
                "change_confidence": round(stable_item.change_confidence, 6),
            },
        )
    )

    generic_names = ("AI", "大模型", "云计算", "数字化")
    generic_promotions = 0
    for index, name in enumerate(generic_names):
        skill_id = f"skill_generic_{index}"
        analysis = _analyze(
            _series(
                role_id="role_accounting",
                role_name="财务专员",
                prevalence=(0.05, 0.05, 0.05, 0.60, 0.70, 0.80),
                skill=_skill(skill_id, name),
            ),
            role_id="role_accounting",
            role_name="财务专员",
        )
        item = next(value for value in analysis.items if value.item_id == skill_id)
        generic_promotions += int(item.publishable)
        results.append(
            ScenarioResult(
                f"generic_context_blocked_{index}",
                not item.publishable
                and item.scope == "context_only"
                and item.requirement_level == "excluded",
                {
                    "name": name,
                    "scope": item.scope,
                    "requirement_level": item.requirement_level,
                },
            )
        )

    burst: list[PostingObservation] = []
    burst_skill = _skill("skill_burst", "BurstDB")
    for month in range(6):
        for index in range(20):
            supported = month >= 3 and index < 16
            burst.append(
                _posting(
                    role_id="role_ops",
                    role_name="运维工程师",
                    parent_role_id=None,
                    month=month,
                    index=index,
                    skills=(burst_skill,) if supported else (),
                    company="single_employer" if supported else f"company_{index}",
                )
            )
    burst_analysis = _analyze(burst, role_id="role_ops", role_name="运维工程师")
    burst_item = next(
        item for item in burst_analysis.items if item.item_id == "skill_burst"
    )
    results.append(
        ScenarioResult(
            "single_employer_burst_blocked",
            not burst_item.publishable
            and burst_item.current.company_support_count == 1,
            {
                "publishable": burst_item.publishable,
                "company_support_count": burst_item.current.company_support_count,
            },
        )
    )

    parent_rows: list[PostingObservation] = []
    specialized_skill = _skill("skill_vllm", "vLLM")
    for month in range(6):
        normal_count = 18 if month < 3 else 10
        specialist_count = 2 if month < 3 else 10
        for index in range(normal_count):
            parent_rows.append(
                _posting(
                    role_id="role_normal_ops",
                    role_name="系统运维工程师",
                    parent_role_id="role_ops_parent",
                    month=month,
                    index=index,
                    skills=(),
                )
            )
        for index in range(specialist_count):
            parent_rows.append(
                _posting(
                    role_id="role_llmops",
                    role_name="LLMOps工程师",
                    parent_role_id="role_ops_parent",
                    month=month,
                    index=100 + index,
                    skills=(specialized_skill,),
                )
            )
    parent = _analyze(
        parent_rows,
        role_id="role_ops_parent",
        role_name="运维工程师",
    )
    parent_item = next(item for item in parent.items if item.item_id == "skill_vllm")
    results.append(
        ScenarioResult(
            "child_mix_does_not_pollute_parent",
            not parent_item.publishable and parent_item.scope == "child_specialization",
            {
                "scope": parent_item.scope,
                "composition_ratio": round(
                    parent_item.composition.composition_ratio
                    if parent_item.composition
                    else 0.0,
                    6,
                ),
            },
        )
    )

    replay_rows = _series(
        role_id="role_replay",
        role_name="平台工程师",
        prevalence=(0.20, 0.25, 0.30, 0.35, 0.40, 0.45),
        skill=_skill("skill_kubernetes", "Kubernetes"),
    )
    shuffled = list(replay_rows)
    random.Random(20260824).shuffle(shuffled)
    first = _analyze(replay_rows, role_id="role_replay", role_name="平台工程师")
    second = _analyze(shuffled, role_id="role_replay", role_name="平台工程师")
    results.append(
        ScenarioResult(
            "order_independent_replay",
            first.profile_hash == second.profile_hash and first.items == second.items,
            {"profile_hash_equal": first.profile_hash == second.profile_hash},
        )
    )

    return results, {
        "generic_context_false_promotion_rate": generic_promotions / len(generic_names),
        "parent_contamination_rate": float(parent_item.publishable),
        "scenario_pass_rate": sum(item.passed for item in results) / len(results),
    }


def _benchmark_observations(
    count: int,
    *,
    skill_count: int = 200,
    skills_per_posting: int = 10,
) -> list[PostingObservation]:
    vocabulary = tuple(
        _skill(f"skill_benchmark_{index:04d}", f"BenchmarkSkill{index:04d}")
        for index in range(skill_count)
    )
    patterns = tuple(
        tuple(
            vocabulary[(pattern * skills_per_posting + offset) % skill_count]
            for offset in range(skills_per_posting)
        )
        for pattern in range(skill_count // skills_per_posting)
    )
    span_seconds = int((CURRENT_END - START).total_seconds())
    rows: list[PostingObservation] = []
    for index in range(count):
        published_at = START + timedelta(
            seconds=int(index * span_seconds / max(1, count - 1))
        )
        rows.append(
            PostingObservation(
                posting_id=f"benchmark_posting_{index:07d}",
                role_id="role_benchmark",
                role_name="性能基准岗位",
                parent_role_id=None,
                published_at=published_at,
                collected_at=published_at + timedelta(minutes=1),
                source_id=f"source_{index % 4}",
                source_weight=1.0,
                company=f"company_{index % 500}",
                content_hash=f"benchmark_hash_{index:07d}",
                role_confidence=0.95,
                cohort=COHORT,
                skills=patterns[index % len(patterns)],
                title="性能基准岗位",
            )
        )
    return rows


def _benchmarks(sizes: tuple[int, ...], repeats: int) -> list[dict[str, object]]:
    values: list[dict[str, object]] = []
    for size in sizes:
        observations = _benchmark_observations(size)
        durations: list[float] = []
        hashes: set[str] = set()
        item_count = 0
        for _ in range(repeats):
            started_at = perf_counter()
            analysis = _analyze(
                observations,
                role_id="role_benchmark",
                role_name="性能基准岗位",
            )
            durations.append((perf_counter() - started_at) * 1000)
            hashes.add(analysis.profile_hash)
            item_count = len(analysis.items)
        mean_ms = mean(durations)
        values.append(
            {
                "postings": size,
                "skills_in_vocabulary": 200,
                "skills_per_posting": 10,
                "profile_items": item_count,
                "repeats": repeats,
                "mean_ms": round(mean_ms, 3),
                "best_ms": round(min(durations), 3),
                "postings_per_second": round(size / (mean_ms / 1000), 1),
                "deterministic_hashes": len(hashes),
            }
        )
    return values


def _parse_sizes(value: str) -> tuple[int, ...]:
    sizes = tuple(int(item) for item in value.split(",") if item.strip())
    if not sizes or any(item <= 0 for item in sizes):
        raise argparse.ArgumentTypeError("sizes 必须是逗号分隔的正整数")
    return sizes


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--sizes", type=_parse_sizes, default=(1000, 10000, 50000))
    parser.add_argument("--repeats", type=int, default=3)
    args = parser.parse_args()
    if args.repeats <= 0:
        parser.error("--repeats 必须为正整数")

    scenarios, metrics = _effect_scenarios()
    report = {
        "evaluation_scope": "synthetic_adversarial_engineering_only",
        "algorithm_version": "capability-evolution/2.0",
        "effect_metrics": metrics,
        "scenarios": [
            {
                "scenario_id": item.scenario_id,
                "passed": item.passed,
                "observed": item.observed,
            }
            for item in scenarios
        ],
        "performance": _benchmarks(args.sizes, args.repeats),
    }
    print(json.dumps(report, ensure_ascii=False, indent=2, sort_keys=True))


if __name__ == "__main__":
    main()
