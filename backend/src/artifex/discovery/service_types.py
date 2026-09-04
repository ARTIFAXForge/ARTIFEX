"""定向岗位生成的数据传输记录（ORM 与 API 之间的一层薄封装）。

定向生成链路（``discovery.job_generator``）使用的证据包与幂等重放记录，
由仓储（``storage.postgres.discovery``）读取。
"""

from __future__ import annotations

from dataclasses import dataclass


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
    "GenerationReferenceJob",
    "GenerationReferenceSkill",
    "GenerationReplayRecord",
]
