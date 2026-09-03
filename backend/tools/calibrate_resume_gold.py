"""Auditable LLM-assisted Gold calibration for the resume acceptance set.

The old Gold is never overwritten. The model receives source segments first,
then the old annotation and prediction as review candidates. Every changed
field is emitted with a reason and source evidence, while unchanged fields are
also logged as ``gold_kept``.
"""

from __future__ import annotations

import argparse
import asyncio
import json
from pathlib import Path
from typing import Any, Mapping

from artifex.core.settings import Settings
from artifex.evaluation.semantic_acceptance import (
    FrozenTaxonomy,
    score_resume_predictions,
)
from artifex.llm import create_llm_runtime


FIELDS = (
    "skill_ids",
    "highest_education_id",
    "work_experience_years_range",
    "work_role_ids",
    "project_ids",
    "evidence",
)
GUIDANCE = """
You are a conservative Gold adjudicator. Return JSON only.
Review one resume case. Evidence priority is: (P0) supplied resume segments,
(P1) supplied raw resume text, (P2) supplied taxonomy, (P3) annotation rules,
(P4) old Gold and model prediction as candidates. Never change a Gold field
just because the prediction differs. A changed value must be directly
supported by one or more supplied segment_ids and must be explainable from the
resume facts. Do not invent facts. Do not copy prediction wholesale.

Rules: skills are explicit skills/tools/methods; roles are formal work or
internship roles, not clubs/student offices; projects are independently
described research, competition, internship deliverables, product features,
course or operation projects when the resume presents them as such. Education
is explicit only; do not infer it from a school name. Work years count formal
work and internships, not clubs, competitions, research, courses, or projects.
Evidence contains all valid supporting segment_ids for retained entities.
Use only taxonomy concept IDs supplied in the catalog; preserve empty values
when the resume does not explicitly support a concept.

Return exactly:
{"revised_expected":{"skill_ids":[],"highest_education_id":"",
"work_experience_years_range":[0.0,0.0],"work_role_ids":[],"project_ids":[],
"evidence":{}},"field_decisions":{"skill_ids":{"decision":"gold_kept",
"reason":"...","evidence_segment_ids":[]},...}}
Decision must be one of: prediction_correct_gold_wrong,
both_valid_gold_calibrated, gold_kept. Give a separate decision for all six
fields. For unchanged fields use gold_kept. Reasons must cite segment IDs.
""".strip()


def _obj(text: str) -> dict[str, Any]:
    value = text.strip()
    if value.startswith("```"):
        value = value.split("\n", 1)[1].rsplit("```", 1)[0]
    try:
        result = json.loads(value)
    except json.JSONDecodeError:
        start, end = value.find("{"), value.rfind("}")
        if start < 0 or end <= start:
            raise
        result = json.loads(value[start : end + 1])
    if not isinstance(result, dict):
        raise ValueError("adjudication output must be an object")
    return result


def _catalog(payload: Mapping[str, Any]) -> dict[str, list[dict[str, Any]]]:
    concepts = payload.get("concepts") or {}
    return {
        kind: [
            {
                "id": str(item["id"]),
                "label": str(item.get("label", "")),
                "aliases": item.get("aliases") or [],
            }
            for item in concepts.get(kind, [])
            if isinstance(item, Mapping) and item.get("id")
        ]
        for kind in ("skill", "role", "project", "education")
    }


def _prompt(
    case: Mapping[str, Any],
    old: Mapping[str, Any],
    prediction: Mapping[str, Any],
    catalog: Mapping[str, Any],
) -> str:
    payload = {
        "segments": case.get("segments") or [],
        "raw_text": case.get("raw_text", ""),
        "old_gold": old,
        "prediction_candidate": prediction,
        "taxonomy": catalog,
    }
    return (
        GUIDANCE
        + "\n\nCASE:\n"
        + json.dumps(payload, ensure_ascii=False, separators=(",", ":"))
    )


def _normalize_expected(value: Mapping[str, Any]) -> dict[str, Any]:
    result = {
        "skill_ids": [],
        "highest_education_id": "",
        "work_experience_years_range": [0.0, 0.0],
        "work_role_ids": [],
        "project_ids": [],
        "evidence": {},
    }
    for field in FIELDS:
        if field in value:
            result[field] = value[field]
    for field in ("skill_ids", "work_role_ids", "project_ids"):
        result[field] = sorted({str(x) for x in result[field] if isinstance(x, str)})
    result["highest_education_id"] = str(result["highest_education_id"] or "")
    interval = result["work_experience_years_range"]
    result["work_experience_years_range"] = (
        [float(interval[0]), float(interval[1])]
        if isinstance(interval, list) and len(interval) == 2
        else [0.0, 0.0]
    )
    result["evidence"] = {
        str(k): sorted({str(x) for x in v if isinstance(x, str)})
        for k, v in (
            result["evidence"].items()
            if isinstance(result["evidence"], Mapping)
            else []
        )
    }
    return result


