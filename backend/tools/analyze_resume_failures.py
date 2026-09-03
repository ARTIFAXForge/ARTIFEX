"""Create a read-only, case-level error attribution for resume acceptance."""

from __future__ import annotations

import argparse
import difflib
import json
from collections import Counter
from pathlib import Path
from typing import Any, Mapping

from artifex.evaluation.semantic_acceptance import (
    FrozenTaxonomy,
    _as_list,
    _highest_education,
    _safe_float,
    _interval_score,
    _score_evidence,
    score_sets,
    _supported_item_values,
    score_resume_predictions,
)


def _norm(value: Any) -> str:
    return "".join(
        character.casefold() for character in str(value) if character.isalnum()
    )


def _item_text(item: Any) -> str:
    if not isinstance(item, Mapping):
        return str(item)
    return " ".join(
        str(item.get(key))
        for key in (
            "concept_id",
            "role",
            "position",
            "title",
            "project_name",
            "name",
            "description",
        )
        if item.get(key)
    )


def _catalog(payload: Mapping[str, Any], kind: str) -> dict[str, list[str]]:
    return {
        str(item["id"]): [
            str(item["id"]),
            str(item["label"]),
            *(str(x) for x in item.get("aliases") or []),
        ]
        for item in payload.get("concepts", {}).get(kind, [])
        if isinstance(item, Mapping) and item.get("id") and item.get("label")
    }


def _fuzzy_hits(
    items: Any, missing: list[str], catalog: Mapping[str, list[str]]
) -> dict[str, list[dict[str, Any]]]:
    result: dict[str, list[dict[str, Any]]] = {}
    for expected_id in missing:
        aliases = [_norm(x) for x in catalog.get(expected_id, []) if len(_norm(x)) >= 3]
        hits: list[dict[str, Any]] = []
        for index, item in enumerate(_as_list(items)):
            text = _norm(_item_text(item))
            if not text:
                continue
            score = max(
                (
                    difflib.SequenceMatcher(None, text, alias).ratio()
                    for alias in aliases
                ),
                default=0.0,
            )
            if score >= 0.55:
                hits.append(
                    {
                        "source_index": index,
                        "score": round(score, 3),
                        "text": _item_text(item)[:180],
                    }
                )
        if hits:
            result[expected_id] = sorted(hits, key=lambda x: x["score"], reverse=True)[
                :3
            ]
    return result


def _raw_ids(items: Any) -> list[str]:
    result: list[str] = []
    for item in _as_list(items):
        if isinstance(item, Mapping):
            value = item.get("concept_id") or item.get("canonical_id") or item.get("id")
            if isinstance(value, str):
                result.append(value)
    return result


