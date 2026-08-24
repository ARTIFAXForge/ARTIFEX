"""岗位能力演化服务与 PostgreSQL 仓储之间的稳定数据结构。"""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from datetime import date, datetime
from decimal import Decimal
from hashlib import sha256
import json
from typing import Any

from artifex.evolution.capability_schema import (
    PostingObservation,
    PreviousProfileItem,
    SkillProfilePolicy,
)


@dataclass(frozen=True, slots=True, order=True)
class ExtractionCohort:
    """会影响抽取语义的版本集合；内容指纹不属于 cohort。"""

    model_name: str
    prompt_version: str
    schema_version: str
    normalizer_version: str | None

    @property
    def key(self) -> str:
        return "\x1f".join(
            (
                self.model_name,
                self.prompt_version,
                self.schema_version,
                self.normalizer_version or "",
            )
        )

    def to_dict(self) -> dict[str, str | None]:
        return asdict(self)


@dataclass(frozen=True, slots=True)
class WindowPosting:
    """某时间窗口内、由一个岗位版本引用的一条原始 JD。"""

    raw_posting_id: str
    job_version_id: str
    content_hash: str
    source_id: str
    published_at: datetime
    collected_at: datetime
    cohort: ExtractionCohort | None


@dataclass(frozen=True, slots=True)
class CohortCount:
    cohort: ExtractionCohort
    posting_count: int

    def to_dict(self) -> dict[str, Any]:
        return {
            "cohort": self.cohort.to_dict(),
            "posting_count": self.posting_count,
        }


@dataclass(frozen=True, slots=True)
class SourceCount:
    source_id: str
    posting_count: int

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass(frozen=True, slots=True)
class WindowDiagnostics:
    """单个窗口从关联原始 JD 到最终统计样本的逐层计数。"""

    raw_posting_count: int = 0
    deduplicated_posting_count: int = 0
    selected_posting_count: int = 0
    duplicate_posting_count: int = 0
    missing_extraction_count: int = 0
    grounded_posting_count: int = 0
    cohort_counts: tuple[CohortCount, ...] = ()
    source_counts: tuple[SourceCount, ...] = ()

    @property
    def selected_cohort_coverage(self) -> float:
        if self.deduplicated_posting_count == 0:
            return 0.0
        return self.selected_posting_count / self.deduplicated_posting_count

    @property
    def grounded_posting_share(self) -> float:
        if self.selected_posting_count == 0:
            return 0.0
        return self.grounded_posting_count / self.selected_posting_count

    def to_dict(self) -> dict[str, Any]:
        return {
            "raw_posting_count": self.raw_posting_count,
            "deduplicated_posting_count": self.deduplicated_posting_count,
            "selected_posting_count": self.selected_posting_count,
            "duplicate_posting_count": self.duplicate_posting_count,
            "missing_extraction_count": self.missing_extraction_count,
            "grounded_posting_count": self.grounded_posting_count,
            "selected_cohort_coverage": round(
                self.selected_cohort_coverage,
                4,
            ),
            "grounded_posting_share": round(self.grounded_posting_share, 4),
            "cohort_counts": [item.to_dict() for item in self.cohort_counts],
            "source_counts": [item.to_dict() for item in self.source_counts],
        }


