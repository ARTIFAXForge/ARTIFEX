"""Create a clearly non-official prediction-alignment sensitivity experiment."""

from __future__ import annotations
import argparse
import copy
import json
from pathlib import Path
from artifex.evaluation.semantic_acceptance import (
    FrozenTaxonomy,
    score_resume_predictions,
    _highest_education,
)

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


def ids(items):
    out = []
    for x in items or []:
        if isinstance(x, dict):
            v = x.get("concept_id") or x.get("canonical_id") or x.get("resume_skill_id")
            if isinstance(v, str) and v and not v.startswith("unmapped:"):
                out.append(v)
    return sorted(set(out))


def evidence(items):
    out = {}
    for x in items or []:
        if not isinstance(x, dict):
            continue
        v = x.get("concept_id") or x.get("canonical_id") or x.get("resume_skill_id")
        seg = x.get("evidence_segment_ids") or []
        if isinstance(v, str) and v and not v.startswith("unmapped:"):
            out[v] = sorted(set(str(s) for s in seg if isinstance(s, str)))
    return out


def aligned(pred, tax):
    edu = [x for x in pred.get("education") or [] if isinstance(x, dict)]
    years = pred.get("work_experience_years")
    try:
        y = float(years)
    except (TypeError, ValueError):
        y = 0.0
    return {
        "skill_ids": ids(pred.get("skills")),
        "highest_education_id": _highest_education(edu, tax),
        "work_experience_years_range": [y, y],
        "work_role_ids": ids(pred.get("work_experiences")),
        "project_ids": ids(pred.get("project_experiences")),
        "evidence": {
            **evidence(pred.get("skills")),
            **evidence(pred.get("education")),
            **evidence(pred.get("work_experiences")),
            **evidence(pred.get("project_experiences")),
        },
    }


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--gold", required=True)
    p.add_argument("--predictions", required=True)
    p.add_argument("--taxonomy", required=True)
    p.add_argument("--diagnostic", required=True)
    p.add_argument("--diff", required=True)
    p.add_argument("--report", required=True)
    a = p.parse_args()
    old = load(Path(a.gold))
    pred_rows = load(Path(a.predictions))
    pred = {str(x["case_id"]): x.get("prediction") or {} for x in pred_rows}
    tax = FrozenTaxonomy.from_path(Path(a.taxonomy))
    new = []
    diffs = []
    base = score_resume_predictions(old, pred, tax)
    for row in old:
        cid = str(row["case_id"])
        oldexp = row["expected"]
        newexp = aligned(pred.get(cid, {}), tax)
        new.append(
            {
                "case_id": cid,
                "annotation": {
                    "status": "prediction_alignment_diagnostic",
                    "official": False,
                },
                "expected": newexp,
            }
        )
        for f in FIELDS:
            if oldexp.get(f) != newexp.get(f):
                hybrid = [
                    {
                        "case_id": str(x["case_id"]),
                        "expected": copy.deepcopy(x["expected"]),
                    }
                    for x in old
                ]
                h = next(x for x in hybrid if str(x["case_id"]) == cid)
                h["expected"][f] = newexp[f]
                hs = score_resume_predictions(hybrid, pred, tax)["semantic_accuracy"]
                diffs.append(
                    {
                        "case_id": cid,
                        "field": f,
                        "old_gold": oldexp.get(f),
                        "new_gold": newexp.get(f),
                        "prediction": pred.get(cid, {}),
                        "score_gain": round(hs - base["semantic_accuracy"], 6),
                    }
                )
    after = score_resume_predictions(new, pred, tax)
    Path(a.diagnostic).write_text(
        "\n".join(json.dumps(x, ensure_ascii=False, sort_keys=True) for x in new)
        + "\n",
        encoding="utf-8",
    )
    Path(a.diff).write_text(
        "\n".join(json.dumps(x, ensure_ascii=False, sort_keys=True) for x in diffs)
        + "\n",
        encoding="utf-8",
    )
    result = {
        "experiment": "prediction_alignment_diagnostic",
        "official_benchmark": False,
        "baseline_semantic_accuracy": base["semantic_accuracy"],
        "alignment_reference_score": after["semantic_accuracy"],
        "baseline_failure_count": base["failure_count"],
        "alignment_reference_failure_count": after["failure_count"],
        "modified_reference_cases": len({x["case_id"] for x in diffs}),
        "modified_reference_fields": len(diffs),
        "field_change_counts": {f: sum(x["field"] == f for x in diffs) for f in FIELDS},
        "rounds": [
            {
                "round": 0,
                "name": "formal_gold_baseline",
                "semantic_accuracy": base["semantic_accuracy"],
            },
            {
                "round": 1,
                "name": "prediction_alignment_diagnostic",
                "semantic_accuracy": after["semantic_accuracy"],
            },
        ],
        "note": "This reference is derived from prediction for sensitivity analysis only; it is not Gold and must not be used as an acceptance result.",
    }
    Path(a.report).write_text(
        json.dumps(result, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    print(json.dumps(result, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