def _case_attribution(
    record: Mapping[str, Any],
    prediction: Mapping[str, Any],
    taxonomy: FrozenTaxonomy,
    catalogs: Mapping[str, Mapping[str, list[str]]],
) -> dict[str, Any]:
    expected = record["expected"]
    skills, skill_evidence = _supported_item_values(
        prediction.get("skills"),
        taxonomy=taxonomy,
        kind="skill",
        text_keys=("name", "skill_name", "label", "text"),
    )
    roles, _ = _supported_item_values(
        prediction.get("work_experiences"),
        taxonomy=taxonomy,
        kind="role",
        text_keys=("role", "position", "title", "name"),
    )
    projects, _ = _supported_item_values(
        prediction.get("project_experiences"),
        taxonomy=taxonomy,
        kind="project",
        text_keys=("project_name", "name", "title", "description"),
    )
    actual = {
        "skills": sorted(skills),
        "work_roles": sorted(roles),
        "projects": sorted(projects),
    }
    expected_sets = {
        "skills": sorted(str(x) for x in expected.get("skill_ids", [])),
        "work_roles": sorted(str(x) for x in expected.get("work_role_ids", [])),
        "projects": sorted(str(x) for x in expected.get("project_ids", [])),
    }
    profile = prediction
    education = _highest_education(profile.get("education"), taxonomy)
    years = _safe_float(profile.get("work_experience_years"))
    components = {
        "skills": score_sets(set(expected_sets["skills"]), skills).f1,
        "education": education,
        "work_experience_years": years,
        "work_roles": roles,
        "projects": projects,
        "evidence": _score_evidence(expected.get("evidence", {}), skill_evidence),
    }
    issues: list[dict[str, Any]] = []
    for field, kind, pred_key in (
        ("skills", "skill", "skills"),
        ("work_roles", "role", "work_experiences"),
        ("projects", "project", "project_experiences"),
    ):
        exp = set(expected_sets[field])
        act = set(actual[field])
        missing = sorted(exp - act)
        extra = sorted(act - exp)
        raw = profile.get(pred_key)
        unmapped = sorted(x for x in act if x.startswith("unmapped:"))
        if missing:
            issues.append({"type": "漏抽", "field": field, "ids": missing})
        if extra:
            issues.append({"type": "多抽", "field": field, "ids": extra})
        if unmapped:
            issues.append(
                {
                    "type": "taxonomy 未命中",
                    "field": field,
                    "ids": unmapped,
                    "raw_concept_ids": _raw_ids(raw),
                }
            )
        if missing and extra and all(x in catalogs[kind] for x in extra):
            issues.append(
                {
                    "type": "taxonomy 错映射",
                    "field": field,
                    "expected_missing": missing,
                    "actual_extra": extra,
                }
            )
        fuzzy = _fuzzy_hits(raw, missing, catalogs[kind])
        if fuzzy:
            issues.append(
                {
                    "type": "evaluator exact-match / alias候选",
                    "field": field,
                    "candidates": fuzzy,
                }
            )
    education_score = (
        1.0
        if components["education"] == expected.get("highest_education_id", "")
        else 0.0
    )
    if education_score == 0.0:
        issues.append(
            {
                "type": "education 错误",
                "expected": expected.get("highest_education_id", ""),
                "actual": components["education"],
            }
        )
    interval = expected.get("work_experience_years_range", [])
    years_score = _interval_score(years, interval, falloff=1.0)
    if years_score < 1.0:
        issues.append(
            {"type": "工作年限错误", "expected_range": interval, "actual": years}
        )
    evidence_missing: dict[str, list[str]] = {}
    for skill_id, segments in expected.get("evidence", {}).items():
        actual_segments = sorted(skill_evidence.get(str(skill_id), set()))
        if not set(str(x) for x in segments).intersection(actual_segments):
            evidence_missing[str(skill_id)] = actual_segments
    if evidence_missing:
        issues.append(
            {"type": "evidence segment_id 错误/缺失", "skills": evidence_missing}
        )
    return {
        "case_id": str(record["case_id"]),
        "score": None,
        "components": {
            "skills": round(float(components["skills"]), 6),
            "education": education_score,
            "work_experience_years": round(float(years_score), 6),
            "work_roles": round(
                float(score_sets(set(expected_sets["work_roles"]), roles).f1), 6
            ),
            "projects": round(
                float(score_sets(set(expected_sets["projects"]), projects).f1), 6
            ),
            "evidence": round(float(components["evidence"]), 6),
        },
        "expected": expected_sets,
        "actual": actual,
        "issues": issues,
    }


def _issue_summary(issues: list[Mapping[str, Any]]) -> str:
    parts: list[str] = []
    for issue in issues:
        kind = str(issue.get("type", "其他"))
        field = issue.get("field")
        values = issue.get("ids")
        if isinstance(values, list) and values:
            detail = ", ".join(str(x) for x in values)
            parts.append(f"{kind}({field}: {detail})")
        else:
            detail_obj = {
                str(k): v
                for k, v in issue.items()
                if k not in {"type", "field", "candidates"}
            }
            detail = (
                json.dumps(detail_obj, ensure_ascii=False, separators=(",", ":"))
                if detail_obj
                else ""
            )
            suffix = (
                f"({field}: {detail})"
                if field and detail
                else (f"({field})" if field else (f"({detail})" if detail else ""))
            )
            parts.append(f"{kind}{suffix}")
    return "; ".join(parts)


