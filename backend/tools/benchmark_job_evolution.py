#!/usr/bin/env python3
"""Benchmark the pure job-evolution hot path without database or network I/O.

Run from ``backend``::

    uv run python tools/benchmark_job_evolution.py

The benchmark exercises the same cohort selection, content deduplication,
evidence attribution, readiness gates, and detector used by production.  Input
construction is outside the timed region; results are machine-specific and are
therefore performance evidence, not a deterministic quality score.
"""

from __future__ import annotations

import argparse
from dataclasses import asdict, dataclass
from datetime import UTC, datetime, timedelta
import gc
import json
import platform
from pathlib import Path
from statistics import median
from time import perf_counter_ns
import tracemalloc
from typing import Any, Callable

from artifex.evolution.pipeline import diff_skill_profile
from artifex.evolution.schema import JobSkillTimeline, SkillShare
from artifex.evolution.service_types import ExtractionCohort, WindowPosting
from artifex.evolution.windowing import (
    aggregate_window,
    evaluate_readiness,
    select_common_cohort,
    window_diagnostics,
)


BACKEND_ROOT = Path(__file__).resolve().parents[1]
DEFAULT_JSON_OUTPUT = BACKEND_ROOT / "evaluation/job_evolution_performance.json"
DEFAULT_MARKDOWN_OUTPUT = BACKEND_ROOT / "evaluation/job_evolution_performance.md"
COHORT = ExtractionCohort("benchmark-model", "p1", "s1", "n1")
START = datetime(2025, 1, 1, tzinfo=UTC)
SKILLS_PER_POSTING = 8
WINDOW_TARGET_P95_MS = 1_500.0
WINDOW_TARGET_PEAK_MIB = 256.0
DETECTOR_TARGET_P95_MS = 500.0


@dataclass(frozen=True, slots=True)
class Timing:
    p50_ms: float
    p95_ms: float
    maximum_ms: float
    operations_per_second: float
    peak_mib: float


def _parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="岗位演化纯计算性能基准")
    parser.add_argument("--repeats", type=int, default=7)
    parser.add_argument("--warmups", type=int, default=2)
    parser.add_argument("--json-output", type=Path, default=DEFAULT_JSON_OUTPUT)
    parser.add_argument(
        "--markdown-output",
        type=Path,
        default=DEFAULT_MARKDOWN_OUTPUT,
    )
    return parser.parse_args()


def _percentile(values: list[float], percentile: float) -> float:
    ordered = sorted(values)
    if len(ordered) == 1:
        return ordered[0]
    position = (len(ordered) - 1) * percentile
    lower = int(position)
    upper = min(lower + 1, len(ordered) - 1)
    fraction = position - lower
    return ordered[lower] + (ordered[upper] - ordered[lower]) * fraction


def _measure(
    operation: Callable[[], object],
    *,
    operations: int,
    warmups: int,
    repeats: int,
) -> Timing:
    if repeats <= 0 or warmups < 0:
        raise ValueError("repeats 必须为正整数，warmups 不得为负数")
    for _ in range(warmups):
        operation()

    was_enabled = gc.isenabled()
    gc.disable()
    elapsed_ms: list[float] = []
    try:
        for _ in range(repeats):
            started = perf_counter_ns()
            operation()
            elapsed_ms.append((perf_counter_ns() - started) / 1_000_000)
    finally:
        if was_enabled:
            gc.enable()

    tracemalloc.start()
    try:
        operation()
        _current, peak = tracemalloc.get_traced_memory()
    finally:
        tracemalloc.stop()
    p50 = median(elapsed_ms)
    return Timing(
        p50_ms=round(p50, 3),
        p95_ms=round(_percentile(elapsed_ms, 0.95), 3),
        maximum_ms=round(max(elapsed_ms), 3),
        operations_per_second=round(
            operations / (p50 / 1_000) if p50 else float("inf"),
            1,
        ),
        peak_mib=round(peak / 1024 / 1024, 3),
    )


