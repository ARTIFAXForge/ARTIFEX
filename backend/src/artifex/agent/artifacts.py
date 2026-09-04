"""Projection of a Run's successful Tool receipts into linkable artifacts.

The Agent event stream deliberately strips entity identifiers from its
``summary`` text (see :mod:`artifex.agent.progress`), so a client watching the
stream cannot tell which Job, Match, or analysis run a Run produced. The
receipts written by approved R2 Tools already hold that answer in a reviewed,
bounded output DTO, so this module reads those receipts instead of adding a
second write path.

Two rules keep this a safe projection rather than a generic output dump:

1. Only ``(tool_name, tool_version)`` pairs listed in :data:`_PROJECTIONS`
   produce an artifact. An unregistered or newly added Tool yields nothing
   until someone reviews its output DTO and adds it here.
2. Only the fields named in that entry are copied, and only when they are
   scalars (or, for :data:`_FLAT_MAPPING_FIELDS`, a flat mapping of numbers).
   Nested objects, lists, and unexpected types are dropped rather than
   forwarded.

R0/R1 Tools execute without an ActionRequest and therefore write no receipt,
so a read-only Run legitimately has no artifacts.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from datetime import datetime
from enum import StrEnum
from typing import Any


class AgentRunArtifactKind(StrEnum):
    """Artifact families the workbench can open a real read endpoint for."""

    GENERATED_ROLE = "generated_role"
    JOB_GRAPH = "job_graph"
    MATCH_REPORT = "match_report"
    JOB_POSTING_IMPORT = "job_posting_import"
    DATA_SOURCE = "data_source"


class AgentRunArtifactRelation(StrEnum):
    """How a produced artifact points at another entity."""

    JOB = "job"
    JOB_VERSION = "job_version"
    RESUME = "resume"


@dataclass(frozen=True, slots=True)
class AgentRunArtifactLink:
    relation: AgentRunArtifactRelation
    target_id: str


@dataclass(frozen=True, slots=True)
class AgentRunArtifact:
    artifact_kind: AgentRunArtifactKind
    artifact_id: str
    invocation_id: str
    action_id: str
    tool_name: str
    tool_version: str
    attributes: dict[str, Any]
    links: tuple[AgentRunArtifactLink, ...]
    produced_at: datetime


@dataclass(frozen=True, slots=True)
class _Projection:
    kind: AgentRunArtifactKind
    identifier_field: str
    attribute_fields: tuple[str, ...]
    link_fields: tuple[tuple[str, AgentRunArtifactRelation], ...] = ()


# Output fields allowed to be a flat mapping of numbers instead of a scalar.
_FLAT_MAPPING_FIELDS = frozenset({"dimension_scores"})
_MAX_MAPPING_ENTRIES = 20
_MAX_STRING_LENGTH = 200

_PROJECTIONS: dict[tuple[str, str], _Projection] = {
    ("emerging_jobs.generate", "1"): _Projection(
        kind=AgentRunArtifactKind.GENERATED_ROLE,
        identifier_field="job_id",
        attribute_fields=(
            "job_number",
            "job_name",
            "field",
            "level",
            "job_version_id",
            "version",
            "skill_count",
            "overall_quality_score",
            "idempotent_replay",
        ),
        link_fields=(
            ("job_id", AgentRunArtifactRelation.JOB),
            ("job_version_id", AgentRunArtifactRelation.JOB_VERSION),
        ),
    ),
    ("graphs.generate_job", "1"): _Projection(
        kind=AgentRunArtifactKind.JOB_GRAPH,
        identifier_field="job_id",
        attribute_fields=("job_version_id", "status"),
        link_fields=(
            ("job_id", AgentRunArtifactRelation.JOB),
            ("job_version_id", AgentRunArtifactRelation.JOB_VERSION),
        ),
    ),
    ("matching.create_match", "1"): _Projection(
        kind=AgentRunArtifactKind.MATCH_REPORT,
        identifier_field="match_id",
        attribute_fields=(
            "algorithm_version",
            "overall_score",
            "match_level",
            "dimension_scores",
            "matched_skill_count",
            "missing_skill_count",
            "advantage_skill_count",
        ),
        link_fields=(
            ("target_job_id", AgentRunArtifactRelation.JOB),
            ("job_version_id", AgentRunArtifactRelation.JOB_VERSION),
            ("resume_id", AgentRunArtifactRelation.RESUME),
        ),
    ),
    ("job_postings.import", "1"): _Projection(
        kind=AgentRunArtifactKind.JOB_POSTING_IMPORT,
        identifier_field="task_id",
        attribute_fields=(
            "status",
            "accepted_count",
            "rejected_count",
            "submitted_count",
        ),
    ),
    ("data_sources.create", "1"): _Projection(
        kind=AgentRunArtifactKind.DATA_SOURCE,
        identifier_field="source_id",
        attribute_fields=("name", "source_type", "trust_level", "status"),
    ),
}


def _scalar(value: object) -> Any | None:
    if isinstance(value, bool) or isinstance(value, int) or isinstance(value, float):
        return value
    if isinstance(value, str):
        return value[:_MAX_STRING_LENGTH] if value else None
    return None


def _flat_number_mapping(value: object) -> dict[str, float] | None:
    if not isinstance(value, Mapping):
        return None
    projected: dict[str, float] = {}
    for key, entry in value.items():
        if len(projected) >= _MAX_MAPPING_ENTRIES:
            break
        if not isinstance(key, str) or not key:
            continue
        if isinstance(entry, bool) or not isinstance(entry, (int, float)):
            continue
        projected[key[:_MAX_STRING_LENGTH]] = float(entry)
    return projected or None


def project_receipt_artifact(
    *,
    tool_name: str,
    tool_version: str,
    action_id: str,
    invocation_id: str,
    output: Mapping[str, Any] | None,
    produced_at: datetime,
) -> AgentRunArtifact | None:
    """Project one successful receipt, or ``None`` when it carries no artifact.

    Returning ``None`` is the normal outcome for an unregistered Tool or for a
    receipt whose output lost its identifier; the caller drops it silently
    rather than surfacing a half-built reference the UI cannot open.
    """

    projection = _PROJECTIONS.get((tool_name, tool_version))
    if projection is None or output is None:
        return None

    raw_identifier = output.get(projection.identifier_field)
    if not isinstance(raw_identifier, str) or not raw_identifier:
        return None
    artifact_id = raw_identifier[:_MAX_STRING_LENGTH]

    attributes: dict[str, Any] = {}
    for field in projection.attribute_fields:
        if field not in output:
            continue
        raw = output[field]
        value = (
            _flat_number_mapping(raw)
            if field in _FLAT_MAPPING_FIELDS
            else _scalar(raw)
        )
        if value is not None:
            attributes[field] = value

    links: list[AgentRunArtifactLink] = []
    seen: set[tuple[str, str]] = set()
    for field, relation in projection.link_fields:
        raw = output.get(field)
        if not isinstance(raw, str) or not raw:
            continue
        target_id = raw[:_MAX_STRING_LENGTH]
        key = (relation.value, target_id)
        if key in seen:
            continue
        seen.add(key)
        links.append(AgentRunArtifactLink(relation=relation, target_id=target_id))

    return AgentRunArtifact(
        artifact_kind=projection.kind,
        artifact_id=artifact_id,
        invocation_id=invocation_id,
        action_id=action_id,
        tool_name=tool_name,
        tool_version=tool_version,
        attributes=attributes,
        links=tuple(links),
        produced_at=produced_at,
    )


def projected_tool_refs() -> tuple[str, ...]:
    """Exact ``name@version`` refs this projection understands, for tests."""

    return tuple(sorted(f"{name}@{version}" for name, version in _PROJECTIONS))


__all__ = [
    "AgentRunArtifact",
    "AgentRunArtifactKind",
    "AgentRunArtifactLink",
    "AgentRunArtifactRelation",
    "project_receipt_artifact",
    "projected_tool_refs",
]
