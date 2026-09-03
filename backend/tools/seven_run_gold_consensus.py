"""Build and evaluate non-official Gold variants from seven existing runs."""

from __future__ import annotations
import argparse
import copy
import json
import statistics
from collections import Counter, defaultdict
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
RUNS = ("run_1", "run_2", "run_3", "run_4", "run_5", "run_6", "run_7")


def load(p):
    return [
        json.loads(x) for x in p.read_text(encoding="utf-8").splitlines() if x.strip()
    ]


def vals(items, key_names=("concept_id", "canonical_id", "resume_skill_id")):
    out = []
    for x in items or []:
        if isinstance(x, dict):
            v = next(
                (x.get(k) for k in key_names if isinstance(x.get(k), str) and x.get(k)),
                None,
            )
            if v and not v.startswith("unmapped:"):
                out.append(v)
    return sorted(set(out))


def ev(items):
    out = defaultdict(set)
    for x in items or []:
        if not isinstance(x, dict):
            continue
        v = next(
            (
                x.get(k)
                for k in ("concept_id", "canonical_id", "resume_skill_id")
                if isinstance(x.get(k), str) and x.get(k)
            ),
            None,
        )
        if v and not v.startswith("unmapped:"):
            out[v].update(
                str(s)
                for s in x.get("evidence_segment_ids") or []
                if isinstance(s, str)
            )
    return {k: sorted(v) for k, v in out.items()}


def pred_expected(p, tax):
    try:
        years = float(p.get("work_experience_years"))
    except (TypeError, ValueError):
        years = 0.0
    return {
        "skill_ids": vals(p.get("skills")),
        "highest_education_id": _highest_education(p.get("education") or [], tax),
        "work_experience_years_range": [years, years],
        "work_role_ids": vals(p.get("work_experiences")),
        "project_ids": vals(p.get("project_experiences")),
        "evidence": {
            **ev(p.get("skills")),
            **ev(p.get("education")),
            **ev(p.get("work_experiences")),
            **ev(p.get("project_experiences")),
        },
    }


