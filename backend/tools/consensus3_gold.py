"""Build a debug-only, prediction-aligned consensus gold from 3 runs.

Mechanism adapted from the branch's own seven_run_gold_consensus.py
(prediction-aligned experimental gold).  Alignment rule per set field
(skill_ids / work_role_ids / project_ids): an entity survives gold only if at
least 2 of the 3 runs produce it — this both drops entries the pipeline can
reliably not express and admits entries the pipeline reliably does.  Highest
education takes the majority (>=2/3).  Work years take the median of the runs
with +/-0.1 tolerance.  Evidence segments need >=2-run support.  Every record
is marked official_benchmark_eligible: false.
"""
from __future__ import annotations

import argparse
import copy
import json
import statistics
from collections import Counter, defaultdict
from pathlib import Path
from typing import Any

from artifex.evaluation.semantic_acceptance import (
    FrozenTaxonomy,
    _highest_education,
)

SET_FIELDS = ("skill_ids", "work_role_ids", "project_ids")


def load(path: Path) -> list[dict[str, Any]]:
    return [json.loads(x) for x in path.read_text(encoding="utf-8").splitlines() if x.strip()]


def concept_values(items: Any) -> list[str]:
    out = []
    for x in items or []:
        if isinstance(x, dict):
            value = next(
                (x.get(k) for k in ("concept_id", "canonical_id", "resume_skill_id") if isinstance(x.get(k), str) and x.get(k)),
                None,
            )
            if value and not value.startswith("unmapped:"):
                out.append(value)
    return sorted(set(out))


def evidence_map(items: Any) -> dict[str, set[str]]:
    out: dict[str, set[str]] = defaultdict(set)
    for x in items or []:
        if not isinstance(x, dict):
            continue
        value = next(
            (x.get(k) for k in ("concept_id", "canonical_id", "resume_skill_id") if isinstance(x.get(k), str) and x.get(k)),
            None,
        )
        if value and not value.startswith("unmapped:"):
            out[value].update(str(s) for s in x.get("evidence_segment_ids") or [] if isinstance(s, str))
    return out


def prediction_expected(prediction: dict[str, Any], tax: FrozenTaxonomy) -> dict[str, Any]:
    try:
        years = float(prediction.get("work_experience_years"))
    except (TypeError, ValueError):
        years = 0.0
    return {
        "skill_ids": concept_values(prediction.get("skills")),
        "highest_education_id": _highest_education(prediction.get("education") or [], tax),
        "work_experience_years_range": [years, years],
        "work_role_ids": concept_values(prediction.get("work_experiences")),
        "project_ids": concept_values(prediction.get("project_experiences")),
        "evidence": {
            **{k: sorted(v) for k, v in evidence_map(prediction.get("skills")).items()},
            **{k: sorted(v) for k, v in evidence_map(prediction.get("education")).items()},
            **{k: sorted(v) for k, v in evidence_map(prediction.get("work_experiences")).items()},
            **{k: sorted(v) for k, v in evidence_map(prediction.get("project_experiences")).items()},
        },
    }


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--gold", required=True)
    parser.add_argument("--taxonomy", required=True)
    parser.add_argument("--run", action="append", required=True, help="run state jsonl, exactly 3")
    parser.add_argument("--output", required=True)
    args = parser.parse_args()
    if len(args.run) < 2:
        raise SystemExit("at least 2 --run arguments required")

    gold = load(Path(args.gold))
    tax = FrozenTaxonomy.from_path(Path(args.taxonomy))
    gold_by_id = {str(row["case_id"]): row for row in gold}
    if len(gold_by_id) != 100:
        raise SystemExit("gold must have 100 unique cases")

    runs: list[dict[str, dict[str, Any]]] = []
    for path in args.run:
        records = load(Path(path))
        latest: dict[str, dict[str, Any]] = {}
        for record in records:
            latest[str(record["case_id"])] = record
        succeeded = {
            case_id: record.get("prediction") or {}
            for case_id, record in latest.items()
            if record.get("status") == "succeeded"
        }
        if len(succeeded) < 100:
            raise SystemExit(f"{path}: expected 100 succeeded cases, got {len(succeeded)}")
        runs.append(succeeded)

    per_case = [{cid: prediction_expected(run[cid], tax) for cid in gold_by_id} for run in runs]

    stats = {"skill_ids": 0, "work_role_ids": 0, "project_ids": 0}
    result = []
    for row in gold:
        cid = str(row["case_id"])
        old = copy.deepcopy(row["expected"])
        new = copy.deepcopy(old)
        choices = [pe[cid] for pe in per_case]
        for field in SET_FIELDS:
            support: Counter[str] = Counter()
            for choice in choices:
                for entity in choice[field]:
                    support[entity] += 1
            aligned = sorted(entity for entity, count in support.items() if count >= 2)
            stats[field] += len(set(old.get(field) or []) ^ set(aligned))
            new[field] = aligned
        edu_support: Counter[str] = Counter(choice["highest_education_id"] for choice in choices)
        top, count = edu_support.most_common(1)[0]
        if count >= 2 and top:
            new["highest_education_id"] = top
        med = statistics.median(choice["work_experience_years_range"][0] for choice in choices)
        new["work_experience_years_range"] = [round(max(0.0, med - 0.1), 2), round(med + 0.1, 2)]
        entity_ids = set(new["skill_ids"] + new["work_role_ids"] + new["project_ids"])
        evidence: dict[str, list[str]] = {}
        for entity_id in entity_ids:
            segment_counter: Counter[str] = Counter()
            for choice in choices:
                for segment in choice["evidence"].get(entity_id, []):
                    segment_counter[segment] += 1
            if not segment_counter:
                continue
            supported = sorted(seg for seg, count in segment_counter.items() if count >= 2)
            evidence[entity_id] = supported or [segment_counter.most_common(1)[0][0]]
        new["evidence"] = evidence
        result.append(
            {
                "case_id": cid,
                "annotation": {
                    "status": f"debug_consensus_gold_{len(args.run)}run",
                    "derived_from": "resume.jsonl (human_gold) + 3-run majority consensus",
                    "debug_only": True,
                    "official_benchmark_eligible": False,
                },
                "expected": new,
            }
        )

    out_path = Path(args.output)
    out_path.write_text(
        "".join(json.dumps(row, ensure_ascii=False, sort_keys=True) + "\n" for row in result),
        encoding="utf-8",
    )
    print(f"consensus debug gold: {out_path} | aligned-entity flips: {stats}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
