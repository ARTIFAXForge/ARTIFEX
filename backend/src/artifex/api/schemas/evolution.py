"""岗位能力动态更新 API 的请求/响应模型。

``analyze`` 是同步、确定性的数据库分析；数据就绪度不足会返回显式错误，而不是伪造任务。
"""

from __future__ import annotations

from datetime import date, datetime
from typing import Annotated, Literal

from pydantic import BaseModel, Field, StringConstraints, model_validator

from artifex.api.schemas.common import StrictRequestModel
from artifex.api.schemas.data_source import ApiMeta


SourceId = Annotated[
    str,
    StringConstraints(strip_whitespace=True, min_length=1, max_length=200),
]
EvolutionChangeId = Annotated[
    str,
    StringConstraints(strip_whitespace=True, min_length=1, max_length=64),
]
ReviewerName = Annotated[
    str,
    StringConstraints(strip_whitespace=True, min_length=1, max_length=200),
]
ReviewNote = Annotated[
    str,
    StringConstraints(strip_whitespace=True, min_length=1, max_length=10_000),
]


class TimeWindow(BaseModel):
    """一个以自然日为单位的时间窗口（契约 ``TimeWindow``）。"""

    start: date
    end: date

    @model_validator(mode="after")
    def _ordered(self) -> TimeWindow:
        if self.end < self.start:
            raise ValueError("时间窗口 end 不得早于 start")
        return self


class AnalyzeEvolutionRequest(StrictRequestModel):
    """触发一轮既有岗位能力演化分析。"""

    baseline_window: TimeWindow
    current_window: TimeWindow
    source_ids: list[SourceId] = Field(max_length=100)
    min_confidence: float = Field(default=0.75, ge=0, le=1)

    @model_validator(mode="after")
    def _valid_comparison(self) -> AnalyzeEvolutionRequest:
        if self.baseline_window.end >= self.current_window.start:
            raise ValueError("基准窗口必须早于且不得重叠当前窗口")
        if len(self.source_ids) != len(set(self.source_ids)):
            raise ValueError("source_ids 不得重复")
        return self


class ApproveEvolutionRequest(StrictRequestModel):
    """人工确认演化结果：分别给定通过/拒绝的变化 id。"""

    reviewer: ReviewerName
    approved_change_ids: list[EvolutionChangeId] = Field(max_length=1_000)
    rejected_change_ids: list[EvolutionChangeId] = Field(max_length=1_000)
    review_note: ReviewNote | None = None

    @model_validator(mode="after")
    def _valid_partition(self) -> ApproveEvolutionRequest:
        if len(self.approved_change_ids) != len(set(self.approved_change_ids)):
            raise ValueError("approved_change_ids 不得重复")
        if len(self.rejected_change_ids) != len(set(self.rejected_change_ids)):
            raise ValueError("rejected_change_ids 不得重复")
        if set(self.approved_change_ids) & set(self.rejected_change_ids):
            raise ValueError("同一变化不能同时通过和拒绝")
        return self


class ExtractionCohortData(BaseModel):
    model_name: str
    prompt_version: str
    schema_version: str
    normalizer_version: str | None


class CohortCountData(BaseModel):
    cohort: ExtractionCohortData
    posting_count: int = Field(ge=0)


class SourceCountData(BaseModel):
    source_id: str
    posting_count: int = Field(ge=0)


class EvolutionWindowDiagnostics(BaseModel):
    raw_posting_count: int = Field(ge=0)
    deduplicated_posting_count: int = Field(ge=0)
    selected_posting_count: int = Field(ge=0)
    duplicate_posting_count: int = Field(ge=0)
    missing_extraction_count: int = Field(ge=0)
    grounded_posting_count: int = Field(ge=0)
    selected_cohort_coverage: float = Field(ge=0, le=1)
    grounded_posting_share: float = Field(ge=0, le=1)
    cohort_counts: list[CohortCountData]
    source_counts: list[SourceCountData]


class EvolutionReadinessData(BaseModel):
    ready: bool
    reason_codes: list[str]
    selected_cohort: ExtractionCohortData | None
    linked_posting_count: int = Field(ge=0)
    missing_published_at_count: int = Field(ge=0)
    published_at_coverage: float = Field(ge=0, le=1)
    source_mix_overlap: float = Field(ge=0, le=1)
    baseline: EvolutionWindowDiagnostics
    current: EvolutionWindowDiagnostics


class EvolutionChange(BaseModel):
    """单条技能需求变化（契约 ``EvolutionChange``）。"""

    change_id: str
    change_type: Literal[
        "added",
        "removed",
        "strengthened",
        "weakened",
        "renamed",
        "merged",
        "split",
    ]
    skill_id: str
    skill_name: str
    confidence: float = Field(ge=0, le=1)
    summary: str
    evidence_ids: list[str]
    source_posting_ids: list[str]
    early_count: int = Field(ge=0)
    recent_count: int = Field(ge=0)
    early_share: float = Field(ge=0, le=1)
    recent_share: float = Field(ge=0, le=1)
    z_score: float
    decision: Literal["pending", "approved", "rejected"]


class EvolutionData(BaseModel):
    """最新演化结果的业务数据。"""

    evolution_id: str
    job_id: str
    job_name: str
    base_job_version: int = Field(ge=1)
    analysis_version: str
    baseline_window: TimeWindow
    current_window: TimeWindow
    baseline_posting_count: int = Field(ge=0)
    current_posting_count: int = Field(ge=0)
    skills_evaluated: int = Field(ge=0)
    change_count: int = Field(ge=0)
    readiness: EvolutionReadinessData
    changes: list[EvolutionChange] = Field(default_factory=list)
    status: Literal["no_change", "needs_review", "approved", "rejected"]
    applied_job_version: int | None
    reviewer: str | None
    review_note: str | None
    created_at: datetime | None
    approved_at: datetime | None


class EvolutionResponse(BaseModel):
    success: Literal[True]
    data: EvolutionData
    error: None
    meta: ApiMeta


class ApproveEvolutionData(BaseModel):
    evolution_id: str
    status: Literal["approved", "rejected"]
    applied_job_version: int | None
    idempotent_replay: bool


class ApproveEvolutionResponse(BaseModel):
    success: Literal[True]
    data: ApproveEvolutionData
    error: None
    meta: ApiMeta


__all__ = [
    "AnalyzeEvolutionRequest",
    "ApproveEvolutionData",
    "ApproveEvolutionRequest",
    "ApproveEvolutionResponse",
    "CohortCountData",
    "EvolutionChange",
    "EvolutionData",
    "EvolutionReadinessData",
    "EvolutionResponse",
    "EvolutionWindowDiagnostics",
    "ExtractionCohortData",
    "SourceCountData",
    "TimeWindow",
]
