from __future__ import annotations

from collections.abc import Sequence
from collections import defaultdict
from dataclasses import dataclass
from datetime import UTC, datetime
from hashlib import sha256
import json
from typing import Any, cast

from artifex.evaluation.dataset_models import (
    DatasetRecord,
    DatasetReviewStatus,
    DatasetType,
    ReviewSubmission,
)
from artifex.extraction import JobExtractionResult

from .config import EVIDENCE_LABELS, REVIEW_STATUSES
from .diff import build_review_diff


class AnnotationConversionError(ValueError):
    """Raised when a Label Studio annotation cannot become production output."""


@dataclass(frozen=True, slots=True)
class LabelStudioTaskFailure:
    record: DatasetRecord
    error_type: str
    error_message: str


@dataclass(frozen=True, slots=True)
class LabelStudioTaskPreparation:
    records: tuple[DatasetRecord, ...]
    tasks: tuple[dict[str, Any], ...]
    failures: tuple[LabelStudioTaskFailure, ...]


def prepare_label_studio_tasks(
    records: Sequence[DatasetRecord],
) -> LabelStudioTaskPreparation:
    """Convert every usable record and route invalid inputs without aborting a batch."""
    exportable_records: list[DatasetRecord] = []
    tasks: list[dict[str, Any]] = []
    failures: list[LabelStudioTaskFailure] = []
    for record in records:
        try:
            task = record_to_label_studio_task(record)
        except ValueError as error:
            failures.append(
                LabelStudioTaskFailure(
                    record=record,
                    error_type=type(error).__name__,
                    error_message=str(error),
                )
            )
            continue
        exportable_records.append(record)
        tasks.append(task)
    return LabelStudioTaskPreparation(
        records=tuple(exportable_records),
        tasks=tuple(tasks),
        failures=tuple(failures),
    )


def record_to_label_studio_task(record: DatasetRecord) -> dict[str, Any]:
    if record.annotation is None:
        raise ValueError(f"记录没有可导入的 Prediction: {record.record_id}")
    result = JobExtractionResult.model_validate(record.annotation)
    annotation_text, spans = _annotation_document(record.cleaning_result)
    prediction_result = _prediction_results(result, spans)
    prediction = {
        "model_version": (
            f"{record.model_name or 'unknown'}:"
            f"{record.prompt_version or 'unknown'}:"
            f"{record.schema_version or 'unknown'}"
        ),
        "score": record.quality.score,
        "result": prediction_result,
    }
    prediction_fingerprint = sha256(
        json.dumps(prediction, sort_keys=True, separators=(",", ":")).encode()
    ).hexdigest()
    hard_case_reasons = [reason.value for reason in record.hard_case_reasons]
    hard_case_level = (
        record.hard_case_level.value
        if record.hard_case_level is not None
        else None
    )
    recommended_action = (
        record.recommended_action.value
        if record.recommended_action is not None
        else None
    )
    task_fingerprint = sha256(
        json.dumps(
            {
                "prediction_fingerprint": prediction_fingerprint,
                "dataset_candidate_type": _candidate_type(record.dataset_type),
                "assigned_reviewer": record.assigned_reviewer,
                "secondary_reviewer": record.secondary_reviewer,
                "review_batch": record.review_batch,
                "hard_case_reasons": hard_case_reasons,
                "hard_case_level": hard_case_level,
                "recommended_action": recommended_action,
            },
            sort_keys=True,
            separators=(",", ":"),
        ).encode()
    ).hexdigest()
    data = {
        "record_id": record.record_id,
        "dataset_candidate_type": _candidate_type(record.dataset_type),
        "assigned_reviewer": record.assigned_reviewer,
        "secondary_reviewer": record.secondary_reviewer,
        "review_batch": record.review_batch,
        "annotation_text": annotation_text,
        "prediction_summary": _prediction_summary(result),
        "task_summary": _task_summary(record),
        "hard_case_reasons": hard_case_reasons,
        "hard_case_level": hard_case_level,
        "recommended_action": recommended_action,
        "hard_case_summary": _hard_case_summary(record),
        "prediction_fingerprint": prediction_fingerprint,
        "task_fingerprint": task_fingerprint,
    }
    return {"data": data, "predictions": [prediction]}


