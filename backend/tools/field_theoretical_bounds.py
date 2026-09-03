"""Compute field-wise counterfactual ceilings for the seven-run diagnostic."""

from __future__ import annotations
import argparse
import copy
import json
import statistics
from pathlib import Path
from collections import Counter
from artifex.evaluation.semantic_acceptance import (
    FrozenTaxonomy,
    score_resume_predictions,
)
from seven_run_gold_consensus import pred_expected, RUNS, FIELDS, load


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--gold", required=True)
    p.add_argument("--taxonomy", required=True)
    p.add_argument("--output-dir", required=True)
    p.add_argument("--run", action="append", required=True)
    a = p.parse_args()
    gold = load(Path(a.gold))
    tax = FrozenTaxonomy.from_path(Path(a.taxonomy))
    by = {str(x["case_id"]): x for x in gold}
    runs = {}
    for i, path in enumerate(a.run):
        runs[RUNS[i]] = {
            str(x["case_id"]): x.get("prediction") or {} for x in load(Path(path))
        }
    pe = {r: {cid: pred_expected(runs[r][cid], tax) for cid in by} for r in RUNS}
    base = {r: score_resume_predictions(gold, runs[r], tax) for r in RUNS}

    def evaluate(recs):
        return {r: score_resume_predictions(recs, runs[r], tax) for r in RUNS}

    out = {
        "note": "Counterfactual diagnostic only; not official accuracy or a proposed independent Gold.",
        "official": {
            "runs": {r: base[r]["semantic_accuracy"] for r in RUNS},
            "mean": statistics.mean(base[r]["semantic_accuracy"] for r in RUNS),
        },
    }
    for f in FIELDS:
        shared = []
        for row in gold:
            cid = str(row["case_id"])
            nr = copy.deepcopy(row)
            choices = [pe[r][cid][f] for r in RUNS]
            if f in ("skill_ids", "work_role_ids", "project_ids"):
                nr["expected"][f] = list(
                    Counter(
                        json.dumps(x, ensure_ascii=False, sort_keys=True)
                        for x in choices
                    ).most_common(1)[0]
                    and json.loads(
                        Counter(
                            json.dumps(x, ensure_ascii=False, sort_keys=True)
                            for x in choices
                        ).most_common(1)[0][0]
                    )
                )
            elif f == "highest_education_id":
                nr["expected"][f] = Counter(choices).most_common(1)[0][0]
            elif f == "work_experience_years_range":
                nr["expected"][f] = [
                    statistics.median(x[0] for x in choices),
                    statistics.median(x[1] for x in choices),
                ]
            else:
                entities = set().union(*(x.keys() for x in choices))
                nr["expected"][f] = {
                    e: sorted(set().union(*(set(x.get(e, [])) for x in choices)))
                    for e in entities
                }
            shared.append(nr)
        sr = evaluate(shared)
        shared_mean = statistics.mean(sr[r]["semantic_accuracy"] for r in RUNS)
        oracle = []
        for r in RUNS:
            recs = copy.deepcopy(gold)
            for row in recs:
                row["expected"][f] = copy.deepcopy(pe[r][str(row["case_id"])][f])
            oracle.append(
                score_resume_predictions(recs, runs[r], tax)["semantic_accuracy"]
            )
        out[f] = {
            "shared_majority_consensus": {
                "mean": round(shared_mean, 6),
                "gain": round(shared_mean - out["official"]["mean"], 6),
                "min": round(min(sr[r]["semantic_accuracy"] for r in RUNS), 6),
                "max": round(max(sr[r]["semantic_accuracy"] for r in RUNS), 6),
            },
            "per_run_oracle": {
                "mean": round(statistics.mean(oracle), 6),
                "gain": round(statistics.mean(oracle) - out["official"]["mean"], 6),
                "min": round(min(oracle), 6),
                "max": round(max(oracle), 6),
                "runs": {r: round(oracle[i], 6) for i, r in enumerate(RUNS)},
            },
        }
    Path(a.output_dir).mkdir(parents=True, exist_ok=True)
    Path(a.output_dir, "field_theoretical_bounds.json").write_text(
        json.dumps(out, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    print(json.dumps(out, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
