"""Build judge inputs from the public matching input and subject outputs.

This module intentionally never opens ``expected/``.  A missing prediction is
represented as an empty subject output so it remains a failed case instead of
silently disappearing from the denominator.
"""

from __future__ import annotations

from collections.abc import Mapping
import hashlib
import json
from pathlib import Path
import re
from typing import Any

from .matching_judge import (
    MatchingJudgeCase,
    MatchingJudgeEvidence,
    MatchingJudgeRequirement,
)


_CASE_SUFFIX = re.compile(r"_(\d+)$")
_EMAIL = re.compile(r"\b[A-Z0-9._%+-]+@[A-Z0-9.-]+\.[A-Z]{2,}\b", re.I)
_PHONE = re.compile(r"(?<!\d)(?:\+?\d[\d\s().-]{7,}\d)(?!\d)")
_HTML_TAG = re.compile(r"<[^>]+>")
_TRAILING_PUNCTUATION = "。；;，,、:：.!！?？"


def build_matching_judge_cases(
    dataset_dir: Path,
    predictions_path: Path,
    *,
    limit: int | None = None,
) -> list[MatchingJudgeCase]:
    """Join matching inputs with subject predictions without loading gold labels."""

    if limit is not None and limit < 1:
        raise ValueError("limit 必须大于等于 1")
    inputs_dir = dataset_dir / "inputs"
    jd_rows = _load_jsonl(inputs_dir / "jd_cases.jsonl")
    resume_rows = _load_jsonl(inputs_dir / "resume_cases.jsonl")
    matching_rows = _load_jsonl(inputs_dir / "matching_cases.jsonl")
    predictions = load_matching_predictions(predictions_path)
    jds = _index_rows(jd_rows, "case_id")
    resumes = _index_rows(resume_rows, "case_id")
    taxonomy_catalog = _load_taxonomy_catalog(dataset_dir / "taxonomy.json")
    taxonomy_labels = _taxonomy_labels(taxonomy_catalog)

    cases: list[MatchingJudgeCase] = []
    for match_row in sorted(matching_rows, key=lambda item: str(item.get("case_id", ""))):
        case_id = _required_string(match_row, "case_id")
        job_case_id = matching_job_case_id(case_id)
        resume_case_id = _required_string(match_row, "resume_case_id")
        job = jds.get(job_case_id)
        resume = resumes.get(resume_case_id)
        if job is None:
            raise ValueError(f"{case_id} 找不到对应岗位输入 {job_case_id}")
        if resume is None:
            raise ValueError(f"{case_id} 找不到简历输入 {resume_case_id}")
        prediction = predictions.get(case_id)
        subject_output = prediction if prediction is not None else {}
        target_job = match_row.get("target_job")
        if not isinstance(target_job, Mapping):
            target_job = {}
        candidate = match_row.get("candidate")
        if not isinstance(candidate, Mapping):
            candidate = {}
        contract = _target_job_contract(
            case_id=case_id,
            target_job=target_job,
            labels=taxonomy_labels,
        )
        cases.append(
            _build_case(
                case_id=case_id,
                job=job,
                resume=resume,
                subject_output=subject_output,
                target_job_contract=contract,
                metadata={
                    "dataset_split": match_row.get("dataset_split", "unknown"),
                    "job_case_id": job_case_id,
                    "resume_case_id": resume_case_id,
                    "job_version_id": target_job.get("job_version_id"),
                    "job_input_source": (
                        "target_job_contract" if contract is not None else "jd_input"
                    ),
                    "scoring_policy": (
                        {
                            "name": "required_skill_coverage_plus_project_scenario",
                            # 与金标数据集 1.0.2 / 方案 §5.4 同一把尺：四个必备锚点命中
                            # 3–4 个为 excellent、2 个 good、1 个 fair、0 个 poor。
                            "required_skill_level_map": {
                                "4": "excellent",
                                "3": "excellent",
                                "2": "good",
                                "1": "fair",
                                "0": "poor",
                            },
                            "preferred_is_non_gating": True,
                            "unknown_is_not_contradiction": True,
                        }
                        if contract is not None
                        else None
                    ),
                    "job_contract": {
                        "required_skill_ids": _string_values(
                            target_job.get("required_skill_ids")
                        ),
                        "preferred_skill_ids": _string_values(
                            target_job.get("preferred_skill_ids")
                        ),
                        "scenario_ids": _string_values(target_job.get("scenario_ids")),
                    },
                    "candidate_contract": {
                        "skill_ids": _string_values(candidate.get("skill_ids")),
                        "project_ids": _string_values(candidate.get("project_ids")),
                        "evidence_policy": candidate.get("evidence_policy"),
                    },
                    "skill_catalog": taxonomy_catalog.get("skill", {}),
                    "rubric_version": match_row.get("rubric_version"),
                    "subject_prediction_present": prediction is not None,
                },
            )
        )
        if limit is not None and len(cases) >= limit:
            break
    return cases


