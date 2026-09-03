"""Resume-only v2 deterministic policy.

This module deliberately has no JD imports and is not used by JD extraction.
"""

from __future__ import annotations

from datetime import date
import re
from typing import Any, Iterable, Mapping

RESUME_EXTRACTION_PIPELINE_VERSION = "v2_structured"
_EXCLUDED = {
    "student_activity",
    "education",
    "competition",
    "course",
    "course_project",
    "research",
}
_WORK = {"employment", "internship", "work", "job", "实习", "工作"}
_PROJECT = {
    "project",
    "research",
    "course_project",
    "competition",
    "open_source",
    "operation",
    "科研",
    "项目",
    "竞赛",
}


def _text(item: Mapping[str, Any]) -> str:
    return " ".join(
        str(item.get(k) or "")
        for k in (
            "experience_type",
            "type",
            "section",
            "role",
            "position",
            "title",
            "project_name",
            "name",
            "description",
        )
    )


def classify_experience_block(item: Mapping[str, Any]) -> str:
    value = (
        str(item.get("experience_type") or item.get("type") or "").strip().casefold()
    )
    if value in _WORK:
        return "internship" if value in {"internship", "实习"} else "employment"
    if value in _PROJECT:
        return "course_project" if value in {"course_project"} else "project"
    text = _text(item)
    if any(x in text for x in ("实习", "intern", "任职", "工作经历", "employment")):
        return (
            "internship" if any(x in text for x in ("实习", "intern")) else "employment"
        )
    if any(
        x in text for x in ("科研", "研究", "项目", "project", "竞赛", "比赛", "开源")
    ):
        return "project"
    if any(x in text for x in ("社团", "学生会", "部长", "志愿", "校园")):
        return "student_activity"
    return "other"


def _parse_month(value: object, current: date) -> int | None:
    if not isinstance(value, str) or not value.strip():
        return None
    normalized = value.strip().casefold()
    if normalized in {"present", "current", "now", "至今", "现在"}:
        return current.year * 12 + current.month - 1
    match = re.search(r"(19\d{2}|20\d{2})\s*[-/.年]\s*(1[0-2]|0?[1-9])", normalized)
    if match:
        return int(match.group(1)) * 12 + int(match.group(2)) - 1
    match = re.search(r"(19\d{2}|20\d{2})", normalized)
    return int(match.group(1)) * 12 if match else None


def calculate_eligible_experience_months(
    experiences: Iterable[Mapping[str, Any]],
    *,
    today: date | None = None,
    evidence_segment_ids: set[str] | None = None,
) -> int:
    current = today or date.today()
    intervals = []
    for item in experiences:
        if classify_experience_block(item) not in {"employment", "internship"}:
            continue
        if evidence_segment_ids is not None and not set(
            item.get("evidence_segment_ids") or []
        ).intersection(evidence_segment_ids):
            continue
        start = _parse_month(item.get("start_date") or item.get("start"), current)
        end = _parse_month(item.get("end_date") or item.get("end"), current)
        if start is None:
            continue
        if end is None:
            # 与 v1 口径一致：显式开始日期缺失结束时间视为"至今"，避免在途实习被计为 0 年。
            end = current.year * 12 + current.month - 1
        if end >= start:
            intervals.append((start, end))
    merged = []
    for start, end in sorted(intervals):
        if not merged or start > merged[-1][1] + 1:
            merged.append([start, end])
        else:
            merged[-1][1] = max(merged[-1][1], end)
    return sum(end - start + 1 for start, end in merged)


def select_grounded_evidence(
    entity: Mapping[str, Any],
    *,
    valid_segment_ids: set[str],
    block_segment_ids: set[str],
) -> list[str]:
    explicit = [
        str(x) for x in entity.get("evidence_segment_ids") or [] if isinstance(x, str)
    ]
    return sorted(
        set(x for x in explicit if x in valid_segment_ids and x in block_segment_ids)
    )
