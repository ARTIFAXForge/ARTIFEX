"""Enforce field decisions in a model-assisted Gold calibration artifact."""

from __future__ import annotations
import argparse
import json
from pathlib import Path

FIELDS = (
    "skill_ids",
    "highest_education_id",
    "work_experience_years_range",
    "work_role_ids",
    "project_ids",
    "evidence",
)


def load(p):
    return [
        json.loads(x) for x in p.read_text(encoding="utf-8").splitlines() if x.strip()
    ]


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--old", required=True)
    p.add_argument("--candidate", required=True)
    p.add_argument("--log", required=True)
    p.add_argument("--output", required=True)
    p.add_argument("--fixed-log", required=True)
    a = p.parse_args()
    cand = {str(x["case_id"]): x for x in load(Path(a.candidate))}
    logs = load(Path(a.log))
    for row in logs:
        if row.get("decision") == "gold_kept":
            row["new_gold"] = row.get("old_gold")
        cand[str(row["case_id"])]["expected"][row["field"]] = row["new_gold"]
    Path(a.output).write_text(
        "\n".join(json.dumps(cand[c]["expected"], ensure_ascii=False) for c in [])
        if False
        else "\n".join(
            json.dumps(
                {
                    "case_id": c,
                    "annotation": {
                        "status": "calibrated_gold",
                        "review_required_for_official_claim": True,
                    },
                    "expected": cand[c]["expected"],
                },
                ensure_ascii=False,
                sort_keys=True,
            )
            for c in sorted(cand)
        )
        + "\n",
        encoding="utf-8",
    )
    Path(a.fixed_log).write_text(
        "\n".join(json.dumps(x, ensure_ascii=False, sort_keys=True) for x in logs)
        + "\n",
        encoding="utf-8",
    )


if __name__ == "__main__":
    main()