def load_matching_predictions(path: Path) -> dict[str, dict[str, Any]]:
    """Load subject output rows keyed by case id; duplicate IDs are rejected."""

    rows = _load_jsonl(path)
    predictions: dict[str, dict[str, Any]] = {}
    for row in rows:
        case_id = _required_string(row, "case_id")
        if case_id in predictions:
            raise ValueError(f"预测文件存在重复 case_id: {case_id}")
        nested = row.get("prediction")
        if isinstance(nested, Mapping):
            output = dict(nested)
        else:
            output = {key: value for key, value in row.items() if key != "case_id"}
        predictions[case_id] = output
    return predictions


def matching_job_case_id(matching_case_id: str) -> str:
    """Map the pinned acceptance naming convention without guessing arbitrary IDs."""

    match = _CASE_SUFFIX.search(matching_case_id)
    if match is None or not matching_case_id.startswith("match_"):
        raise ValueError(
            f"无法从 matching case_id 推导岗位输入: {matching_case_id!r}"
        )
    return f"jd_{match.group(1)}"


def _build_case(
    *,
    case_id: str,
    job: Mapping[str, Any],
    resume: Mapping[str, Any],
    subject_output: Mapping[str, Any],
    target_job_contract: tuple[
        str, tuple[MatchingJudgeRequirement, ...], tuple[MatchingJudgeEvidence, ...]
    ] | None,
    metadata: Mapping[str, Any],
) -> MatchingJudgeCase:
    resume_segments = _segments(resume, label=f"{case_id} 简历")
    candidate_evidence = tuple(
        MatchingJudgeEvidence(
            evidence_segment_id=segment_id,
            source="candidate",
            text=_redact(text),
        )
        for segment_id, text in resume_segments
    )
    if target_job_contract is None:
        job_segments = _segments(job, label=f"{case_id} 岗位")
        job_title = _job_title(job)
        job_evidence = tuple(
            MatchingJudgeEvidence(
                evidence_segment_id=segment_id,
                source="job",
                text=_redact(text),
            )
            for segment_id, text in job_segments
        )
        requirements = _requirements(case_id, job_segments)
    else:
        job_title, requirements, job_evidence = target_job_contract
    return MatchingJudgeCase(
        case_id=case_id,
        job_title=job_title,
        requirements=requirements,
        job_evidence=job_evidence,
        candidate_evidence=candidate_evidence,
        subject_output=dict(subject_output),
        metadata=dict(metadata),
    )


def _target_job_contract(
    *,
    case_id: str,
    target_job: Mapping[str, Any],
    labels: Mapping[str, Mapping[str, str]],
) -> tuple[str, tuple[MatchingJudgeRequirement, ...], tuple[MatchingJudgeEvidence, ...]] | None:
    """Build judge material from the matching case's versioned job contract.

    Matching inputs carry the canonical job contract directly.  The synthetic
    acceptance data deliberately stores JD text in a separate role-major order,
    so deriving ``jd_<matching suffix>`` silently pairs several cases with the
    wrong role.  Using the contract avoids that positional join and keeps the
    judge aligned with the same required/preferred/scenario inputs consumed by
    the matching system.
    """

    required = _string_values(target_job.get("required_skill_ids"))
    preferred = _string_values(target_job.get("preferred_skill_ids"))
    scenarios = _string_values(target_job.get("scenario_ids"))
    if not (required or preferred or scenarios):
        return None

    role_id = str(target_job.get("role_id") or "").strip()
    role_label = labels.get("role", {}).get(role_id, role_id or "未命名岗位")
    job_evidence: list[MatchingJudgeEvidence] = []
    requirements: list[MatchingJudgeRequirement] = []

    def add_group(
        *,
        group: str,
        category: str,
        necessity: str,
        values: tuple[str, ...],
        label_kind: str,
        prefix: str,
    ) -> None:
        if not values:
            return
        evidence_id = f"job:{case_id}:{group}"
        names = tuple(labels.get(label_kind, {}).get(value, value) for value in values)
        job_evidence.append(
            MatchingJudgeEvidence(
                evidence_segment_id=evidence_id,
                source="job",
                text=f"{prefix}：{'、'.join(names)}",
            )
        )
        for ordinal, (value, name) in enumerate(zip(values, names, strict=True), 1):
            requirements.append(
                MatchingJudgeRequirement(
                    requirement_id=f"requirement:{case_id}:{group}:{ordinal}",
                    category=category,
                    necessity=necessity,
                    statement=f"{prefix}：{name}",
                    job_evidence_segment_ids=(evidence_id,),
                )
            )

    add_group(
        group="required",
        category="skill",
        necessity="required",
        values=required,
        label_kind="skill",
        prefix="必备技能",
    )
    add_group(
        group="preferred",
        category="skill",
        necessity="preferred",
        values=preferred,
        label_kind="skill",
        prefix="加分技能",
    )
    add_group(
        group="scenario",
        category="scenario",
        necessity="core",
        values=scenarios,
        label_kind="scenario",
        prefix="典型应用场景",
    )
    return role_label, tuple(requirements), tuple(job_evidence)


