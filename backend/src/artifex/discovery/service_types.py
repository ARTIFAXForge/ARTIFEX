"""新兴岗位发现的数据传输记录（ORM 与 API 之间的一层薄封装）。

算法输出（:mod:`artifex.discovery.schema`）不含持久化所需的 id/状态字段；这里
的字段记录携带 ``candidate_id`` / ``discovery_run_id`` 等持久化标识，由仓储
(``storage.postgres.discovery``) 落库并读回。
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from decimal import Decimal


@dataclass(frozen=True, slots=True)
class MemberRecord:
    job_id: str
    job_version_id: str | None
    name: str
    field: str
    novelty: float
    weight: float
    sort_order: int


@dataclass(frozen=True, slots=True)
class SkillRecord:
    skill_id: str
    name: str
    requirement_type: str
    weight: float
    member_count: int


@dataclass(frozen=True, slots=True)
class CandidateRecord:
    candidate_id: str
    workspace_id: str
    discovery_run_id: str
    name: str
    field_hint: str | None
    summary: str
    novelty: float
    coherence: float
    member_count: int
    status: str
    created_at: datetime | None
    growing_share: float = 0.0
    dynamic_evaluated_skills: int = 0
    dynamic_sample_available: bool = False
    members: tuple[MemberRecord, ...] = ()
    skills: tuple[SkillRecord, ...] = ()
    core_responsibilities: tuple[str, ...] = ()
    application_scenarios: tuple[str, ...] = ()


@dataclass(frozen=True, slots=True)
class DiscoveryRunRecord:
    discovery_run_id: str
    workspace_id: str
    analysis_version: str
    novelty_threshold: Decimal
    min_cluster_members: int
    listed_count: int
    novel_count: int
    cluster_count: int
    candidate_count: int
    candidates: tuple[CandidateRecord, ...] = field(default_factory=tuple)


@dataclass(frozen=True, slots=True)
class GenerationReferenceSkill:
    """A real, active skill relation belonging to one published JobVersion."""

    skill_id: str
    name: str
    category: str
    requirement_type: str
    weight: float
    confidence: float
    evidence_ids: tuple[str, ...] = ()


@dataclass(frozen=True, slots=True)
class GenerationReferenceJob:
    """Detached evidence package that remains safe after the session rolls back."""

    job_id: str
    job_version_id: str
    name: str
    field: str
    level: str
    definition: str
    responsibilities: tuple[str, ...]
    application_scenarios: tuple[str, ...]
    skills: tuple[GenerationReferenceSkill, ...]


@dataclass(frozen=True, slots=True)
class GenerationReplayRecord:
    """A workspace-scoped generation request already published atomically."""

    job_id: str
    job_number: str
    job_version_id: str
    revision_id: str
    revision_no: int
    payload: dict[str, object]
    generated_quality_evaluation_id: str | None = None
    generated_quality: dict[str, object] | None = None


__all__ = [
    "CandidateRecord",
    "DiscoveryRunRecord",
    "GenerationReferenceJob",
    "GenerationReferenceSkill",
    "GenerationReplayRecord",
    "MemberRecord",
    "SkillRecord",
]