@dataclass(frozen=True, slots=True)
class EvolutionReadiness:
    """一次分析是否足以形成可供人工复核的岗位变化结论。"""

    ready: bool
    reason_codes: tuple[str, ...]
    selected_cohort: ExtractionCohort | None
    baseline: WindowDiagnostics
    current: WindowDiagnostics
    linked_posting_count: int
    missing_published_at_count: int

    @property
    def source_mix_overlap(self) -> float:
        """两个窗口来源占比分布的直方图交集，1 表示完全一致。"""
        baseline_total = self.baseline.selected_posting_count
        current_total = self.current.selected_posting_count
        if baseline_total == 0 or current_total == 0:
            return 0.0
        baseline = {
            item.source_id: item.posting_count / baseline_total
            for item in self.baseline.source_counts
        }
        current = {
            item.source_id: item.posting_count / current_total
            for item in self.current.source_counts
        }
        return sum(
            min(baseline.get(source_id, 0.0), current.get(source_id, 0.0))
            for source_id in baseline.keys() | current.keys()
        )

    @property
    def published_at_coverage(self) -> float:
        if self.linked_posting_count == 0:
            return 0.0
        return (
            self.linked_posting_count - self.missing_published_at_count
        ) / self.linked_posting_count

    def to_dict(self) -> dict[str, Any]:
        return {
            "ready": self.ready,
            "reason_codes": list(self.reason_codes),
            "selected_cohort": (
                self.selected_cohort.to_dict()
                if self.selected_cohort is not None
                else None
            ),
            "linked_posting_count": self.linked_posting_count,
            "missing_published_at_count": self.missing_published_at_count,
            "published_at_coverage": round(self.published_at_coverage, 4),
            "source_mix_overlap": round(self.source_mix_overlap, 4),
            "baseline": self.baseline.to_dict(),
            "current": self.current.to_dict(),
        }


@dataclass(frozen=True, slots=True)
class EvolutionChangeRecord:
    change_id: str
    skill_id: str
    skill_name: str
    change_type: str
    confidence: Decimal
    summary: str
    evidence_ids: tuple[str, ...]
    source_posting_ids: tuple[str, ...]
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
    base_job_version: int
    source_ids: tuple[str, ...]
    baseline_start: date
    baseline_end: date
    current_start: date
    current_end: date
    confidence_min: Decimal
    status: str
    analysis_version: str
    input_digest: str
    readiness: dict[str, Any]
    baseline_posting_count: int
    current_posting_count: int
    skills_evaluated: int
    change_count: int
    applied_job_version: int | None
    reviewer: str | None
    review_note: str | None
    created_at: datetime | None
    approved_at: datetime | None = None
    approval_digest: str | None = None
    changes: tuple[EvolutionChangeRecord, ...] = field(default_factory=tuple)


@dataclass(frozen=True, slots=True)
class EvolutionApprovalResult:
    status: str
    applied_job_version: int | None
    idempotent_replay: bool = False


@dataclass(frozen=True, slots=True)
class JobSkillWindowRecord:
    """既有岗位在基准/当前窗口内，经质量守卫后的技能统计。"""

    job_id: str
    name: str
    field: str
    baseline_counts: dict[str, int]
    baseline_total: int
    current_counts: dict[str, int]
    current_total: int
    skill_names: dict[str, str]
    baseline_evidence_ids: dict[str, list[str]] = field(default_factory=dict)
    current_evidence_ids: dict[str, list[str]] = field(default_factory=dict)
    baseline_source_posting_ids: dict[str, list[str]] = field(default_factory=dict)
    current_source_posting_ids: dict[str, list[str]] = field(default_factory=dict)
    readiness: EvolutionReadiness | None = None
    selected_content_hashes: tuple[str, ...] = ()

    def snapshot_digest(self) -> str:
        """返回决定算法输出的、顺序稳定的输入摘要。"""
        payload = {
            "job_id": self.job_id,
            "baseline_counts": self.baseline_counts,
            "baseline_total": self.baseline_total,
            "current_counts": self.current_counts,
            "current_total": self.current_total,
            "skill_names": self.skill_names,
            "baseline_evidence_ids": self.baseline_evidence_ids,
            "current_evidence_ids": self.current_evidence_ids,
            "readiness": self.readiness.to_dict() if self.readiness else None,
            "selected_content_hashes": self.selected_content_hashes,
        }
        encoded = json.dumps(
            payload,
            ensure_ascii=False,
            sort_keys=True,
            separators=(",", ":"),
        ).encode("utf-8")
        return sha256(encoded).hexdigest()


@dataclass(frozen=True, slots=True)
class CapabilityAnalysisInput:
    job_id: str
    job_name: str
    observations: tuple[PostingObservation, ...]
    base_job_version: int = 1
    role_field: str = ""
    role_level: str = ""
    is_leaf_role: bool = True
    policies: tuple[SkillProfilePolicy, ...] = ()
    previous_items: tuple[PreviousProfileItem, ...] = ()