def _string_values(value: Any) -> tuple[str, ...]:
    if not isinstance(value, list):
        return ()
    return tuple(item.strip() for item in value if isinstance(item, str) and item.strip())


def _load_taxonomy_catalog(path: Path) -> dict[str, dict[str, dict[str, Any]]]:
    if not path.exists():
        return {}
    payload = json.loads(path.read_text(encoding="utf-8"))
    concepts = payload.get("concepts")
    if not isinstance(concepts, Mapping):
        return {}
    catalog: dict[str, dict[str, dict[str, Any]]] = {}
    for kind, entries in concepts.items():
        if not isinstance(entries, list):
            continue
        kind_catalog: dict[str, dict[str, Any]] = {}
        for entry in entries:
            if not isinstance(entry, Mapping):
                continue
            identifier = entry.get("id")
            label = entry.get("label")
            if isinstance(identifier, str) and isinstance(label, str) and label.strip():
                aliases = [
                    alias.strip()
                    for alias in entry.get("aliases", [])
                    if isinstance(alias, str) and alias.strip()
                ]
                kind_catalog[identifier] = {
                    "label": label.strip(),
                    "aliases": aliases,
                }
        catalog[str(kind)] = kind_catalog
    return catalog


def _taxonomy_labels(
    catalog: Mapping[str, Mapping[str, Mapping[str, Any]]],
) -> dict[str, dict[str, str]]:
    return {
        kind: {
            identifier: str(entry.get("label"))
            for identifier, entry in entries.items()
            if isinstance(entry.get("label"), str) and entry.get("label")
        }
        for kind, entries in catalog.items()
    }


def _requirements(
    case_id: str,
    segments: tuple[tuple[str, str], ...],
) -> tuple[MatchingJudgeRequirement, ...]:
    requirements: list[MatchingJudgeRequirement] = []
    for segment_id, raw_text in segments:
        text = _clean_segment_text(raw_text)
        prefix, value = _prefix_and_value(text)
        prefix_lower = prefix.casefold()
        if "必备技能" in prefix or "required skill" in prefix_lower:
            category = "skill"
            necessity = "required"
            statements = _split_skill_statements(value)
        elif "加分技能" in prefix or "preferred skill" in prefix_lower:
            category = "skill"
            necessity = "preferred"
            statements = _split_skill_statements(value)
        elif "职责" in prefix or "responsibilit" in prefix_lower:
            category = "responsibility"
            necessity = "core"
            statements = (text,)
        elif "典型应用场景" in prefix or "application scenario" in prefix_lower:
            category = "scenario"
            necessity = "core"
            statements = (text,)
        elif "说明" in prefix or "note" in prefix_lower:
            category = "constraint"
            necessity = "informational"
            statements = (text,)
        elif "岗位" in prefix or "job" in prefix_lower:
            category = "mission"
            necessity = "core"
            statements = (text,)
        else:
            category = "qualification"
            necessity = "preferred"
            statements = (text,)
        for ordinal, statement in enumerate(statements, start=1):
            cleaned = statement.strip(_TRAILING_PUNCTUATION + " ")
            if not cleaned:
                continue
            requirement_id = _requirement_id(
                case_id,
                segment_id,
                ordinal,
                cleaned,
            )
            requirements.append(
                MatchingJudgeRequirement(
                    requirement_id=requirement_id,
                    category=category,
                    necessity=necessity,
                    statement=cleaned,
                    job_evidence_segment_ids=(segment_id,),
                )
            )
    if not requirements:
        raise ValueError(f"{case_id} 岗位没有可评审要求")
    return tuple(requirements)


