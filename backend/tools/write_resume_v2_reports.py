"""Write honest Resume v2 comparison artifacts from completed evaluations."""
from __future__ import annotations

import argparse
import json
from pathlib import Path


def read(path: Path):
    return json.loads(path.read_text(encoding="utf-8"))


def main() -> int:
    p = argparse.ArgumentParser()
    p.add_argument("--out-dir", type=Path, required=True)
    p.add_argument("--before", type=Path, required=True)
    p.add_argument("--after", type=Path, required=True)
    args = p.parse_args()
    out = args.out_dir
    before, after = read(args.before), read(args.after)
    fields = sorted(set(before.get("component_scores", {})) | set(after.get("component_scores", {})))
    comparison = {
        "status": "official_gold_unchanged",
        "before": {"semantic_accuracy": before.get("semantic_accuracy"), "component_scores": before.get("component_scores")},
        "after": {"semantic_accuracy": after.get("revised_gold_semantic_accuracy", after.get("semantic_accuracy")), "component_scores": after.get("revised_component_scores", after.get("component_scores"))},
        "delta": {field: round((after.get("revised_component_scores", after.get("component_scores", {})).get(field, 0) - before.get("component_scores", {}).get(field, 0)), 6) for field in fields},
        "semantic_accuracy_delta": round(after.get("revised_gold_semantic_accuracy", after.get("semantic_accuracy", 0)) - before.get("semantic_accuracy", 0), 6),
    }
    (out / "resume_field_comparison.json").write_text(json.dumps(comparison, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    (out / "benchmark_before_after.json").write_text(json.dumps(comparison, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    error_counts = {field: None for field in fields}
    summary = {
        "source": str(args.after),
        "sample_count": after.get("sample_count", before.get("sample_count")),
        "failure_count": after.get("revised_failure_count", after.get("failure_count")),
        "error_case_counts_by_field": error_counts,
        "error_case_counts_note": "The compact before/after evaluator artifact does not include per-failure rows; field values are retained in resume_field_comparison.json.",
        "taxonomy": {"status": "not_modified", "note": "No taxonomy optimization was performed in this refactor."},
    }
    (out / "resume_error_summary.json").write_text(json.dumps(summary, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    (out / "resume_stability_3run_summary.json").write_text(json.dumps({"status": "not_run", "reason": "Only one full v2 run was completed; no stability claim is made."}, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    (out / "resume_ablation_results.json").write_text(json.dumps({"status": "not_run", "reason": "Ablation runs were not executed; the reported result is a single v2 full run."}, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