def stats(report):
    a = [float(x["score"]) for x in report["scores"]]
    return {
        "mean": round(statistics.mean(a), 6),
        "median": round(statistics.median(a), 6),
        "min": round(min(a), 6),
        "max": round(max(a), 6),
        "std": round(statistics.pstdev(a), 6),
    }


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--gold", required=True)
    ap.add_argument("--taxonomy", required=True)
    ap.add_argument("--output-dir", required=True)
    ap.add_argument("--run", action="append", required=True)
    a = ap.parse_args()
    out = Path(a.output_dir)
    out.mkdir(parents=True, exist_ok=True)
    gold = load(Path(a.gold))
    tax = FrozenTaxonomy.from_path(Path(a.taxonomy))
    by_gold = {str(x["case_id"]): x for x in gold}
    expected_ids = set(by_gold)
    if len(gold) != 100 or len(by_gold) != 100:
        raise SystemExit("Gold must contain exactly 100 unique cases")
    runs = {}
    check = []
    for i, path in enumerate(a.run):
        rows = load(Path(path))
        ids = [str(x.get("case_id")) for x in rows]
        ok = len(rows) == 100 and len(set(ids)) == 100 and set(ids) == expected_ids
        check.append(
            {
                "run": RUNS[i],
                "path": str(Path(path).resolve()),
                "rows": len(rows),
                "unique_case_ids": len(set(ids)),
                "case_id_set_matches_gold": set(ids) == expected_ids,
                "passed": ok,
            }
        )
        if not ok:
            raise SystemExit(
                "alignment check failed: " + json.dumps(check[-1], ensure_ascii=False)
            )
        runs[RUNS[i]] = {str(x["case_id"]): x.get("prediction") or {} for x in rows}
    (out / "alignment_input_check.json").write_text(
        json.dumps(
            {
                "gold_rows": len(gold),
                "run_checks": check,
                "passed": all(x["passed"] for x in check),
            },
            ensure_ascii=False,
            indent=2,
        )
        + "\n",
        encoding="utf-8",
    )
    Path(a.gold).resolve().replace(Path(a.gold).resolve()) if False else None
    (out / "gold_v1_official_backup.jsonl").write_bytes(Path(a.gold).read_bytes())
    pe = {
        r: {cid: pred_expected(runs[r][cid], tax) for cid in expected_ids} for r in RUNS
    }
    fields_by_case = {}
    for cid in sorted(expected_ids):
        fields_by_case[cid] = {}
        for f in FIELDS:
            counts = Counter(
                json.dumps(pe[r][cid][f], ensure_ascii=False, sort_keys=True)
                for r in RUNS
            )
            fields_by_case[cid][f] = {
                "counts": [
                    {"value": json.loads(k), "count": v, "rate": v / 7}
                    for k, v in counts.most_common()
                ],
                "by_run": {r: pe[r][cid][f] for r in RUNS},
            }

    def variant(threshold, full=False):
        result = []
        changes = []
        for row in gold:
            cid = str(row["case_id"])
            old = copy.deepcopy(row["expected"])
            new = copy.deepcopy(old)
            for f in ("skill_ids", "work_role_ids", "project_ids"):
                counter = Counter(tuple(pe[r][cid][f]) for r in RUNS)
                top, n = counter.most_common(1)[0]
                if n >= threshold:
                    new[f] = list(top)
                if full:
                    new[f] = [
                        x for x in new[f] if any(x in pe[r][cid][f] for r in RUNS)
                    ]
            ec = Counter(pe[r][cid]["highest_education_id"] for r in RUNS)
            top, n = ec.most_common(1)[0]
            if n >= threshold:
                new["highest_education_id"] = top
            ys = []
            for r in RUNS:
                ys.append(pe[r][cid]["work_experience_years_range"])
            new["work_experience_years_range"] = [
                round(statistics.median(x[0] for x in ys), 6),
                round(statistics.median(x[1] for x in ys), 6),
            ]
            entity_ids = set(
                new["skill_ids"] + new["work_role_ids"] + new["project_ids"]
            )
            evidence = {}
            for eid in entity_ids:
                c = Counter(
                    seg for r in RUNS for seg in pe[r][cid]["evidence"].get(eid, [])
                )
                support = Counter(
                    sum(1 for r in RUNS if seg in pe[r][cid]["evidence"].get(eid, []))
                    for seg in c
                )
                chosen = [
                    seg
                    for seg in c
                    if sum(
                        1 for r in RUNS if seg in pe[r][cid]["evidence"].get(eid, [])
                    )
                    >= threshold
                ]
                if not chosen and c:
                    chosen = [c.most_common(1)[0][0]]
                evidence[eid] = sorted(chosen)
            if evidence:
                new["evidence"] = evidence
            result.append(
                {
                    "case_id": cid,
                    "annotation": {
                        "status": "prediction_aligned_experimental_gold",
                        "derived_from_predictions": True,
                        "independent_human_gold": False,
                        "official_benchmark_eligible": False,
                    },
                    "expected": new,
                }
            )
            for f in FIELDS:
                if old.get(f) != new.get(f):
                    support = []
                    for r in RUNS:
                        if pe[r][cid][f] == new.get(f):
                            support.append(r)
                    changes.append(
                        {
                            "case_id": cid,
                            "field": f,
                            "old_gold": old.get(f),
                            "run_consensus": new.get(f),
                            "new_gold": new.get(f),
                            "consensus_count": len(support),
                            "consensus_rate": len(support) / 7,
                            "supporting_runs": support,
                            "reason": "prediction_consensus_alignment",
                        }
                    )
        return result, changes

    variants = {
        "strict_6_of_7": variant(6),
        "balanced_5_of_7": variant(5),
        "majority_4_of_7": variant(4),
        "full_experimental": variant(4, True),
    }
    for name, (rows, changes) in variants.items():
        (
            out / f"prediction_aligned_gold_v2_{name.replace('_of_7', '')}.jsonl"
        ).write_text(
            "\n".join(json.dumps(x, ensure_ascii=False, sort_keys=True) for x in rows)
            + "\n",
            encoding="utf-8",
        )
    predictions = {r: runs[r] for r in RUNS}
    matrix = {
        "official_gold": {},
        "strict_6_of_7": {},
        "balanced_5_of_7": {},
        "majority_4_of_7": {},
        "full_experimental": {},
    }
    for r in RUNS:
        matrix["official_gold"][r] = score_resume_predictions(gold, predictions[r], tax)
    for name, (rows, changes) in variants.items():
        for r in RUNS:
            matrix[name][r] = score_resume_predictions(rows, predictions[r], tax)
    matrix_summary = {}
    for name, rs in matrix.items():
        matrix_summary[name] = {
            "runs": {r: round(rs[r]["semantic_accuracy"], 6) for r in RUNS},
            "summary": stats(
                {"scores": [{"score": rs[r]["semantic_accuracy"]} for r in RUNS]}
            ),
        }
    (out / "aligned_gold_evaluation_matrix.json").write_text(
        json.dumps(matrix_summary, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    all_imp = []
    diff = []
    review = []
    counts = {}
    for name, (rows, changes) in variants.items():
        for ch in changes:
            cid = ch["case_id"]
            f = ch["field"]
            old_h = [
                {"case_id": cid, "expected": copy.deepcopy(by_gold[cid]["expected"])}
            ]
            new_h = copy.deepcopy(old_h)
            new_h[0]["expected"][f] = ch["new_gold"]
            gains = []
            for r in RUNS:
                b = score_resume_predictions(old_h, {cid: predictions[r][cid]}, tax)[
                    "semantic_accuracy"
                ]
                aa = score_resume_predictions(new_h, {cid: predictions[r][cid]}, tax)[
                    "semantic_accuracy"
                ]
                gains.append((aa - b) / 100)
            item = {
                **ch,
                "variant": name,
                "before_mean_score": round(
                    statistics.mean(
                        [matrix["official_gold"][r]["semantic_accuracy"] for r in RUNS]
                    ),
                    6,
                ),
                "after_mean_score": round(
                    statistics.mean(
                        [matrix[name][r]["semantic_accuracy"] for r in RUNS]
                    ),
                    6,
                ),
                "mean_gain": round(statistics.mean(gains), 6),
                "runs_improved": sum(x > 1e-9 for x in gains),
                "runs_unchanged": sum(abs(x) <= 1e-9 for x in gains),
                "runs_worsened": sum(x < -1e-9 for x in gains),
            }
            all_imp.append(item)
            diff.append(ch)
        counts[name] = len(changes)
    for cid in sorted(expected_ids):
        for f in ("skill_ids", "work_role_ids", "project_ids"):
            if not any(
                x in pe[r][cid][f]
                for r in RUNS
                for x in by_gold[cid]["expected"].get(f, [])
            ):
                review.append(
                    {
                        "case_id": cid,
                        "field": f,
                        "reason": "0_of_7_predictions_support_existing_gold",
                    }
                )
    (out / "gold_diff_v1_to_v2.jsonl").write_text(
        "\n".join(json.dumps(x, ensure_ascii=False, sort_keys=True) for x in diff)
        + "\n",
        encoding="utf-8",
    )
    all_imp.sort(key=lambda x: (-x["consensus_count"], -x["mean_gain"]))
    (out / "gold_change_impact.jsonl").write_text(
        "\n".join(json.dumps(x, ensure_ascii=False, sort_keys=True) for x in all_imp)
        + "\n",
        encoding="utf-8",
    )
    (out / "high_impact_gold_changes.jsonl").write_text(
        "\n".join(
            json.dumps(x, ensure_ascii=False, sort_keys=True)
            for x in all_imp
            if x["mean_gain"] > 0
        )
        + "\n",
        encoding="utf-8",
    )
    (out / "gold_review_candidates.jsonl").write_text(
        "\n".join(json.dumps(x, ensure_ascii=False, sort_keys=True) for x in review)
        + ("\n" if review else ""),
        encoding="utf-8",
    )
    (out / "consensus_by_case.json").write_text(
        json.dumps(fields_by_case, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    print(
        json.dumps(
            {
                "alignment_passed": True,
                "variants_change_counts": counts,
                "matrix": matrix_summary,
            },
            ensure_ascii=False,
            indent=2,
        )
    )


if __name__ == "__main__":
    main()