def _segments(
    record: Mapping[str, Any],
    *,
    label: str,
) -> tuple[tuple[str, str], ...]:
    raw_segments = record.get("segments")
    if not isinstance(raw_segments, list):
        raise ValueError(f"{label} 缺少 segments 数组")
    result: list[tuple[str, str]] = []
    seen: set[str] = set()
    for index, raw_segment in enumerate(raw_segments, start=1):
        if not isinstance(raw_segment, Mapping):
            raise ValueError(f"{label} 第 {index} 个 segment 不是对象")
        segment_id = raw_segment.get("segment_id")
        text = raw_segment.get("text")
        if not isinstance(segment_id, str) or not segment_id.strip():
            raise ValueError(f"{label} 第 {index} 个 segment 缺少 segment_id")
        if not isinstance(text, str) or not text.strip():
            raise ValueError(f"{label} 第 {index} 个 segment 缺少文本")
        normalized_id = segment_id.strip()
        if normalized_id in seen:
            raise ValueError(f"{label} segment_id 重复: {normalized_id}")
        seen.add(normalized_id)
        result.append((normalized_id, text.strip()))
    if not result:
        raise ValueError(f"{label} segments 不能为空")
    return tuple(result)


def _job_title(job: Mapping[str, Any]) -> str:
    explicit = job.get("title")
    if isinstance(explicit, str) and explicit.strip():
        return _redact(explicit.strip())
    raw_text = job.get("raw_text")
    if isinstance(raw_text, str):
        match = re.search(r"岗位[:：]\s*([^；;\n]+)", raw_text)
        if match:
            return _redact(match.group(1).strip())
    case_id = job.get("case_id")
    return str(case_id or "未命名岗位")


def _prefix_and_value(text: str) -> tuple[str, str]:
    if "：" in text:
        prefix, value = text.split("：", 1)
        return prefix, value
    if ":" in text:
        prefix, value = text.split(":", 1)
        return prefix, value
    return text, text


def _split_skill_statements(value: str) -> tuple[str, ...]:
    cleaned = _clean_segment_text(value)
    parts = re.split(r"[、,，;；|]+", cleaned)
    values = tuple(
        part.strip(_TRAILING_PUNCTUATION + " \t\r\n-")
        for part in parts
        if part.strip(_TRAILING_PUNCTUATION + " \t\r\n-")
    )
    return values or (cleaned,)


def _clean_segment_text(text: str) -> str:
    return _HTML_TAG.sub(" ", text).strip()


def _redact(text: str) -> str:
    redacted = _EMAIL.sub("[EMAIL_REDACTED]", text)
    return _PHONE.sub("[PHONE_REDACTED]", redacted)


def _requirement_id(case_id: str, segment_id: str, ordinal: int, statement: str) -> str:
    digest = hashlib.sha256(
        f"{case_id}\x1f{segment_id}\x1f{ordinal}\x1f{statement}".encode("utf-8")
    ).hexdigest()[:24]
    return f"requirement_{digest}"


def _load_jsonl(path: Path) -> list[dict[str, Any]]:
    if not path.exists():
        raise FileNotFoundError(path)
    rows: list[dict[str, Any]] = []
    for line_number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
        if not line.strip():
            continue
        try:
            value = json.loads(line)
        except json.JSONDecodeError as error:
            raise ValueError(f"{path}:{line_number} 不是合法 JSONL") from error
        if not isinstance(value, dict):
            raise ValueError(f"{path}:{line_number} 必须是 JSON 对象")
        rows.append(value)
    return rows


def _index_rows(rows: list[dict[str, Any]], key: str) -> dict[str, dict[str, Any]]:
    indexed: dict[str, dict[str, Any]] = {}
    for row in rows:
        value = _required_string(row, key)
        if value in indexed:
            raise ValueError(f"输入存在重复 {key}: {value}")
        indexed[value] = row
    return indexed


def _required_string(row: Mapping[str, Any], key: str) -> str:
    value = row.get(key)
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"缺少非空字段 {key}")
    return value.strip()


__all__ = [
    "build_matching_judge_cases",
    "load_matching_predictions",
    "matching_job_case_id",
]
