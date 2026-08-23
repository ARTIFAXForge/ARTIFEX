"""岗位能力动态更新 API 的请求/响应模型。

与静态 OpenAPI 契约 `contracts/api/openapi.yaml` 中以 ``evolution`` 为标签的三个接口
严格对齐：``analyze``(202 任务) -> ``latest``(查询) -> ``approve``(人工确认并应用新版本)。
"""

from __future__ import annotations

from datetime import date
from typing import Literal

from pydantic import BaseModel, Field, model_validator

from artifex.api.schemas.common import StrictRequestModel
from artifex.api.schemas.data_source import ApiMeta
from artifex.models.enums import ReviewStatus
from artifex.models.import_task import TaskStatus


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
    source_ids: list[str]
    min_confidence: float = Field(default=0.75, ge=0, le=1)


class ApproveEvolutionRequest(StrictRequestModel):
    """人工确认演化结果：分别给定通过/拒绝的变化 id。"""

    reviewer: str = Field(min_length=1)
    approved_change_ids: list[str]
    rejected_change_ids: list[str]
    review_note: str | None = None


class EvolutionChange(BaseModel):
    """单条技能需求变化（契约 ``EvolutionChange``）。"""

    change_id: str | None = None
    change_type: str
    skill_id: str
    skill_name: str
    confidence: float = Field(ge=0, le=1)
    summary: str
    evidence_ids: list[str]


class EvolutionData(BaseModel):
    """最新演化结果的业务数据。"""

    evolution_id: str | None = None
    job_id: str
    job_name: str
    baseline_window: TimeWindow | None = None
    current_window: TimeWindow | None = None
    changes: list[EvolutionChange] = Field(default_factory=list)
    status: str = ReviewStatus.DRAFT.value


class EvolutionResponse(BaseModel):
    success: Literal[True]
    data: EvolutionData
    error: None
    meta: ApiMeta


class TaskAcceptedData(BaseModel):
    task_id: str
    status: TaskStatus


class TaskAcceptedResponse(BaseModel):
    success: Literal[True]
    data: TaskAcceptedData
    error: None
    meta: ApiMeta


class ApproveEvolutionData(BaseModel):
    evolution_id: str
    status: str
    applied_job_version: int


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
    "EvolutionChange",
    "EvolutionData",
    "EvolutionResponse",
    "TaskAcceptedData",
    "TaskAcceptedResponse",
    "TimeWindow",
]