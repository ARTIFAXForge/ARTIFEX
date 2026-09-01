from __future__ import annotations

from hashlib import sha256
import json
from typing import Any, Mapping
import unicodedata

from pydantic import BaseModel, ConfigDict, Field, StringConstraints, model_validator
from typing_extensions import Annotated

from artifex.models.enums import JobLevel
from artifex.extraction.limits import (
    MAX_EXTRACTION_CATEGORY_CHARS,
    MAX_EXTRACTION_EVIDENCE_REFERENCES,
    MAX_EXTRACTION_EVIDENCE_TEXT_CHARS,
    MAX_EXTRACTION_IDENTIFIER_CHARS,
    MAX_EXTRACTION_RESPONSIBILITIES,
    MAX_EXTRACTION_SCENARIOS,
    MAX_EXTRACTION_SKILL_NAME_CHARS,
    MAX_EXTRACTION_SKILLS,
    MAX_EXTRACTION_TEXT_CHARS,
    MAX_EXTRACTION_TITLE_CHARS,
    MAX_EXTRACTION_WARNING_CHARS,
    MAX_EXTRACTION_WARNINGS,
)


CURRENT_EXTRACTION_SCHEMA_VERSION = "1.3.0"
NORMALIZER_VERSION = "extraction-normalizer/1.2"
DIFF_VERSION = "extraction-diff/1.0"

Confidence = Annotated[float, Field(ge=0, le=1)]
ExtractionIdentifier = Annotated[
    str,
    StringConstraints(
        strip_whitespace=True,
        min_length=1,
        max_length=MAX_EXTRACTION_IDENTIFIER_CHARS,
    ),
]
ExtractionContentText = Annotated[
    str,
    StringConstraints(
        strip_whitespace=True,
        min_length=1,
        max_length=MAX_EXTRACTION_TEXT_CHARS,
    ),
]
ExtractionEvidenceText = Annotated[
    str,
    StringConstraints(
        strip_whitespace=True,
        min_length=1,
        max_length=MAX_EXTRACTION_EVIDENCE_TEXT_CHARS,
    ),
]
ExtractionCategory = Annotated[
    str,
    StringConstraints(
        strip_whitespace=True,
        min_length=1,
        max_length=MAX_EXTRACTION_CATEGORY_CHARS,
    ),
]
ExtractionWarning = Annotated[
    str,
    StringConstraints(
        strip_whitespace=True,
        min_length=1,
        max_length=MAX_EXTRACTION_WARNING_CHARS,
    ),
]


class _StrictModel(BaseModel):
    model_config = ConfigDict(extra="forbid")


class ExtractionTextSnapshot(_StrictModel):
    text: ExtractionContentText
    confidence: Confidence = 1.0
    evidence_ids: list[ExtractionIdentifier] = Field(
        default_factory=list,
        max_length=MAX_EXTRACTION_EVIDENCE_REFERENCES,
    )
    evidence_texts: list[ExtractionEvidenceText] = Field(
        default_factory=list,
        max_length=MAX_EXTRACTION_EVIDENCE_REFERENCES,
    )


class ExtractionSkillSnapshot(_StrictModel):
    skill_id: ExtractionIdentifier
    name: Annotated[
        str,
        StringConstraints(
            strip_whitespace=True,
            min_length=1,
            max_length=MAX_EXTRACTION_SKILL_NAME_CHARS,
        ),
    ]
    required: bool = True
    weight: Confidence = 1.0
    confidence: Confidence = 1.0
    evidence_ids: list[ExtractionIdentifier] = Field(
        default_factory=list,
        max_length=MAX_EXTRACTION_EVIDENCE_REFERENCES,
    )
    evidence_texts: list[ExtractionEvidenceText] = Field(
        default_factory=list,
        max_length=MAX_EXTRACTION_EVIDENCE_REFERENCES,
    )
    ecosystem_evidence_ids: list[ExtractionIdentifier] = Field(
        default_factory=list,
        max_length=MAX_EXTRACTION_EVIDENCE_REFERENCES,
    )
    ecosystem_skill_candidate_ids: list[ExtractionIdentifier] = Field(
        default_factory=list,
        max_length=4,
    )
    category: ExtractionCategory | None = None

    @model_validator(mode="before")
    @classmethod
    def _accept_legacy_requirement_type(cls, value: Any) -> Any:
        if not isinstance(value, Mapping):
            return value
        result = dict(value)
        if "required" not in result and "requirement_type" in result:
            result["required"] = result.pop("requirement_type") == "required"
        return result

    @model_validator(mode="after")
    def _validate_unique_evidence_ids(self) -> ExtractionSkillSnapshot:
        if len(self.evidence_ids) != len(set(self.evidence_ids)):
            raise ValueError("技能 evidence_ids 不能包含重复值")
        if len(self.ecosystem_evidence_ids) != len(set(self.ecosystem_evidence_ids)):
            raise ValueError("技能 ecosystem_evidence_ids 不能包含重复值")
        if len(self.ecosystem_skill_candidate_ids) != len(
            set(self.ecosystem_skill_candidate_ids)
        ):
            raise ValueError("技能 ecosystem_skill_candidate_ids 不能包含重复值")
        return self