@dataclass(frozen=True, slots=True)
class CapabilityCandidateRecord:
    candidate_id: str
    item_type: str
    item_id: str
    name: str
    requirement_level: str
    trend_state: str
    scope: str
    confidence: float
    publishable: bool
    decision: str
    payload: dict[str, Any]


@dataclass(frozen=True, slots=True)
class CapabilityRunRecord:
    evolution_id: str
    job_id: str
    job_name: str
    baseline_start: date
    baseline_end: date
    current_start: date
    current_end: date
    status: str
    ready: bool
    analysis_version: str
    profile_hash: str | None
    diagnostics: dict[str, Any]
    events: tuple[dict[str, Any], ...]
    candidates: tuple[CapabilityCandidateRecord, ...]
    applied_profile_version_id: str | None = None
    created_at: datetime | None = None


@dataclass(frozen=True, slots=True)
class CapabilityProfileItemRecord:
    item_type: str
    item_id: str
    name: str
    requirement_level: str
    trend_state: str
    scope: str
    confidence: float
    payload: dict[str, Any]


@dataclass(frozen=True, slots=True)
class CapabilityProfileRecord:
    profile_version_id: str
    job_id: str
    version: int
    profile_hash: str
    algorithm_version: str
    source_evolution_id: str
    previous_profile_version_id: str | None
    published_by: str
    publish_note: str | None
    published_at: datetime
    items: tuple[CapabilityProfileItemRecord, ...]


@dataclass(frozen=True, slots=True)
class CapabilityWebRetrievalRecord:
    retrieval_id: str
    target_window: str
    observed_window: str | None
    origin: str
    query: str
    provider: str
    search_rank: int
    result_title: str
    result_snippet: str
    result_source: str
    requested_url: str
    final_url: str | None
    source_domain: str
    status: str
    http_status_code: int | None
    content_type: str | None
    content_digest: str | None
    content_bytes: int | None
    observed_title: str | None
    observed_company: str | None
    observed_location: str | None
    observed_published_at: datetime | None
    source_id: str | None
    import_task_id: str | None
    import_retry_count: int
    import_attempts: tuple[dict[str, Any], ...]
    next_import_retry_at: datetime | None
    raw_posting_id: str | None
    extraction_id: str | None
    matched_job_id: str | None
    job_version_id: str | None
    fetch_mode: str | None
    crawl4ai_used: bool
    duplicate_content: bool
    role_match_confidence: float | None
    extraction_cohort: dict[str, Any] | None
    decision_reason_codes: tuple[str, ...]
    error_code: str | None
    error_message: str | None
    searched_at: datetime
    fetched_at: datetime | None


@dataclass(frozen=True, slots=True)
class CapabilitySupplementRecord:
    supplement_run_id: str
    source_evolution_id: str
    result_evolution_id: str | None
    job_id: str
    job_name: str
    role_field: str
    role_level: str
    baseline_start: date
    baseline_end: date
    current_start: date
    current_end: date
    min_confidence: float
    target_cohort: dict[str, Any]
    status: str
    trigger_reason_codes: tuple[str, ...]
    trigger_diagnostics: dict[str, Any]
    search_log: tuple[dict[str, Any], ...]
    result_ready: bool
    error_code: str | None
    error_message: str | None
    attempt_count: int
    failure_count: int
    started_at: datetime | None
    finished_at: datetime | None
    created_at: datetime
    updated_at: datetime
    retrievals: tuple[CapabilityWebRetrievalRecord, ...] = ()


__all__ = [
    "CapabilityAnalysisInput",
    "CapabilityCandidateRecord",
    "CapabilityProfileItemRecord",
    "CapabilityProfileRecord",
    "CapabilityRunRecord",
    "CapabilitySupplementRecord",
    "CapabilityWebRetrievalRecord",
    "CohortCount",
    "EvolutionApprovalResult",
    "EvolutionChangeRecord",
    "EvolutionReadiness",
    "EvolutionRunRecord",
    "ExtractionCohort",
    "JobSkillWindowRecord",
    "SourceCount",
    "WindowDiagnostics",
    "WindowPosting",
]