def _posting(
    index: int,
    *,
    current: bool,
    source_id: str,
) -> WindowPosting:
    prefix = "current" if current else "baseline"
    offset = 20_000 if current else 0
    moment = START + timedelta(minutes=index + offset)
    return WindowPosting(
        raw_posting_id=f"raw_{prefix}_{index}",
        job_version_id=f"jobv_{prefix}_{index}",
        content_hash=f"hash_{prefix}_{index}",
        source_id=source_id,
        published_at=moment,
        collected_at=moment + timedelta(seconds=1),
        cohort=COHORT,
    )


def _window_case(
    posting_count: int,
) -> tuple[Callable[[], object], int, dict[str, int]]:
    baseline = tuple(
        _posting(
            index,
            current=False,
            source_id="source_a" if index % 5 else "source_b",
        )
        for index in range(posting_count)
    )
    current = tuple(
        _posting(
            index,
            current=True,
            source_id="source_a" if index % 5 else "source_b",
        )
        for index in range(posting_count)
    )
    skill_count = 80
    skills = {
        f"skill_{index}": (f"Skill {index}", f"skill {index}", None)
        for index in range(skill_count)
    }

    def rows(postings: tuple[WindowPosting, ...]) -> list[tuple[str, str, str, str]]:
        return [
            (
                f"skill_{(posting_index + offset) % skill_count}",
                f"evidence_{posting.raw_posting_id}_{offset}",
                posting.raw_posting_id,
                posting.job_version_id,
            )
            for posting_index, posting in enumerate(postings)
            for offset in range(SKILLS_PER_POSTING)
        ]

    baseline_rows = rows(baseline)
    current_rows = rows(current)

    def operation() -> object:
        cohort, baseline_selected, current_selected = select_common_cohort(
            baseline,
            current,
        )
        baseline_aggregate = aggregate_window(
            baseline_selected,
            baseline_rows,
            skills=skills,
            aliases={},
        )
        current_aggregate = aggregate_window(
            current_selected,
            current_rows,
            skills=skills,
            aliases={},
        )
        baseline_diagnostics = window_diagnostics(
            baseline,
            baseline_selected,
            baseline_aggregate.grounded_content_hashes,
        )
        current_diagnostics = window_diagnostics(
            current,
            current_selected,
            current_aggregate.grounded_content_hashes,
        )
        return evaluate_readiness(
            selected_cohort=cohort,
            baseline=baseline_diagnostics,
            current=current_diagnostics,
            linked_posting_count=posting_count * 2,
            missing_published_at_count=0,
        )

    evidence_rows = len(baseline_rows) + len(current_rows)
    return (
        operation,
        evidence_rows,
        {
            "postings_per_window": posting_count,
            "evidence_rows": evidence_rows,
            "unique_skills": skill_count,
        },
    )


def _detector_case(skill_count: int) -> tuple[Callable[[], object], dict[str, int]]:
    total = 10_000
    early = tuple(
        SkillShare(
            skill_id=f"skill_{index}",
            name=f"Skill {index}",
            posting_count=500 + index % 2_000,
            window_total=total,
        )
        for index in range(skill_count)
    )
    recent = tuple(
        SkillShare(
            skill_id=item.skill_id,
            name=item.name,
            posting_count=min(
                total,
                item.posting_count + (1_500 if index % 4 == 0 else 0),
            ),
            window_total=total,
        )
        for index, item in enumerate(early)
    )
    timeline = JobSkillTimeline(
        job_id="benchmark_job",
        job_version_id="benchmark_version",
        name="Benchmark",
        field="benchmark",
        early_skills=early,
        recent_skills=recent,
    )
    return lambda: diff_skill_profile(timeline), {
        "skill_count": skill_count,
        "postings_per_window": total,
    }


