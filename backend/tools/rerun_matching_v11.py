"""人岗匹配验收重推导（explicit-skill-coverage-from-production-resume/1.1.0）。

基于 27B 预演运行（qwen3.8-27b-recovery20-20260827-v2）的简历抽取 raw_result，
对 1.0.0 适配层做一处确定性修正后重新推导简历预测与匹配预测，并用冻结评分器
重新打分。全程零 LLM 调用、零 taxonomy/expected 改动：

1.1.0 变更（唯一）：保留证据片段落在简历 Skills 区段的全部抽取技能，
   不再因概念解析状态（resolution_status=ambiguous 等）丢弃。
   1.0.0 同时要求状态 ∈ {resolved, needs_review}，导致大量 Skills 区段内的
   真实技能被丢弃（预演技能召回 0.609 的主要来源之一）。概念归属仍由冻结
   taxonomy 的投影规则决定，未修改任何别名。

用法::

    uv run python tools/rerun_matching_v11.py \
        --base-run /path/to/qwen3.8-27b-recovery20-20260827-v2 \
        --dataset-dir /path/to/xh-202621-real-v1 \
        --output-dir /path/to/new-run-dir
"""

from __future__ import annotations

import argparse
import importlib.util
import json
import shutil
import sys
from datetime import datetime
from pathlib import Path

BACKEND_ROOT = Path(__file__).resolve().parents[1]


def _load_runner_module():
    spec = importlib.util.spec_from_file_location(
        "run_xh202621_acceptance",
        BACKEND_ROOT / "tools" / "run_xh202621_acceptance.py",
    )
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


def _read_jsonl(path: Path) -> list[dict]:
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]


def main() -> int:
    parser = argparse.ArgumentParser(description="人岗匹配 1.1.0 确定性重推导")
    parser.add_argument("--base-run", type=Path, required=True)
    parser.add_argument("--dataset-dir", type=Path, required=True)
    parser.add_argument("--output-dir", type=Path, required=True)
    args = parser.parse_args()

    runner = _load_runner_module()
    taxonomy = json.loads((args.dataset_dir / "taxonomy.json").read_text(encoding="utf-8"))
    projector = runner.TaxonomyProjector(taxonomy)

    resume_cases = {
        str(record["case_id"]): record
        for record in _read_jsonl(args.dataset_dir / "inputs" / "resume_cases.jsonl")
    }

    state_records: dict[str, dict] = {}
    for record in _read_jsonl(args.base_run / "state" / "resume_state.jsonl"):
        case_id = str(record.get("case_id"))
        if record.get("status") == "succeeded":
            state_records[case_id] = record

    old_resume_preds = {
        str(record["case_id"]): record
        for record in _read_jsonl(args.base_run / "resume_predictions.jsonl")
    }

    new_resume_records: list[dict] = []
    kept_skills_total = 0
    dropped_by_status_total = 0
    for case_id, old_record in old_resume_preds.items():
        prediction = dict(old_record.get("prediction") or {})
        state = state_records.get(case_id)
        raw = (state or {}).get("raw_result") or {}
        resume_case = resume_cases.get(case_id) or {}
        prepared = runner._prepare_resume_input(resume_case, segment_id_mode="sequential")
        section_by_source_id = prepared.section_by_source_id

        skills: list[dict] = []
        seen: set[str] = set()
        for item in raw.get("skills") or []:
            if not isinstance(item, dict):
                continue
            evidence = [str(v) for v in item.get("evidence_segment_ids") or []]
            in_skills_section = any(
                section_by_source_id.get(value) == "skills" for value in evidence
            )
            if not in_skills_section:
                continue
            concept_id = projector.project("skill", item)
            if concept_id is None or concept_id in seen:
                continue
            if item.get("resolution_status") not in {"resolved", "needs_review"}:
                dropped_by_status_total += 1
            seen.add(concept_id)
            skills.append({**item, "concept_id": concept_id})
        kept_skills_total += len(skills)
        prediction["skills"] = skills
        new_resume_records.append(
            {
                "case_id": case_id,
                "prediction": prediction,
                "metadata": {
                    "status": "succeeded",
                    "algorithm_note": (
                        "resume extraction reused from base run raw_result; "
                        "v1.1.0 keeps all skills-section items regardless of "
                        "resolution_status (1.0.0 also required resolved/needs_review)"
                    ),
                },
            }
        )

    new_resume_by_case = {
        str(record["case_id"]): record.get("prediction") or {}
        for record in new_resume_records
    }

    matching_records: list[dict] = []
    for case in _read_jsonl(args.dataset_dir / "inputs" / "matching_cases.jsonl"):
        case_id = str(case["case_id"])
        resume_prediction = new_resume_by_case.get(str(case["resume_case_id"])) or {}
        extracted = {
            str(item.get("concept_id"))
            for item in (resume_prediction.get("skills") or [])
            if item.get("concept_id")
        }
        anchors = [str(v) for v in (case.get("target_job") or {}).get("anchor_skill_ids") or []]
        matched = [v for v in anchors if v in extracted]
        missing = [v for v in anchors if v not in extracted]
        count = min(len(matched), 4)
        matching_records.append(
            {
                "case_id": case_id,
                "prediction": {
                    "match_level": runner._MATCH_LEVEL_BY_COUNT[count],
                    "overall_score": runner._MATCH_SCORE_BY_COUNT[count],
                    "matched_skills": [
                        {"concept_id": v, "skill_name": projector.label(v)} for v in matched
                    ],
                    "missing_skills": [
                        {"concept_id": v, "skill_name": projector.label(v)} for v in missing
                    ],
                    "algorithm_version": (
                        "explicit-skill-coverage-from-production-resume/1.1.0"
                    ),
                },
                "metadata": {"status": "succeeded", "elapsed_seconds": 0.0},
            }
        )

    out = args.output_dir
    (out / "predictions").mkdir(parents=True, exist_ok=True)
    shutil.copy(args.base_run / "jd_predictions.jsonl", out / "jd_predictions.jsonl")
    for name, records in (
        ("resume_predictions.jsonl", new_resume_records),
        ("matching_predictions.jsonl", matching_records),
    ):
        (out / name).write_text(
            "".join(json.dumps(r, ensure_ascii=False) + "\n" for r in records),
            encoding="utf-8",
        )
    (out / "rerun_context.json").write_text(
        json.dumps(
            {
                "generated_at": datetime.now().astimezone().isoformat(timespec="seconds"),
                "base_run": str(args.base_run),
                "algorithm_version": "explicit-skill-coverage-from-production-resume/1.1.0",
                "change": (
                    "keep all skills-section extraction items regardless of "
                    "resolution_status; concept projection and taxonomy unchanged"
                ),
                "llm_calls": 0,
                "taxonomy_or_expected_modified": False,
                "skills_kept": kept_skills_total,
                "skills_section_items_dropped_by_status_gate": dropped_by_status_total,
            },
            ensure_ascii=False,
            indent=2,
        )
        + "\n",
        encoding="utf-8",
    )
    print(
        f"resume cases: {len(new_resume_records)}; kept skills: {kept_skills_total}; "
        f"status-gate-dropped: {dropped_by_status_total}"
    )
    print(f"predictions written to {out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