class ExtractionPayload(_StrictModel):
    """Complete extraction-owned snapshot for one Job."""

    title: Annotated[
        str,
        StringConstraints(
            strip_whitespace=True,
            min_length=1,
            max_length=MAX_EXTRACTION_TITLE_CHARS,
        ),
    ]
    field: Annotated[
        str,
        StringConstraints(pattern=r"^[a-z][a-z0-9_]*$", max_length=64),
    ]
    level: JobLevel
    definition: ExtractionTextSnapshot
    responsibilities: list[ExtractionTextSnapshot] = Field(
        default_factory=list,
        max_length=MAX_EXTRACTION_RESPONSIBILITIES,
    )
    application_scenarios: list[ExtractionTextSnapshot] = Field(
        default_factory=list,
        max_length=MAX_EXTRACTION_SCENARIOS,
    )
    skills: list[ExtractionSkillSnapshot] = Field(
        default_factory=list,
        max_length=MAX_EXTRACTION_SKILLS,
    )
    overall_confidence: Confidence = 1.0
    warnings: list[ExtractionWarning] = Field(
        default_factory=list,
        max_length=MAX_EXTRACTION_WARNINGS,
    )


def payload_from_job_extraction(
    result: Any,
    *,
    skill_id_by_normalized_name: Mapping[str, str] | None = None,
    evidence_id_by_segment: Mapping[str, str] | None = None,
) -> dict[str, Any]:
    """Convert the model output into the revision-owned public snapshot."""

    skill_id_by_normalized_name = skill_id_by_normalized_name or {}
    evidence_id_by_segment = evidence_id_by_segment or {}

    def evidence_ids(segment_ids: list[str]) -> list[str]:
        return sorted(
            {
                evidence_id_by_segment[segment_id]
                for segment_id in segment_ids
                if segment_id in evidence_id_by_segment
            }
        )

    def text_snapshot(item: Any) -> dict[str, Any]:
        return {
            "text": item.text,
            "confidence": item.confidence,
            "evidence_ids": evidence_ids(item.evidence_segment_ids),
        }

    skills: list[dict[str, Any]] = []
    for skill in result.skills:
        normalized_name = _normalize_text(skill.name).casefold()
        skills.append(
            {
                "skill_id": skill_id_by_normalized_name.get(
                    normalized_name,
                    f"skill_{sha256(normalized_name.encode('utf-8')).hexdigest()[:32]}",
                ),
                "name": skill.name,
                "required": str(skill.requirement_type) == "required",
                "weight": skill.weight,
                "confidence": skill.confidence,
                "evidence_ids": evidence_ids(skill.evidence_segment_ids),
                "category": str(skill.category),
            }
        )

    return {
        "title": result.normalized_title,
        "field": result.field,
        "level": result.level,
        "definition": text_snapshot(result.definition),
        "responsibilities": [text_snapshot(item) for item in result.responsibilities],
        "application_scenarios": [
            text_snapshot(item) for item in result.application_scenarios
        ],
        "skills": skills,
        "overall_confidence": result.overall_confidence,
        "warnings": list(result.warnings),
    }


