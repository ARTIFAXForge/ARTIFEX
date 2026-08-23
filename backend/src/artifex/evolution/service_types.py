"""岗位能力演化分析的数据传输记录（ORM 与 API 之间的一层薄封装）。

算法输出（:mod:`artifex.evolution.schema`）不含持久化所需的 id/状态字段；这里的
记录携带 ``evolution_id`` / ``change_id`` 等持久化标识与审批状态，由仓储
(``storage.postgres.evolution``) 落库并读回。
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date, datetime
from decimal import Decimal


@dataclass(frozen=True, slots=True)
class EvolutionChangeRecord:
    change_id: str
    skill_id: str
    skill_name: str
    change_type: str
    confidence: Decimal
    summary: str
    evidence_ids: tuple[str, ...]
    early_count: int
    recent_count: int
    early_share: Decimal
    recent_share: Decimal
    z_score: Decimal
    decision: str = "pending"


@dataclass(frozen=True, slots=True)
class EvolutionRunRecord:
    evolution_id: str
    workspace_id: str
    job_id: str
    job_name: str
    source_ids: tuple[str, ...]
    baseline_start: date
    baseline_end: date
    current_start: date
    current_end: date
    confidence_min: Decimal
    status: str
    baseline_posting_count: int
    current_posting_count: int
    skills_evaluated: int
    change_count: int
    applied_job_version: int | None
    reviewer: str | None
    review_note: str | None
    created_at: datetime | None
    approved_at: datetime | None = None
    changes: tuple[EvolutionChangeRecord, ...] = field(default_factory=tuple)


@dataclass(frozen=True, slots=True)
class JobSkillWindowRecord:
    """一个既有岗位在"基准 vs 当前"两个时间窗口内的技能需求时序原始数据。"""

    job_id: str
    name: str
    field: str
    baseline_counts: dict[str, int]
    baseline_total: int
    current_counts: dict[str, int]
    current_total: int
    skill_names: dict[str, str]
    baseline_evidence: dict[str, list[str]] = field(default_factory=dict)
    current_evidence: dict[str, list[str]] = field(default_factory=dict)


__all__ = [
    "EvolutionChangeRecord",
    "EvolutionRunRecord",
    "JobSkillWindowRecord",
]