def annotation_to_review(
    task: dict[str, Any],
    annotation: dict[str, Any],
    *,
    source_record: DatasetRecord,
) -> tuple[ReviewSubmission, dict[str, Any]]:
    data = task.get("data")
    if not isinstance(data, dict):
        raise AnnotationConversionError("Label Studio Task 缺少 data")
    record_id = _required_text(data, "record_id")
    if source_record.record_id != record_id:
        raise AnnotationConversionError("Task 与原始 DatasetRecord 的 record_id 不一致")
    raw_job_id = source_record.raw_job_id
    if source_record.annotation is None:
        raise AnnotationConversionError("原始 DatasetRecord 缺少 Prediction")
    parsed = JobExtractionResult.model_validate(source_record.annotation).model_dump(
        mode="json"
    )
    results = annotation.get("result")
    if not isinstance(results, list):
        raise AnnotationConversionError("Annotation.result 必须是数组")

    status_value = _single_choice(results, "review_status", required=True)
    if status_value not in REVIEW_STATUSES:
        raise AnnotationConversionError(f"未知审核状态: {status_value}")
    status = DatasetReviewStatus(status_value)
    reviewed = json.loads(json.dumps(parsed))

    if status == DatasetReviewStatus.MODIFIED:
        annotation_text = _required_text(data, "annotation_text")
        rendered, spans = _annotation_document(source_record.cleaning_result)
        if rendered != annotation_text:
            raise AnnotationConversionError(
                "Task annotation_text 与原始清洗结果不一致"
            )
        reviewed = _apply_modified_results(reviewed, results, annotation_text, spans)
    elif status == DatasetReviewStatus.REJECTED:
        reviewed = None
    elif status == DatasetReviewStatus.UNCERTAIN:
        reviewed = None

    reviewer = _annotation_reviewer(annotation)
    reviewed_at = _annotation_datetime(annotation)
    notes = _first_text(results, "review_notes")
    issues = _choices(results, "issue_types")
    diff = build_review_diff(parsed, reviewed)
    diff.update(
        {
            "record_id": record_id,
            "raw_job_id": raw_job_id,
            "review_status": status.value,
            "reviewer": reviewer,
            "reviewed_at": reviewed_at.isoformat() if reviewed_at else None,
            "annotation_id": str(annotation.get("id", "")) or None,
            "issue_types": issues,
        }
    )
    submission = ReviewSubmission(
        record_id=record_id,
        review_status=status,
        reviewer=reviewer,
        reviewed_at=reviewed_at,
        review_notes=notes,
        reviewed_annotation=reviewed,
    )
    return submission, diff


def _annotation_document(
    cleaning_result: dict[str, Any],
) -> tuple[str, dict[str, tuple[int, int, str]]]:
    segments = cleaning_result.get("segments")
    if not isinstance(segments, list) or not segments:
        raise ValueError("cleaning_result.segments 缺失")
    parts: list[str] = []
    spans: dict[str, tuple[int, int, str]] = {}
    cursor = 0
    for item in segments:
        if not isinstance(item, dict):
            raise ValueError("cleaning_result.segments 包含非对象")
        segment_id = _required_text(item, "segment_id")
        text = _required_text(item, "text")
        if parts:
            cursor += 1
        start = cursor
        end = start + len(text)
        parts.append(text)
        spans[segment_id] = (start, end, text)
        cursor = end
    return "\n".join(parts), spans