def upgrade_payload(payload: Mapping[str, Any], schema_version: str) -> dict[str, Any]:
    """Upgrade known historical snapshot shapes without mutating history."""

    if schema_version == CURRENT_EXTRACTION_SCHEMA_VERSION:
        return normalize_payload(payload)

    result = dict(payload)
    if "title" not in result and "normalized_title" in result:
        result["title"] = result.pop("normalized_title")
    level = result.get("level")
    if isinstance(level, Mapping):
        level = level.get("code") or level.get("label")
        result["level"] = _level_code(level)
    result["definition"] = _upgrade_text_item(result.get("definition"))
    result["responsibilities"] = _upgrade_text_list(result.get("responsibilities", []))
    result["application_scenarios"] = _upgrade_text_list(
        result.get("application_scenarios", [])
    )
    return normalize_payload(result)


def normalize_payload(payload: Mapping[str, Any]) -> dict[str, Any]:
    """Return the deterministic canonical representation used for hashing."""

    parsed = ExtractionPayload.model_validate(payload)
    data = parsed.model_dump(mode="json", exclude_none=True)
    data["title"] = _normalize_text(str(data["title"]))
    data["field"] = _normalize_text(str(data["field"]))
    data["definition"]["text"] = _normalize_text(data["definition"]["text"])
    data["definition"]["evidence_ids"] = sorted(
        set(data["definition"].get("evidence_ids", []))
    )
    data["definition"]["evidence_texts"] = sorted(
        {_normalize_text(text) for text in data["definition"].get("evidence_texts", [])}
    )

    for key in ("responsibilities", "application_scenarios"):
        for item in data[key]:
            item["text"] = _normalize_text(item["text"])
            item["evidence_ids"] = sorted(set(item.get("evidence_ids", [])))
            item["evidence_texts"] = sorted(
                {_normalize_text(text) for text in item.get("evidence_texts", [])}
            )

    normalized_skills: list[dict[str, Any]] = []
    for skill in data["skills"]:
        skill["name"] = _normalize_text(skill["name"])
        skill["evidence_ids"] = sorted(set(skill["evidence_ids"]))
        skill["ecosystem_evidence_ids"] = sorted(
            set(skill.get("ecosystem_evidence_ids", []))
        )
        skill["ecosystem_skill_candidate_ids"] = sorted(
            set(skill.get("ecosystem_skill_candidate_ids", []))
        )
        skill["evidence_texts"] = sorted(
            {_normalize_text(text) for text in skill.get("evidence_texts", [])}
        )
        if not skill["ecosystem_evidence_ids"]:
            skill.pop("ecosystem_evidence_ids")
        if not skill["ecosystem_skill_candidate_ids"]:
            skill.pop("ecosystem_skill_candidate_ids")
        normalized_skills.append(skill)

    # A model or a human client can repeat the same skill by ID or by
    # normalized name.  Merge those entries before hashing so the complete
    # payload, relational projection, and diff all use one deterministic
    # identity.  Conflicting scalar values resolve conservatively: required,
    # maximum weight/confidence, unioned evidence, and the lexical name/category.
    deduplicated_skills: list[dict[str, Any]] = []
    for skill in normalized_skills:
        match = next(
            (
                existing
                for existing in deduplicated_skills
                if existing["skill_id"] == skill["skill_id"]
                or existing["name"].casefold() == skill["name"].casefold()
            ),
            None,
        )
        if match is None:
            deduplicated_skills.append(skill)
            continue
        match["skill_id"] = min(match["skill_id"], skill["skill_id"])
        match["name"] = min(
            (match["name"], skill["name"]),
            key=lambda value: value.casefold(),
        )
        match["required"] = match["required"] or skill["required"]
        match["weight"] = max(match["weight"], skill["weight"])
        match["confidence"] = max(match["confidence"], skill["confidence"])
        match["evidence_ids"] = sorted(
            set(match["evidence_ids"]) | set(skill["evidence_ids"])
        )
        ecosystem_evidence_ids = sorted(
            set(match.get("ecosystem_evidence_ids", []))
            | set(skill.get("ecosystem_evidence_ids", []))
        )
        if ecosystem_evidence_ids:
            match["ecosystem_evidence_ids"] = ecosystem_evidence_ids
        ecosystem_candidate_ids = sorted(
            set(match.get("ecosystem_skill_candidate_ids", []))
            | set(skill.get("ecosystem_skill_candidate_ids", []))
        )
        if ecosystem_candidate_ids:
            match["ecosystem_skill_candidate_ids"] = ecosystem_candidate_ids
        match["evidence_texts"] = sorted(
            set(match.get("evidence_texts", [])) | set(skill.get("evidence_texts", []))
        )
        categories = [
            category
            for category in (match.get("category"), skill.get("category"))
            if category is not None
        ]
        if categories:
            match["category"] = min(categories, key=lambda value: value.casefold())

    data["skills"] = sorted(
        deduplicated_skills,
        key=lambda item: (item["skill_id"], item["name"].casefold()),
    )
    data["warnings"] = sorted(set(data.get("warnings", [])))
    return data