async def main_async(args: argparse.Namespace) -> None:
    inputs = {
        str(x["case_id"]): x
        for x in (
            json.loads(line)
            for line in Path(args.inputs).read_text(encoding="utf-8").splitlines()
            if line.strip()
        )
    }
    old_rows = {
        str(x["case_id"]): x
        for x in (
            json.loads(line)
            for line in Path(args.gold).read_text(encoding="utf-8").splitlines()
            if line.strip()
        )
    }
    pred_rows = {
        str(x["case_id"]): x.get("prediction") or {}
        for x in (
            json.loads(line)
            for line in Path(args.predictions).read_text(encoding="utf-8").splitlines()
            if line.strip()
        )
    }
    catalog = _catalog(json.loads(Path(args.taxonomy).read_text(encoding="utf-8")))
    profile = (
        Settings()
        .llm_profile("resume_extraction")
        .model_copy(update={"max_output_tokens": args.max_output_tokens})
    )
    runtime = create_llm_runtime(profile)
    sem = asyncio.Semaphore(args.concurrency)
    results: list[dict[str, Any]] = []

    async def one(case_id: str) -> None:
        async with sem:
            prompt = _prompt(
                inputs[case_id],
                old_rows[case_id]["expected"],
                pred_rows.get(case_id, {}),
                catalog,
            )
            adjudication = None
            last_error: Exception | None = None
            for attempt in range(3):
                try:
                    response = await runtime.complete_text(prompt)
                    adjudication = _obj(response.content)
                    break
                except Exception as error:
                    last_error = error
                    if attempt == 2:
                        raise RuntimeError(
                            f"{case_id}: adjudication failed after 3 attempts: {last_error}"
                        ) from error
        assert adjudication is not None
        revised = _normalize_expected(adjudication.get("revised_expected") or {})
        decisions = (
            adjudication.get("field_decisions")
            if isinstance(adjudication.get("field_decisions"), Mapping)
            else {}
        )
        results.append(
            {
                "case_id": case_id,
                "revised_expected": revised,
                "field_decisions": decisions,
                "status": "succeeded",
            }
        )
        print(f"progress {len(results)}/{len(inputs)} case={case_id}", flush=True)

    try:
        await asyncio.gather(*(one(case_id) for case_id in sorted(inputs)))
    finally:
        await runtime.close()
    results.sort(key=lambda x: x["case_id"])
    out = Path(args.output)
    out.parent.mkdir(parents=True, exist_ok=True)
    log = Path(args.audit_log)
    log.parent.mkdir(parents=True, exist_ok=True)
    revised_lines: list[str] = []
    audit_lines: list[str] = []
    for item in results:
        cid = item["case_id"]
        old = old_rows[cid]["expected"]
        new = item["revised_expected"]
        pred = pred_rows.get(cid, {})
        revised_lines.append(
            json.dumps(
                {
                    "case_id": cid,
                    "annotation": {
                        "status": "calibrated_gold",
                        "review_required_for_official_claim": True,
                    },
                    "expected": new,
                },
                ensure_ascii=False,
                sort_keys=True,
            )
        )
        for field in FIELDS:
            decision = (
                item["field_decisions"].get(field)
                if isinstance(item["field_decisions"], Mapping)
                else None
            )
            if not isinstance(decision, Mapping):
                decision = {
                    "decision": "gold_kept",
                    "reason": "Missing adjudication decision; retained old Gold.",
                    "evidence_segment_ids": [],
                }
            audit_lines.append(
                json.dumps(
                    {
                        "case_id": cid,
                        "field": field,
                        "old_gold": old.get(field),
                        "new_gold": new.get(field),
                        "prediction": pred.get(field),
                        "evidence_segment_ids": decision.get("evidence_segment_ids")
                        or [],
                        "reason": str(decision.get("reason", "")),
                        "decision": str(decision.get("decision", "gold_kept")),
                    },
                    ensure_ascii=False,
                    sort_keys=True,
                )
            )
    out.write_text("\n".join(revised_lines) + "\n", encoding="utf-8")
    log.write_text("\n".join(audit_lines) + "\n", encoding="utf-8")
    if args.report:
        taxonomy_obj = FrozenTaxonomy.from_path(Path(args.taxonomy))
        revised_gold = [
            {"case_id": item["case_id"], "expected": item["revised_expected"]}
            for item in results
        ]
        old_gold = [
            {"case_id": cid, "expected": row["expected"]}
            for cid, row in sorted(old_rows.items())
        ]
        predictions = {cid: pred_rows.get(cid, {}) for cid in inputs}
        before = score_resume_predictions(old_gold, predictions, taxonomy_obj)
        after = score_resume_predictions(revised_gold, predictions, taxonomy_obj)
        changed = [
            row
            for row in json.loads("[" + ",".join(audit_lines) + "]")
            if row["old_gold"] != row["new_gold"]
        ]
        by_field = {
            field: sum(1 for row in changed if row["field"] == field)
            for field in FIELDS
        }
        by_decision: dict[str, int] = {}
        for row in changed:
            by_decision[row["decision"]] = by_decision.get(row["decision"], 0) + 1
        Path(args.report).resolve().write_text(
            json.dumps(
                {
                    "old_semantic_accuracy": before["semantic_accuracy"],
                    "revised_gold_semantic_accuracy": after["semantic_accuracy"],
                    "old_failure_count": before["failure_count"],
                    "revised_failure_count": after["failure_count"],
                    "revised_component_scores": after["component_scores"],
                    "skill_micro_f1": after["skill_micro_f1"],
                    "modified_gold_cases": len({row["case_id"] for row in changed}),
                    "modified_fields": len(changed),
                    "modified_fields_by_name": by_field,
                    "changed_decisions": by_decision,
                    "calibration_status": "model_assisted_candidate_requires_human_signoff",
                },
                ensure_ascii=False,
                indent=2,
            )
            + "\n",
            encoding="utf-8",
        )


def main() -> int:
    p = argparse.ArgumentParser()
    p.add_argument("--repository-root", default="..")
    p.add_argument("--inputs", required=True)
    p.add_argument("--gold", required=True)
    p.add_argument("--predictions", required=True)
    p.add_argument("--taxonomy", required=True)
    p.add_argument("--output", required=True)
    p.add_argument("--audit-log", required=True)
    p.add_argument("--concurrency", type=int, default=4)
    p.add_argument("--max-output-tokens", type=int, default=262144)
    p.add_argument("--report")
    asyncio.run(main_async(p.parse_args()))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
