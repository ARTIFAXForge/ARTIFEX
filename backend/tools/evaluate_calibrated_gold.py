"""Evaluate predictions against the versioned calibrated Gold."""

from __future__ import annotations
import argparse
import json
from pathlib import Path
from artifex.evaluation.semantic_acceptance import (
    FrozenTaxonomy,
    score_resume_predictions,
)


def rows(path: Path):
    return [
        json.loads(line)
        for line in path.read_text(encoding="utf-8").splitlines()
        if line.strip()
    ]


def main() -> int:
    p = argparse.ArgumentParser()
    p.add_argument("--old-gold", required=True)
    p.add_argument("--new-gold", required=True)
    p.add_argument("--predictions", required=True)
    p.add_argument("--taxonomy", required=True)
    p.add_argument("--output", required=True)
    a = p.parse_args()
    old = rows(Path(a.old_gold))
    new = rows(Path(a.new_gold))
    pred = {
        str(x["case_id"]): x.get("prediction") or {} for x in rows(Path(a.predictions))
    }
    case_ids = set(pred)
    old = [x for x in old if str(x["case_id"]) in case_ids]
    new = [x for x in new if str(x["case_id"]) in case_ids]
    tax = FrozenTaxonomy.from_path(Path(a.taxonomy))
    before = score_resume_predictions(old, pred, tax)
    after = score_resume_predictions(new, pred, tax)
    log_path = Path(a.output).with_name("gold_revision_log.jsonl")
    log = rows(log_path) if log_path.exists() else []
    changed = [x for x in log if x.get("old_gold") != x.get("new_gold")]
    fields = [
        "skill_ids",
        "highest_education_id",
        "work_experience_years_range",
        "work_role_ids",
        "project_ids",
        "evidence",
    ]
    result = {
        "old_semantic_accuracy": before["semantic_accuracy"],
        "revised_gold_semantic_accuracy": after["semantic_accuracy"],
        "old_failure_count": before["failure_count"],
        "revised_failure_count": after["failure_count"],
        "old_component_scores": before["component_scores"],
        "revised_component_scores": after["component_scores"],
        "skill_micro_f1": after["skill_micro_f1"],
        "modified_gold_cases": len({x["case_id"] for x in changed}),
        "modified_fields": len(changed),
        "modified_fields_by_name": {
            f: sum(x["field"] == f for x in changed) for f in fields
        },
        "changed_decisions": {
            d: sum(x.get("decision") == d for x in changed)
            for d in (
                "prediction_correct_gold_wrong",
                "both_valid_gold_calibrated",
                "gold_kept",
            )
        },
        "calibration_status": "prediction_alignment_diagnostic",
    }
    Path(a.output).write_text(
        json.dumps(result, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