def benchmark(*, repeats: int, warmups: int) -> dict[str, Any]:
    window_cases: list[dict[str, Any]] = []
    for posting_count in (30, 1_000, 10_000):
        operation, operation_count, shape = _window_case(posting_count)
        timing = _measure(
            operation,
            operations=operation_count,
            warmups=warmups,
            repeats=repeats,
        )
        window_cases.append({**shape, **asdict(timing)})

    detector_cases: list[dict[str, Any]] = []
    for skill_count in (100, 1_000, 10_000):
        operation, shape = _detector_case(skill_count)
        timing = _measure(
            operation,
            operations=skill_count,
            warmups=warmups,
            repeats=repeats,
        )
        detector_cases.append({**shape, **asdict(timing)})

    largest_window = window_cases[-1]
    largest_detector = detector_cases[-1]
    gates = {
        "window_10000_p95_ms": {
            "limit": WINDOW_TARGET_P95_MS,
            "actual": largest_window["p95_ms"],
            "passed": largest_window["p95_ms"] <= WINDOW_TARGET_P95_MS,
        },
        "window_10000_peak_mib": {
            "limit": WINDOW_TARGET_PEAK_MIB,
            "actual": largest_window["peak_mib"],
            "passed": largest_window["peak_mib"] <= WINDOW_TARGET_PEAK_MIB,
        },
        "detector_10000_p95_ms": {
            "limit": DETECTOR_TARGET_P95_MS,
            "actual": largest_detector["p95_ms"],
            "passed": largest_detector["p95_ms"] <= DETECTOR_TARGET_P95_MS,
        },
    }
    return {
        "report_version": "job-evolution-performance/1.0",
        "scope": "pure in-memory window policy and detector; excludes SQL/network",
        "environment": {
            "python": platform.python_version(),
            "platform": platform.platform(),
            "machine": platform.machine(),
        },
        "configuration": {
            "warmups": warmups,
            "repeats": repeats,
            "skills_per_posting": SKILLS_PER_POSTING,
        },
        "window_pipeline": window_cases,
        "detector": detector_cases,
        "gates": gates,
        "passed": all(item["passed"] for item in gates.values()),
    }


def render_markdown(report: dict[str, Any]) -> str:
    lines = [
        "# 岗位能力动态更新性能基准",
        "",
        f"环境：`{report['environment']['platform']}`，Python "
        f"`{report['environment']['python']}`。计时不含输入构造、SQL 和网络。",
        "",
        "## 窗口策略",
        "",
        "| 每窗 JD | Evidence 行 | P50 ms | P95 ms | Evidence 行/s | 峰值 MiB |",
        "| ---: | ---: | ---: | ---: | ---: | ---: |",
    ]
    for item in report["window_pipeline"]:
        lines.append(
            f"| {item['postings_per_window']} | {item['evidence_rows']} | "
            f"{item['p50_ms']:.3f} | {item['p95_ms']:.3f} | "
            f"{item['operations_per_second']:.1f} | {item['peak_mib']:.3f} |"
        )
    lines.extend(
        [
            "",
            "## 变化检测",
            "",
            "| 技能数 | P50 ms | P95 ms | 技能/s | 峰值 MiB |",
            "| ---: | ---: | ---: | ---: | ---: |",
        ]
    )
    for item in report["detector"]:
        lines.append(
            f"| {item['skill_count']} | {item['p50_ms']:.3f} | "
            f"{item['p95_ms']:.3f} | {item['operations_per_second']:.1f} | "
            f"{item['peak_mib']:.3f} |"
        )
    lines.extend(
        [
            "",
            "## 门槛",
            "",
            "| 门槛 | 实测 | 上限 | 结果 |",
            "| --- | ---: | ---: | --- |",
        ]
    )
    for name, gate in report["gates"].items():
        lines.append(
            f"| `{name}` | {gate['actual']:.3f} | {gate['limit']:.3f} | "
            f"{'通过' if gate['passed'] else '失败'} |"
        )
    lines.extend(
        [
            "",
            "结论：" + ("全部门槛通过。" if report["passed"] else "存在未通过门槛。"),
            "",
        ]
    )
    return "\n".join(lines)


def main() -> int:
    args = _parse_args()
    report = benchmark(repeats=args.repeats, warmups=args.warmups)
    args.json_output.parent.mkdir(parents=True, exist_ok=True)
    args.markdown_output.parent.mkdir(parents=True, exist_ok=True)
    args.json_output.write_text(
        json.dumps(report, ensure_ascii=False, indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
    )
    args.markdown_output.write_text(render_markdown(report), encoding="utf-8")
    print(
        f"passed={report['passed']} json={args.json_output} "
        f"markdown={args.markdown_output}"
    )
    return 0 if report["passed"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