def _prediction_results(
    result: JobExtractionResult,
    spans: dict[str, tuple[int, int, str]],
) -> list[dict[str, Any]]:
    values: list[dict[str, Any]] = [
        _textarea("normalized_title", [result.normalized_title]),
        _number("normalized_title_confidence", result.normalized_title_confidence),
        _choice("field", [result.field]),
        _number("field_confidence", result.field_confidence),
        _choice("level", [result.level.value]),
        _number("level_confidence", result.level_confidence),
        _number("overall_confidence", result.overall_confidence),
    ]
    values.extend(
        _evidence_results(
            "NORMALIZED_TITLE",
            result.normalized_title_evidence_segment_ids,
            spans,
            item={"confidence": result.normalized_title_confidence},
        )
    )
    values.extend(
        _evidence_results(
            "FIELD",
            result.field_evidence_segment_ids,
            spans,
            item={"confidence": result.field_confidence},
        )
    )
    values.extend(
        _evidence_results(
            "LEVEL",
            result.level_evidence_segment_ids,
            spans,
            item={"confidence": result.level_confidence},
        )
    )
    values.extend(
        _evidence_results(
            "DEFINITION",
            result.definition.evidence_segment_ids,
            spans,
            item=result.definition.model_dump(mode="json"),
        )
    )
    for responsibility in result.responsibilities:
        values.extend(
            _evidence_results(
                "RESPONSIBILITY",
                responsibility.evidence_segment_ids,
                spans,
                item=responsibility.model_dump(mode="json"),
            )
        )
    for skill in result.skills:
        label = (
            "SKILL_REQUIRED"
            if skill.requirement_type.value == "required"
            else "SKILL_PREFERRED"
        )
        values.extend(
            _evidence_results(
                label,
                skill.evidence_segment_ids,
                spans,
                item=skill.model_dump(mode="json"),
            )
        )
    for scenario in result.application_scenarios:
        values.extend(
            _evidence_results(
                "APPLICATION_SCENARIO",
                scenario.evidence_segment_ids,
                spans,
                item=scenario.model_dump(mode="json"),
            )
        )
    return values


def _evidence_results(
    label: str,
    segment_ids: list[str],
    spans: dict[str, tuple[int, int, str]],
    *,
    item: dict[str, Any],
) -> list[dict[str, Any]]:
    values: list[dict[str, Any]] = []
    item_key = sha256(
        json.dumps(item, sort_keys=True, separators=(",", ":")).encode()
    ).hexdigest()[:12]
    for index, segment_id in enumerate(segment_ids):
        if segment_id not in spans:
            raise ValueError(f"Evidence 找不到: {segment_id}")
        start, end, text = spans[segment_id]
        region_id = f"r_{item_key}_{index}"
        values.append(
            {
                "id": region_id,
                "from_name": "evidence",
                "to_name": "jd_text",
                "type": "labels",
                "value": {
                    "start": start,
                    "end": end,
                    "text": text,
                    "labels": [label],
                },
                "meta": {
                    "segment_id": segment_id,
                    "group_key": item_key,
                    "item": item,
                },
            }
        )
        confidence = item.get("confidence")
        if confidence is not None:
            values.append(
                _region_textarea(region_id, "item_confidence", str(confidence))
            )
        if label.startswith("SKILL_"):
            values.extend(
                [
                    _region_textarea(region_id, "skill_name", str(item["name"])),
                    _region_choice(
                        region_id, "skill_category", [str(item["category"])]
                    ),
                    _region_textarea(region_id, "skill_weight", str(item["weight"])),
                ]
            )
    return values


def _apply_modified_results(
    base: dict[str, Any],
    results: list[object],
    annotation_text: str,
    spans: dict[str, tuple[int, int, str]],
) -> dict[str, Any]:
    value = cast(dict[str, Any], json.loads(json.dumps(base)))
    scalar_text = _first_text(results, "normalized_title")
    if scalar_text is not None:
        value["normalized_title"] = scalar_text
    for name in ("field", "level"):
        choice = _single_choice(results, name)
        if choice is not None:
            value[name] = choice
    for name in (
        "normalized_title_confidence",
        "field_confidence",
        "level_confidence",
        "overall_confidence",
    ):
        number = _number_value(results, name)
        if number is not None:
            value[name] = number

    regions = _review_regions(results, annotation_text, spans)
    by_label: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for region in regions:
        by_label[region["label"]].append(region)
    for label in ("NORMALIZED_TITLE", "FIELD", "LEVEL"):
        field = EVIDENCE_LABELS[label]
        value[field] = _unique(
            region["segment_id"] for region in by_label.get(label, [])
        )

    value["definition"] = _supported_single(
        by_label.get("DEFINITION", []),
        results,
        fallback=value.get("definition"),
    )
    value["responsibilities"] = _supported_many(
        by_label.get("RESPONSIBILITY", []), results
    )
    value["application_scenarios"] = _supported_many(
        by_label.get("APPLICATION_SCENARIO", []), results
    )
    value["skills"] = _skills(
        by_label.get("SKILL_REQUIRED", []) + by_label.get("SKILL_PREFERRED", []),
        results,
    )
    return value