def payload_digest(payload: Mapping[str, Any]) -> str:
    canonical = json.dumps(
        normalize_payload(payload),
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
    ).encode("utf-8")
    return sha256(canonical).hexdigest()


def build_diff(
    before: Mapping[str, Any] | None,
    after: Mapping[str, Any],
) -> dict[str, Any]:
    """Build a deterministic scalar and skill-aware diff."""

    normalized_after = normalize_payload(after)
    if before is None:
        return {
            "version": DIFF_VERSION,
            "changes": [],
            "skills": {
                "added": normalized_after["skills"],
                "removed": [],
                "updated": [],
            },
        }

    normalized_before = normalize_payload(before)
    changes: list[dict[str, Any]] = []
    for key in sorted(set(normalized_before) | set(normalized_after)):
        if key == "skills":
            continue
        _append_value_diff(
            changes,
            f"/{key}",
            normalized_before.get(key),
            normalized_after.get(key),
        )

    before_skills = {item["skill_id"]: item for item in normalized_before["skills"]}
    after_skills = {item["skill_id"]: item for item in normalized_after["skills"]}
    added = [
        after_skills[key] for key in sorted(set(after_skills) - set(before_skills))
    ]
    removed = [
        before_skills[key] for key in sorted(set(before_skills) - set(after_skills))
    ]
    updated: list[dict[str, Any]] = []
    for skill_id in sorted(set(before_skills) & set(after_skills)):
        skill_changes: list[dict[str, Any]] = []
        before_skill = before_skills[skill_id]
        after_skill = after_skills[skill_id]
        for key in sorted(set(before_skill) | set(after_skill)):
            if key == "skill_id":
                continue
            _append_value_diff(
                skill_changes,
                f"/{key}",
                before_skill.get(key),
                after_skill.get(key),
            )
        if skill_changes:
            updated.append({"skill_id": skill_id, "changes": skill_changes})

    changes.sort(key=lambda item: (item["path"], item["operation"]))
    return {
        "version": DIFF_VERSION,
        "changes": changes,
        "skills": {"added": added, "removed": removed, "updated": updated},
    }


def diff_summary(diff: Mapping[str, Any]) -> str:
    parts: list[str] = []
    labels = {
        "/title": "岗位名称",
        "/field": "岗位领域",
        "/level": "岗位等级",
        "/definition": "岗位定义",
        "/responsibilities": "岗位职责",
        "/application_scenarios": "应用场景",
        "/overall_confidence": "总体置信度",
        "/warnings": "警告",
    }
    for change in diff.get("changes", []):
        path = str(change["path"])
        label = labels.get(path, path)
        operation = change["operation"]
        before = change.get("before")
        after = change.get("after")
        evidence_count = _evidence_only_change_count(before, after)
        if evidence_count is not None:
            if path == "/definition":
                parts.append("更新岗位定义的证据")
            elif path == "/responsibilities":
                parts.append(f"更新 {evidence_count} 项岗位职责的证据")
            elif path == "/application_scenarios":
                parts.append(f"更新 {evidence_count} 项应用场景的证据")
            else:
                parts.append(f"更新{label}的证据")
            continue

        structured_summary = _structured_change_summary(
            path=path,
            label=label,
            operation=operation,
            before=before,
            after=after,
        )
        if structured_summary is not None:
            parts.append(structured_summary)
            continue

        before_label = _summary_value(before, path=path)
        after_label = _summary_value(after, path=path)
        if operation == "add":
            parts.append(f"新增{label}{after_label}")
        elif operation == "remove":
            parts.append(f"移除{label}{before_label}")
        else:
            parts.append(f"{label}由{before_label}修改为{after_label}")

    skills = diff.get("skills", {})
    added = list(skills.get("added", []))
    removed = list(skills.get("removed", []))
    updated = list(skills.get("updated", []))
    if added:
        names = "、".join(str(item["name"]) for item in added[:5])
        suffix = "等" if len(added) > 5 else ""
        parts.append(f"新增技能 {names}{suffix}")
    if removed:
        names = "、".join(str(item["name"]) for item in removed[:5])
        suffix = "等" if len(removed) > 5 else ""
        parts.append(f"移除技能 {names}{suffix}")
    if updated:
        evidence_only = [
            item
            for item in updated
            if item.get("changes")
            and all(
                change.get("path") in {"/evidence_ids", "/evidence_texts"}
                for change in item["changes"]
            )
        ]
        attribute_or_mixed = len(updated) - len(evidence_only)
        if evidence_only:
            parts.append(f"更新 {len(evidence_only)} 项技能的证据")
        if attribute_or_mixed:
            parts.append(f"更新 {attribute_or_mixed} 项技能的属性或证据")

    return "；".join(parts) + "。" if parts else "无实际变化。"


