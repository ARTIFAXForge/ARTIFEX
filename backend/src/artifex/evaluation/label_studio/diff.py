from __future__ import annotations

from typing import Any


def build_review_diff(
    original: dict[str, Any] | None,
    reviewed: dict[str, Any] | None,
) -> dict[str, Any]:
    before = original or {}
    after = reviewed or {}
    changed_fields = sorted(
        key for key in set(before) | set(after) if before.get(key) != after.get(key)
    )
    before_evidence = _evidence_references(before)
    after_evidence = _evidence_references(after)
    return {
        "changed_fields": changed_fields,
        "added_evidence": sorted(after_evidence - before_evidence),
        "removed_evidence": sorted(before_evidence - after_evidence),
        "modified_values": [
            {
                "field": key,
                "before": before.get(key),
                "after": after.get(key),
            }
            for key in changed_fields
            if key not in {"skills", "responsibilities", "application_scenarios"}
        ],
    }


def _evidence_references(value: dict[str, Any]) -> set[str]:
    references: set[str] = set()

    def add(item: object) -> None:
        if isinstance(item, list):
            references.update(str(part) for part in item)

    for key in (
        "normalized_title_evidence_segment_ids",
        "field_evidence_segment_ids",
        "level_evidence_segment_ids",
    ):
        add(value.get(key))
    definition = value.get("definition")
    if isinstance(definition, dict):
        add(definition.get("evidence_segment_ids"))
    for key in ("responsibilities", "skills", "application_scenarios"):
        items = value.get(key)
        if isinstance(items, list):
            for item in items:
                if isinstance(item, dict):
                    add(item.get("evidence_segment_ids"))
    return references


__all__ = ["build_review_diff"]