def _review_regions(
    results: list[object],
    annotation_text: str,
    spans: dict[str, tuple[int, int, str]],
) -> list[dict[str, Any]]:
    regions: list[dict[str, Any]] = []
    by_span = {
        (start, end, text): segment_id
        for segment_id, (start, end, text) in spans.items()
    }
    for item in results:
        if not isinstance(item, dict) or item.get("from_name") != "evidence":
            continue
        value = item.get("value")
        if not isinstance(value, dict):
            raise AnnotationConversionError("Evidence result.value 无效")
        start, end, text = value.get("start"), value.get("end"), value.get("text")
        labels = value.get("labels")
        if (
            not isinstance(start, int)
            or not isinstance(end, int)
            or not isinstance(text, str)
        ):
            raise AnnotationConversionError("Evidence Span 缺少 start/end/text")
        if start < 0 or end > len(annotation_text) or start >= end:
            raise AnnotationConversionError("Evidence Span 越界")
        if annotation_text[start:end] != text:
            raise AnnotationConversionError("Evidence Span text 与任务文本不一致")
        segment_id = by_span.get((start, end, text))
        if segment_id is None:
            raise AnnotationConversionError(
                "Evidence 必须选择完整清洗片段，不能伪造 segment_id"
            )
        if not isinstance(labels, list) or not labels:
            raise AnnotationConversionError("Evidence Span 缺少 label")
        for label in labels:
            if label not in EVIDENCE_LABELS:
                raise AnnotationConversionError(f"未知 Evidence label: {label}")
            regions.append(
                {
                    "id": str(item.get("id", "")),
                    "label": label,
                    "segment_id": segment_id,
                    "text": text,
                    "item": (
                        item.get("meta", {}).get("item")
                        if isinstance(item.get("meta"), dict)
                        else None
                    ),
                    "group_key": (
                        item.get("meta", {}).get("group_key")
                        if isinstance(item.get("meta"), dict)
                        else None
                    ),
                }
            )
    return regions


def _supported_single(
    regions: list[dict[str, Any]],
    results: list[object],
    *,
    fallback: object,
) -> dict[str, Any]:
    if not regions:
        return {} if not isinstance(fallback, dict) else fallback
    confidence = _region_float(results, regions[0]["id"], "item_confidence")
    return {
        "text": " ".join(region["text"] for region in regions),
        "confidence": confidence,
        "evidence_segment_ids": _unique(region["segment_id"] for region in regions),
    }


def _supported_many(
    regions: list[dict[str, Any]],
    results: list[object],
) -> list[dict[str, Any]]:
    values: list[dict[str, Any]] = []
    for group in _group_regions(regions):
        item = group[0].get("item")
        text = (
            item.get("text")
            if isinstance(item, dict) and isinstance(item.get("text"), str)
            else " ".join(region["text"] for region in group)
        )
        values.append(
            {
                "text": text,
                "confidence": _region_float(results, group[0]["id"], "item_confidence"),
                "evidence_segment_ids": _unique(
                    region["segment_id"] for region in group
                ),
            }
        )
    return values


def _skills(
    regions: list[dict[str, Any]],
    results: list[object],
) -> list[dict[str, Any]]:
    values: list[dict[str, Any]] = []
    for group in _group_regions(regions):
        region = group[0]
        region_id = region["id"]
        requirement = _region_single_choice(results, region_id, "skill_requirement")
        expected = "required" if region["label"] == "SKILL_REQUIRED" else "preferred"
        if requirement is None:
            requirement = expected
        if requirement != expected:
            raise AnnotationConversionError("技能 Span 标签与 requirement_type 冲突")
        name = _region_first_text(results, region_id, "skill_name")
        category = _region_single_choice(results, region_id, "skill_category")
        if not name or not category:
            raise AnnotationConversionError("技能必须填写名称和类别")
        values.append(
            {
                "name": name,
                "category": category,
                "requirement_type": requirement,
                "weight": _region_float(results, region_id, "skill_weight"),
                "confidence": _region_float(results, region_id, "item_confidence"),
                "evidence_segment_ids": _unique(item["segment_id"] for item in group),
            }
        )
    return values


