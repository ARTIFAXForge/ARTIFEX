#!/usr/bin/env python3
"""Evaluate legacy and guarded job-evolution detectors on the fixed Gold spec.

Run from ``backend``:

    uv run python tools/evaluate_job_evolution.py
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path

from artifex.evaluation.job_evolution import (
    evaluate_profiles,
    load_evaluation_dataset,
    render_markdown,
)


BACKEND_ROOT = Path(__file__).resolve().parents[1]
DEFAULT_DATASET = BACKEND_ROOT / "tests/fixtures/job_evolution_golden.json"
DEFAULT_JSON_OUTPUT = BACKEND_ROOT / "evaluation/job_evolution_report.json"
DEFAULT_MARKDOWN_OUTPUT = BACKEND_ROOT / "evaluation/job_evolution_report.md"


def _parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="评测既有岗位能力动态更新的变化分类效果",
    )
    parser.add_argument("--dataset", type=Path, default=DEFAULT_DATASET)
    parser.add_argument("--json-output", type=Path, default=DEFAULT_JSON_OUTPUT)
    parser.add_argument(
        "--markdown-output",
        type=Path,
        default=DEFAULT_MARKDOWN_OUTPUT,
    )
    return parser.parse_args()


def main() -> int:
    args = _parse_args()
    dataset = load_evaluation_dataset(args.dataset)
    report = evaluate_profiles(dataset)
    args.json_output.parent.mkdir(parents=True, exist_ok=True)
    args.markdown_output.parent.mkdir(parents=True, exist_ok=True)
    args.json_output.write_text(
        json.dumps(report, ensure_ascii=False, indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
    )
    args.markdown_output.write_text(render_markdown(report), encoding="utf-8")

    print(
        f"dataset={report['dataset']['example_count']} examples "
        f"sha256={report['dataset']['sha256']}"
    )
    for name, profile in report["profiles"].items():
        metrics = profile["overall"]
        print(
            f"{name}: precision={metrics['change_precision']:.4f} "
            f"recall={metrics['change_recall']:.4f} "
            f"f1={metrics['change_f1']:.4f} "
            f"macro_f1={metrics['macro_f1']:.4f} "
            f"stable_fpr={metrics['stable_false_positive_rate']:.4f}"
        )
    print(f"json={args.json_output}")
    print(f"markdown={args.markdown_output}")
    return 0 if report["quality_gates"]["passed"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