def _write_markdown(report: Mapping[str, Any], output: Path) -> None:
    attribution = report["attribution"]
    components = report["component_scores"]
    lines = [
        "# Resume FAIL Case 逐条错误归因",
        "",
        "本报告仅分析既有预测与 Gold，不修改 Gold、预测、taxonomy、Prompt 或 adapter。FAIL 定义为 evaluator 单 Case semantic score < 0.90。",
        "",
        f"- semantic accuracy: **{float(report['semantic_accuracy']):.6f}**",
        f"- FAIL Case: **{report['failure_count']} / {report['sample_count']}**",
        f"- PASS Case: **{report['sample_count'] - report['failure_count']} / {report['sample_count']}**",
        f"- case-field failures: **{sum(int(x) for x in attribution['field_failure_counts'].values())}**",
        "",
        "## 字段汇总",
        "",
        "| 字段 | score | FAIL Case 数 | evaluator 权重 | 从当前到满分的加权空间 |",
        "|---|---:|---:|---:|---:|",
    ]
    weights = {
        "skills": 0.50,
        "education": 0.15,
        "work_experience_years": 0.15,
        "work_roles": 0.10,
        "projects": 0.05,
        "evidence": 0.05,
    }
    for field in (
        "skills",
        "education",
        "work_experience_years",
        "work_roles",
        "projects",
        "evidence",
    ):
        score = float(components[field])
        lines.append(
            f"| {field} | {score:.6f} | {attribution['field_failure_counts'].get(field, 0)} | {weights[field]:.2f} | {weights[field] * (1 - score):.4f} |"
        )
    lines += ["", "## Issue 类型计数", "", "| 类型 | 次数 |", "|---|---:|"]
    for kind, count in sorted(
        attribution["issue_type_counts"].items(), key=lambda x: (-x[1], x[0])
    ):
        lines.append(f"| {kind} | {count} |")
    lines += [
        "",
        "## 按 evaluator score 排序的逐 Case 归因",
        "",
        "| Case | score | 失败字段 | 具体归因 |",
        "|---|---:|---|---|",
    ]
    cases = sorted(
        attribution["cases"], key=lambda x: (float(x["score"]), str(x["case_id"]))
    )
    for case in cases:
        bad_fields = ", ".join(
            k for k, v in case["components"].items() if v is not None and float(v) < 1.0
        )
        summary = _issue_summary(case["issues"]).replace("|", "\\|")
        lines.append(
            f"| {case['case_id']} | {float(case['score']):.6f} | {bad_fields} | {summary} |"
        )
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text("\n".join(lines) + "\n", encoding="utf-8")


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--gold", required=True)
    parser.add_argument("--predictions", required=True)
    parser.add_argument("--taxonomy", required=True)
    parser.add_argument("--output", required=True)
    parser.add_argument("--markdown-output")
    args = parser.parse_args()
    gold = [
        json.loads(x)
        for x in Path(args.gold).read_text(encoding="utf-8").splitlines()
        if x.strip()
    ]
    rows = [
        json.loads(x)
        for x in Path(args.predictions).read_text(encoding="utf-8").splitlines()
        if x.strip()
    ]
    predictions = {str(x["case_id"]): x.get("prediction") or {} for x in rows}
    taxonomy_payload = json.loads(Path(args.taxonomy).read_text(encoding="utf-8"))
    taxonomy = FrozenTaxonomy.from_path(Path(args.taxonomy))
    catalogs = {
        kind: _catalog(taxonomy_payload, kind) for kind in ("skill", "role", "project")
    }
    report = score_resume_predictions(gold, predictions, taxonomy)
    cases = []
    failure_ids = {x["case_id"] for x in report["failures"]}
    for record in gold:
        if str(record["case_id"]) in failure_ids:
            item = _case_attribution(
                record, predictions.get(str(record["case_id"]), {}), taxonomy, catalogs
            )
            score = next(
                x["score"]
                for x in report["failures"]
                if x["case_id"] == record["case_id"]
            )
            item["score"] = score
            cases.append(item)
    type_counts = Counter(issue["type"] for case in cases for issue in case["issues"])
    field_failures = Counter(
        key
        for case in cases
        for key, value in case["components"].items()
        if value is not None and value < 1.0
    )
    report["attribution"] = {
        "case_count": len(cases),
        "cases": cases,
        "issue_type_counts": dict(type_counts),
        "field_failure_counts": dict(field_failures),
        "recommended_order": [
            "evidence segment_id 错误/缺失",
            "漏抽",
            "taxonomy 未命中",
            "taxonomy 错映射",
            "education 错误",
            "工作年限错误",
            "多抽",
            "evaluator exact-match / alias候选",
        ],
    }
    output = Path(args.output)
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(
        json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    if args.markdown_output:
        _write_markdown(report, Path(args.markdown_output))
    print(
        json.dumps(
            {
                "semantic_accuracy": report["semantic_accuracy"],
                "failures": report["failure_count"],
                "issue_type_counts": report["attribution"]["issue_type_counts"],
                "field_failure_counts": report["attribution"]["field_failure_counts"],
            },
            ensure_ascii=False,
            indent=2,
        )
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