def _group_regions(
    regions: list[dict[str, Any]],
) -> list[list[dict[str, Any]]]:
    groups: dict[str, list[dict[str, Any]]] = {}
    for region in regions:
        group_key = region.get("group_key")
        if isinstance(group_key, str) and group_key:
            groups.setdefault(f"group:{group_key}", []).append(region)
            continue
        item = region.get("item")
        if isinstance(item, dict):
            key = (
                "item:"
                + sha256(
                    json.dumps(item, sort_keys=True, separators=(",", ":")).encode()
                ).hexdigest()
            )
        else:
            key = f"region:{region['id']}"
        groups.setdefault(key, []).append(region)
    return list(groups.values())


def _textarea(name: str, texts: list[str]) -> dict[str, Any]:
    return {
        "from_name": name,
        "to_name": "jd_text",
        "type": "textarea",
        "value": {"text": texts},
    }


def _number(name: str, value: float) -> dict[str, Any]:
    return {
        "from_name": name,
        "to_name": "jd_text",
        "type": "number",
        "value": {"number": value},
    }


def _choice(name: str, choices: list[str]) -> dict[str, Any]:
    return {
        "from_name": name,
        "to_name": "jd_text",
        "type": "choices",
        "value": {"choices": choices},
    }


def _region_textarea(region_id: str, name: str, text: str) -> dict[str, Any]:
    value = _textarea(name, [text])
    value["id"] = region_id
    return value


def _region_choice(
    region_id: str,
    name: str,
    choices: list[str],
) -> dict[str, Any]:
    value = _choice(name, choices)
    value["id"] = region_id
    return value


def _first_text(results: Sequence[object], name: str) -> str | None:
    for item in results:
        if isinstance(item, dict) and item.get("from_name") == name:
            value = item.get("value")
            texts = value.get("text") if isinstance(value, dict) else None
            if isinstance(texts, list) and texts and isinstance(texts[0], str):
                return texts[0]
    return None


def _choices(results: Sequence[object], name: str) -> list[str]:
    for item in results:
        if isinstance(item, dict) and item.get("from_name") == name:
            value = item.get("value")
            choices = value.get("choices") if isinstance(value, dict) else None
            if isinstance(choices, list) and all(isinstance(v, str) for v in choices):
                return choices
    return []


def _single_choice(
    results: Sequence[object],
    name: str,
    *,
    required: bool = False,
) -> str | None:
    choices = _choices(results, name)
    if len(choices) > 1:
        raise AnnotationConversionError(f"{name} 必须是单选")
    if not choices:
        if required:
            raise AnnotationConversionError(f"Annotation 缺少 {name}")
        return None
    return choices[0]


def _number_value(results: list[object], name: str) -> float | None:
    for item in results:
        if isinstance(item, dict) and item.get("from_name") == name:
            value = item.get("value")
            number = value.get("number") if isinstance(value, dict) else None
            if isinstance(number, (int, float)):
                return float(number)
            raise AnnotationConversionError(f"{name} 必须是数值")
    return None


def _region_items(
    results: list[object],
    region_id: str,
    name: str,
) -> list[dict[str, Any]]:
    return [
        item
        for item in results
        if isinstance(item, dict)
        and str(item.get("id", "")) == region_id
        and item.get("from_name") == name
    ]


def _region_first_text(
    results: list[object],
    region_id: str,
    name: str,
) -> str | None:
    return _first_text(_region_items(results, region_id, name), name)


def _region_single_choice(
    results: list[object],
    region_id: str,
    name: str,
) -> str | None:
    return _single_choice(_region_items(results, region_id, name), name)


