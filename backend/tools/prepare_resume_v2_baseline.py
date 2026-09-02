"""Create the Resume-v2 baseline and JD freeze artifacts without model calls."""

from __future__ import annotations
import argparse
import hashlib
import json
from pathlib import Path


def sha(p: Path) -> str:
    h = hashlib.sha256()
    h.update(p.read_bytes())
    return h.hexdigest()


def load(p):
    return [
        json.loads(x) for x in p.read_text(encoding="utf-8").splitlines() if x.strip()
    ]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--root", required=True)
    ap.add_argument("--out", required=True)
    args = ap.parse_args()
    root = Path(args.root)
    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    jd_files = {
        "jd_prompt": root / "backend/src/artifex/llm/prompts/job_posting_extraction.py",
        "jd_prompt_experiment": root
        / "backend/src/artifex/llm/prompts/job_posting_extraction_experiment.py",
        "jd_schema": root / "contracts/data/job-extraction.schema.json",
        "jd_cleaning": root / "backend/src/artifex/cleaning/job_posting.py",
        "jd_extraction": root / "backend/src/artifex/extraction/job_posting.py",
        "jd_evaluator": root / "backend/src/artifex/evaluation/semantic_acceptance.py",
        "jd_taxonomy": root / "data/acceptance/resume-smoke-v2/taxonomy.json",
        "jd_benchmark_manifest": root / "data/acceptance/resume-smoke-v2/manifest.json",
        "jd_benchmark_inputs": root
        / "data/acceptance/resume-smoke-v2/inputs/jd_cases.jsonl",
        "jd_benchmark_gold": root / "data/acceptance/expected/jd.jsonl",
        "jd_entrypoint": root / "backend/src/artifex/extraction/job_posting.py",
    }
    files = {
        k: {
            "path": str(v),
            "exists": v.exists(),
            "sha256": sha(v) if v.exists() else None,
        }
        for k, v in jd_files.items()
    }
    freeze = {
        "manifest_version": "resume-v2-jd-freeze/1.0.0",
        "scope": "JD freeze before Resume-only refactor",
        "jd_files": files,
        "jd_normalization_config": {
            "status": "no standalone JD normalization config discovered; behavior is code/config embedded",
            "paths": [],
        },
        "jd_production_extraction_entrypoint": "backend/src/artifex/extraction/job_posting.py",
        "created_by": "prepare_resume_v2_baseline.py",
    }
    (out / "jd_freeze_manifest.json").write_text(
        json.dumps(freeze, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    failures = (
        root
        / "outputs/resume-openrouter-minimax-m3-free-prompt-catalog-100/reports/fail-case-attribution.json"
    )
    report = (
        json.loads(failures.read_text(encoding="utf-8")) if failures.exists() else {}
    )
    summary = {
        "scope": "Resume only",
        "baseline_source": str(failures),
        "official_gold_semantic_accuracy": report.get("semantic_accuracy"),
        "failure_count": report.get("failure_count"),
        "field_failure_counts": report.get("attribution", {}).get(
            "field_failure_counts", {}
        ),
        "issue_type_counts": report.get("attribution", {}).get("issue_type_counts", {}),
        "error_taxonomy": {
            "SKILL_MISSING": 0,
            "SKILL_EXTRA": 0,
            "SKILL_WRONG_TAXONOMY": 0,
            "SKILL_GRANULARITY": 0,
            "ROLE_MISSING": 0,
            "ROLE_EXTRA": 0,
            "ROLE_WRONG_BOUNDARY": 0,
            "PROJECT_MISSING": 0,
            "PROJECT_EXTRA": 0,
            "PROJECT_WRONG_BOUNDARY": 0,
            "EDUCATION_INFERRED": 0,
            "EDUCATION_MISSING": 0,
            "WORK_YEARS_DATE_ERROR": 0,
            "WORK_YEARS_SCOPE_ERROR": 0,
            "WORK_YEARS_OVERLAP_ERROR": 0,
            "EVIDENCE_WRONG_EXPERIENCE": 0,
            "EVIDENCE_HEADER_ONLY": 0,
            "EVIDENCE_INCOMPLETE": 0,
            "EVIDENCE_EXTRA": 0,
            "EVIDENCE_MISSING": 0,
        },
        "note": "Initial taxonomy buckets require the new Resume-only attribution pass; no JD errors included.",
    }
    (out / "resume_error_summary.json").write_text(
        json.dumps(summary, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    inputs = load(root / "data/acceptance/resume-smoke-v2/inputs/resume_cases.jsonl")
    gold = load(root / "data/acceptance/expected/resume.jsonl")
    selected = {
        str(x["case_id"])
        for x in (report.get("attribution", {}).get("cases", [])[:30] if report else [])
    }
    if not selected:
        selected = {str(x["case_id"]) for x in gold[:30]}
    (out / "resume_extraction_regression_30.jsonl").write_text(
        "\n".join(
            json.dumps(x, ensure_ascii=False)
            for x in inputs
            if str(x["case_id"]) in selected
        )
        + "\n",
        encoding="utf-8",
    )
    before = (
        "# Resume Extraction Architecture Before v2\n\n- Pipeline entrypoint: `backend/src/artifex/extraction/resume.py`\n- Prompt: `backend/src/artifex/llm/prompts/resume_extraction.py`\n- Shared evaluator: `backend/src/artifex/evaluation/semantic_acceptance.py`\n- Baseline official semantic accuracy: `"
        + str(report.get("semantic_accuracy"))
        + "`\n- This snapshot is descriptive; no JD behavior is changed by this artifact.\n"
    )
    (out / "resume_extraction_architecture_before.md").write_text(
        before, encoding="utf-8"
    )
    print(
        json.dumps(
            {
                "jd_freeze": str(out / "jd_freeze_manifest.json"),
                "resume_error_summary": str(out / "resume_error_summary.json"),
                "regression_cases": len(selected),
            },
            ensure_ascii=False,
            indent=2,
        )
    )


if __name__ == "__main__":
    main()