def _evidence_only_change_count(before: Any, after: Any) -> int | None:
    if before == after or _without_evidence_texts(before) != _without_evidence_texts(
        after
    ):
        return None
    if isinstance(before, list) and isinstance(after, list):
        changed = sum(
            1
            for before_item, after_item in zip(before, after, strict=True)
            if before_item != after_item
        )
        return changed or None
    return 1


def _without_evidence_texts(value: Any) -> Any:
    if isinstance(value, Mapping):
        return {
            key: _without_evidence_texts(item)
            for key, item in value.items()
            if key != "evidence_texts"
        }
    if isinstance(value, list):
        return [_without_evidence_texts(item) for item in value]
    return value


def _structured_change_summary(
    *,
    path: str,
    label: str,
    operation: Any,
    before: Any,
    after: Any,
) -> str | None:
    if not isinstance(before, (Mapping, list)) and not isinstance(
        after, (Mapping, list)
    ):
        return None
    verb = "新增" if operation == "add" else "移除" if operation == "remove" else "更新"
    value = after if operation != "remove" else before
    if path in {
        "/responsibilities",
        "/application_scenarios",
        "/warnings",
    } and isinstance(value, list):
        return f"{verb}{label}（{len(value)} 项）"
    return f"{verb}{label}"


def _summary_value(value: Any, *, path: str) -> str:
    if path == "/overall_confidence" and isinstance(value, (int, float)):
        return f"{round(float(value) * 100)}%"
    if value is None:
        return "“空”"
    if isinstance(value, bool):
        return "“是”" if value else "“否”"
    if isinstance(value, (int, float)):
        return str(value)
    text = " ".join(str(value).split())
    if len(text) > 48:
        text = f"{text[:47]}…"
    return f"“{text}”"


def _append_value_diff(
    changes: list[dict[str, Any]],
    path: str,
    before: Any,
    after: Any,
) -> None:
    if before == after:
        return
    if before is None:
        changes.append({"path": path, "operation": "add", "after": after})
    elif after is None:
        changes.append({"path": path, "operation": "remove", "before": before})
    else:
        changes.append(
            {
                "path": path,
                "operation": "replace",
                "before": before,
                "after": after,
            }
        )


def _normalize_text(value: str) -> str:
    return " ".join(unicodedata.normalize("NFKC", value).strip().split())


def _level_code(value: Any) -> str:
    labels = {
        "实习": JobLevel.INTERN.value,
        "初级": JobLevel.JUNIOR.value,
        "中级": JobLevel.INTERMEDIATE.value,
        "高级": JobLevel.SENIOR.value,
        "专家": JobLevel.EXPERT.value,
    }
    return labels.get(str(value), str(value))


def _upgrade_text_list(value: Any) -> list[Any]:
    if not isinstance(value, list):
        return []
    return [item if isinstance(item, Mapping) else {"text": item} for item in value]


def _upgrade_text_item(value: Any) -> dict[str, Any]:
    if isinstance(value, Mapping):
        return dict(value)
    return {"text": value}


__all__ = [
    "CURRENT_EXTRACTION_SCHEMA_VERSION",
    "DIFF_VERSION",
    "ExtractionPayload",
    "ExtractionSkillSnapshot",
    "ExtractionTextSnapshot",
    "NORMALIZER_VERSION",
    "build_diff",
    "diff_summary",
    "normalize_payload",
    "payload_digest",
    "payload_from_job_extraction",
    "upgrade_payload",
]
