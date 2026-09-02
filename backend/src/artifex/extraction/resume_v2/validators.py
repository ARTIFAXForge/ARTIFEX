"""Resume-only structural validators used before acceptance fusion."""
from __future__ import annotations

from typing import Any, Mapping

from .policy import select_grounded_evidence


def _ids(value: object) -> set[str]:
    return {str(item) for item in value or [] if isinstance(item, str)}


def validate_resume_v2_output(
    output: Mapping[str, Any], *, valid_segment_ids: set[str]
) -> list[str]:
    """Return deterministic, field-level diagnostics without changing Gold."""
    errors: list[str] = []
    for field in ("education", "work_experiences", "project_experiences"):
        if not isinstance(output.get(field), list):
            errors.append(f"{field}:not_array")
    decisions = output.get("skill_decisions")
    if not isinstance(decisions, list):
        errors.append("skill_decisions:not_array")
    for field in ("work_experiences", "project_experiences", "education"):
        for index, item in enumerate(output.get(field) or []):
            if not isinstance(item, Mapping):
                errors.append(f"{field}[{index}]:not_object")
                continue
            evidence = _ids(item.get("evidence_segment_ids"))
            if not evidence:
                errors.append(f"{field}[{index}]:missing_evidence")
            if evidence - valid_segment_ids:
                errors.append(f"{field}[{index}]:invalid_evidence")
    for index, item in enumerate(output.get("skill_decisions") or []):
        if not isinstance(item, Mapping):
            errors.append(f"skill_decisions[{index}]:not_object")
            continue
        evidence = _ids(item.get("evidence_segment_ids"))
        candidate_evidence = _ids(item.get("candidate_evidence_segment_ids"))
        if evidence - valid_segment_ids:
            errors.append(f"skill_decisions[{index}]:invalid_evidence")
        if candidate_evidence and evidence - candidate_evidence:
            errors.append(f"skill_decisions[{index}]:cross_candidate_evidence")
    return errors


def grounded_evidence(
    entity: Mapping[str, Any], *, valid_segment_ids: set[str], block_segment_ids: set[str]
) -> list[str]:
    return select_grounded_evidence(
        entity,
        valid_segment_ids=valid_segment_ids,
        block_segment_ids=block_segment_ids,
    )


__all__ = ["grounded_evidence", "validate_resume_v2_output"]
