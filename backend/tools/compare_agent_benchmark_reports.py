"""Compare two strict Agent live reports without making acceptance claims."""

from __future__ import annotations

import argparse
import json
from pathlib import Path
from typing import Any


REPORT_SCHEMA = "artifex-agent-live-report/2.1"


def load_report(path: Path) -> dict[str, Any]:
    report = json.loads(path.read_text(encoding="utf-8"))
    if report.get("schema_version") != REPORT_SCHEMA:
        raise ValueError(f"{path} is not a {REPORT_SCHEMA} report")
    return report


def validate_comparable(
    baseline: dict[str, Any],
    candidate: dict[str, Any],
) -> None:
    baseline_config = baseline["config"]
    candidate_config = candidate["config"]
    for field in (
        "dataset_sha256",
        "fixture_manifest_sha256",
        "case_schema",
        "case_schema_sha256",
    ):
        baseline_value = baseline_config.get(field)
        candidate_value = candidate_config.get(field)
        if not isinstance(baseline_value, str) or not baseline_value:
            raise ValueError(f"baseline report is missing immutable field {field}")
        if not isinstance(candidate_value, str) or not candidate_value:
            raise ValueError(f"candidate report is missing immutable field {field}")
        if baseline_value != candidate_value:
            raise ValueError(f"reports differ on immutable field {field}")
    baseline_ids = [item["case_id"] for item in baseline["cases"]]
    candidate_ids = [item["case_id"] for item in candidate["cases"]]
    if baseline_ids != candidate_ids:
        raise ValueError("reports do not contain the same ordered Case IDs")


def compare(
    baseline: dict[str, Any],
    candidate: dict[str, Any],
) -> dict[str, Any]:
    validate_comparable(baseline, candidate)
    rows: list[dict[str, Any]] = []
    for old, new in zip(baseline["cases"], candidate["cases"], strict=True):
        rows.append(
            {
                "case_id": old["case_id"],
                "category": old["category"],
                "baseline_passed": bool(old["passed"]),
                "candidate_passed": bool(new["passed"]),
                "baseline_score": float(old["score"]),
                "candidate_score": float(new["score"]),
                "score_delta": round(float(new["score"]) - float(old["score"]), 6),
                "baseline_classification": old["classification"],
                "candidate_classification": new["classification"],
            }
        )
    return {
        "schema_version": "artifex-agent-live-comparison/2.1",
        "dataset_sha256": baseline["config"]["dataset_sha256"],
        "baseline_config": baseline["config"],
        "candidate_config": candidate["config"],
        "summary": {
            "baseline_passed": baseline["summary"]["passed"],
            "candidate_passed": candidate["summary"]["passed"],
            "baseline_covered": baseline["summary"]["covered"],
            "candidate_covered": candidate["summary"]["covered"],
            "improved": sum(
                not item["baseline_passed"] and item["candidate_passed"]
                for item in rows
            ),
            "regressed": sum(
                item["baseline_passed"] and not item["candidate_passed"]
                for item in rows
            ),
            "unchanged": sum(
                item["baseline_passed"] == item["candidate_passed"] for item in rows
            ),
        },
        "cases": rows,
    }


def render_markdown(comparison: dict[str, Any]) -> str:
    summary = comparison["summary"]
    baseline = comparison["baseline_config"]
    candidate = comparison["candidate_config"]
    lines = [
        "# ARTIFEX Agent Runtime Benchmark 对比",
        "",
        "> 本报告只陈述同一数据集上的严格 matcher 结果；未覆盖 Case、外部 Provider "
        "失败和未运行的 Live 验收不构成通过证据。",
        "",
        f"数据集：`{comparison['dataset_sha256']}`。",
        "",
        "| 配置 | 批次 | 模型 | 覆盖 | 通过 |",
        "|---|---|---|---:|---:|",
        f"| Baseline | `{baseline['batch_id']}` | `{baseline['model']}` | "
        f"{summary['baseline_covered']} | {summary['baseline_passed']} |",
        f"| Candidate | `{candidate['batch_id']}` | `{candidate['model']}` | "
        f"{summary['candidate_covered']} | {summary['candidate_passed']} |",
        "",
        f"改善 {summary['improved']} 条；回归 {summary['regressed']} 条；"
        f"通过状态不变 {summary['unchanged']} 条。",
        "",
        "| Case | 类别 | Baseline | Candidate | 分数差 | 分类变化 |",
        "|---|---|---|---|---:|---|",
    ]
    for item in comparison["cases"]:
        lines.append(
            f"| `{item['case_id']}` | {item['category']} | "
            f"{'通过' if item['baseline_passed'] else '未通过'} | "
            f"{'通过' if item['candidate_passed'] else '未通过'} | "
            f"{item['score_delta']:+.3f} | "
            f"{item['baseline_classification']} → "
            f"{item['candidate_classification']} |"
        )
    return "\n".join(lines) + "\n"


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--baseline", type=Path, required=True)
    parser.add_argument("--candidate", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    comparison = compare(load_report(args.baseline), load_report(args.candidate))
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(render_markdown(comparison), encoding="utf-8")
    args.output.with_suffix(".json").write_text(
        json.dumps(comparison, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