def _region_float(
    results: list[object],
    region_id: str,
    name: str,
) -> float:
    raw = _region_first_text(results, region_id, name)
    if raw is None:
        raise AnnotationConversionError(f"Region {region_id} 缺少 {name}")
    try:
        value = float(raw)
    except ValueError as error:
        raise AnnotationConversionError(f"{name} 不是合法数值") from error
    if value < 0 or value > 1:
        raise AnnotationConversionError(f"{name} 必须在 0 到 1 之间")
    return value


def _required_text(value: dict[str, Any], key: str) -> str:
    item = value.get(key)
    if not isinstance(item, str) or not item:
        raise AnnotationConversionError(f"缺少非空字段 {key}")
    return item


def _unique(values: Any) -> list[str]:
    return list(dict.fromkeys(str(value) for value in values))


def _annotation_reviewer(annotation: dict[str, Any]) -> str | None:
    completed_by = annotation.get("completed_by")
    if isinstance(completed_by, dict):
        for key in ("email", "username", "id"):
            value = completed_by.get(key)
            if value is not None:
                return str(value)
    if completed_by is not None:
        return str(completed_by)
    return None


def _annotation_datetime(annotation: dict[str, Any]) -> datetime | None:
    value = annotation.get("updated_at") or annotation.get("created_at")
    if not isinstance(value, str):
        return None
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError as error:
        raise AnnotationConversionError("Annotation 时间格式无效") from error
    return parsed.astimezone(UTC)


def _prediction_summary(result: JobExtractionResult) -> str:
    responsibilities = "\n".join(
        f"- {item.text}" for item in result.responsibilities
    )
    skills = "\n".join(
        (
            f"- {item.name}（{item.requirement_type.value} / "
            f"{item.category.value}）"
        )
        for item in result.skills
    )
    scenarios = "\n".join(
        f"- {item.text}" for item in result.application_scenarios
    )
    return "\n".join(
        [
            f"岗位名称：{result.normalized_title}",
            f"岗位领域：{result.field}",
            f"岗位等级：{result.level.value}",
            f"整体置信度：{result.overall_confidence:.2f}",
            "",
            f"岗位定义：{result.definition.text}",
            "",
            "岗位职责：",
            responsibilities or "- 无",
            "",
            "技能：",
            skills or "- 无",
            "",
            "应用场景：",
            scenarios or "- 无",
        ]
    )


def _hard_case_summary(record: DatasetRecord) -> str:
    if not record.hard_case_reasons:
        return "非 Hard Case"
    return "\n".join(
        [
            f"级别：{record.hard_case_level or '-'}",
            f"建议动作：{record.recommended_action or '-'}",
            "原因：",
            *[f"- {reason.value}" for reason in record.hard_case_reasons],
        ]
    )


def _task_summary(record: DatasetRecord) -> str:
    parts = [
        f"record_id: {record.record_id}",
        f"raw_job_id: {record.raw_job_id}",
        f"候选集: {record.dataset_type}",
        f"模型: {record.model_name or '-'}",
        f"Prompt: {record.prompt_version or '-'}",
        f"Schema: {record.schema_version or '-'}",
        (
            "Hard Case: "
            + (
                f"{record.hard_case_level or '-'} / "
                f"{record.recommended_action or '-'}"
            )
        ),
        "原因: " + ", ".join(record.hard_case_reasons),
        f"审核人: {record.assigned_reviewer or '-'}",
        f"批次: {record.review_batch or '-'}",
    ]
    return "\n".join(parts)


def _candidate_type(dataset_type: DatasetType) -> str:
    if dataset_type == DatasetType.UNCLASSIFIED:
        return "live_unclassified"
    if dataset_type == DatasetType.SILVER_C:
        return "hard_case"
    allowed = {
        DatasetType.GOLD_CANDIDATE,
        DatasetType.DEV_CANDIDATE,
        DatasetType.TEST_CANDIDATE,
        DatasetType.SILVER_A,
        DatasetType.SILVER_B,
    }
    if dataset_type not in allowed:
        raise ValueError(f"数据集类型不能导入人工候选项目: {dataset_type}")
    return dataset_type.value


__all__ = [
    "AnnotationConversionError",
    "LabelStudioTaskFailure",
    "LabelStudioTaskPreparation",
    "annotation_to_review",
    "prepare_label_studio_tasks",
    "record_to_label_studio_task",
]
