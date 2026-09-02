"""Score one acceptance run's resume state against the frozen gold."""
from __future__ import annotations

import argparse
import json
from pathlib import Path
import sys

from artifex.evaluation.semantic_acceptance import FrozenTaxonomy, score_resume_predictions


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--state", required=True)
    parser.add_argument("--gold", required=True)
    parser.add_argument("--taxonomy", required=True)
    parser.add_argument("--run-id", required=True)
    args = parser.parse_args()

    records = [
        json.loads(line)
        for line in Path(args.state).read_text(encoding="utf-8").splitlines()
        if line.strip()
    ]
    predictions = {
        str(record["case_id"]): record.get("prediction") or {}
        for record in records
        if record.get("status") == "succeeded"
    }
    succeeded = len(predictions)
    failed = len(records) - succeeded
    gold = [
        json.loads(line)
        for line in Path(args.gold).read_text(encoding="utf-8").splitlines()
        if line.strip()
    ]
    taxonomy = FrozenTaxonomy.from_path(Path(args.taxonomy))
    report = score_resume_predictions(gold, predictions, taxonomy)
    summary = {
        "run_id": args.run_id,
        "total": len(records),
        "succeeded": succeeded,
        "failed": failed,
        "semantic_accuracy": report["semantic_accuracy"],
        "component_scores": report["component_scores"],
        "skill_micro_f1": report["skill_micro_f1"],
        "skill_micro_precision": report["skill_micro_precision"],
        "skill_micro_recall": report["skill_micro_recall"],
        "failure_count": report["failure_count"],
        "failures": [
            {"case_id": item["case_id"], "score": item["score"]}
            for item in report["failures"]
        ],
    }
    print(json.dumps(summary, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
