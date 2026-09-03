"""Response models for the eight `/resume-workbench/*` aggregate endpoints.

The workbench routers used to return bare `dict`s, so `app.openapi()` published
those operations with an empty `200` schema while `contracts/api/openapi.yaml`
carried a full hand-written one. Declaring the shapes here makes the runtime
document the single source of truth again, and FastAPI now validates every
aggregate before it reaches the browser.

Nullability is deliberate throughout: a field is optional only where the backend
genuinely has nothing to say. Coercing "unknown" into `0` is what made the UI
render a fabricated `0.0%` confidence, so the models keep `None` reachable and
the views degrade on it.
"""

from __future__ import annotations

from datetime import datetime
from typing import Literal

from pydantic import BaseModel, Field

from artifex.api.schemas.data_source import ApiMeta
from artifex.models.resume import (
    ResumeParseStage,
    ResumeParseStatus,
    ResumeReviewStatus,
)


QueueStatus = Literal["waiting", "parsing", "confirmed", "failed"]
GapRequirement = Literal["must", "bonus"]
# 与 /learning-paths 契约同一组取值：structured_llm 为模型生成，evidence_fallback 为
# 无模型时按既有证据拼出的保守兜底方案，界面必须显式标注，不得冒充 AI 规划。
LearningPathGenerator = Literal["structured_llm", "evidence_fallback"]


class ResumeWorkbenchQueueError(BaseModel):
    code: str
    message: str
    detail: str | None
    retry_count: int = Field(ge=0)
    max_retries: int = Field(ge=0)
    retryable: bool


class ResumeWorkbenchQueueItem(BaseModel):
    id: str
    resume_id: str
    parse_run_id: str
    file_name: str
    file_type: str
    candidate_name: str | None
    status: QueueStatus
    progress: float = Field(ge=0, le=1)
    stage: ResumeParseStage
    stage_label: str
    queue_position: int | None = Field(ge=1)
    confidence: float | None = Field(ge=0, le=1)
    low_confidence_count: int | None = Field(ge=0)
    skill_count: int = Field(ge=0)
    submitted_at: datetime
    talent_id: str | None
    review_status: ResumeReviewStatus | None
    review_revision: int | None = Field(ge=0)
    error: ResumeWorkbenchQueueError | None


class ResumeWorkbenchQueueCounts(BaseModel):
    all: int = Field(ge=0)
    parsing: int = Field(ge=0)
    confirmed: int = Field(ge=0)
    failed: int = Field(ge=0)


class ResumeWorkbenchQueuePage(BaseModel):
    items: list[ResumeWorkbenchQueueItem]
    counts: ResumeWorkbenchQueueCounts
    page: int = Field(ge=1)
    page_size: int = Field(ge=1, le=100)
    total: int = Field(ge=0)
    has_next: bool
    snapshot_limit: int = Field(
        ge=0,
        description="本次聚合实际扫描的解析记录上限。",
    )
    snapshot_truncated: bool = Field(
        description="真实反映快照是否被 snapshot_limit 截断；counts 与 total 只覆盖快照内的记录。",
    )


class ResumeWorkbenchQueueResponse(BaseModel):
    success: Literal[True]
    data: ResumeWorkbenchQueuePage
    error: None
    meta: ApiMeta


class ResumeWorkbenchTodayStats(BaseModel):
    parsed_count: int = Field(ge=0)
    imported_count: int = Field(ge=0)
    success_rate: float | None = Field(ge=0, le=1)
    avg_seconds: float | None = Field(ge=0)
    snapshot_limit: int = Field(ge=0)
    snapshot_truncated: bool


class ResumeWorkbenchTodayStatsResponse(BaseModel):
    success: Literal[True]
    data: ResumeWorkbenchTodayStats
    error: None
    meta: ApiMeta


class ResumeWorkbenchJob(BaseModel):
    id: str
    name: str
    graph_version: str
    required_count: int = Field(ge=0)
    must_count: int = Field(ge=0)
    bonus_count: int = Field(ge=0)
    estimated_score: None = Field(
        description="后端不预估匹配分；恒为 null，前端不得据此排序。",
    )


class ResumeWorkbenchJobList(BaseModel):
    items: list[ResumeWorkbenchJob]
    page: int = Field(ge=1)
    page_size: int = Field(ge=1, le=100)
    total: int = Field(ge=0)
    has_next: bool


class ResumeWorkbenchJobListResponse(BaseModel):
    success: Literal[True]
    data: ResumeWorkbenchJobList
    error: None
    meta: ApiMeta


class ResumeWorkbenchTalentSummary(BaseModel):
    id: str
    name: str
    target_job: str | None
    top_skills: list[str] = Field(max_length=5)
    skill_total: int = Field(ge=0)
    confidence: float | None = Field(
        ge=0,
        le=1,
        description="解析未产出整体置信度时为 null，调用方必须降级展示而不是渲染 0%。",
    )
    manual_confirmed: bool
    last_score: int | None = Field(ge=0, le=100)
    imported_at: datetime


class ResumeWorkbenchTalentPage(BaseModel):
    items: list[ResumeWorkbenchTalentSummary]
    page: int = Field(ge=1)
    page_size: int = Field(ge=1, le=100)
    total: int = Field(ge=0)
    has_next: bool
    snapshot_limit: int = Field(ge=0)
    snapshot_truncated: bool
    match_snapshot_limit: int = Field(
        ge=0,
        description="补齐 last_score/target_job 时扫描的成功匹配记录上限。",
    )
    match_snapshot_truncated: bool = Field(
        description="成功匹配记录被上限截断时为 true，last_score 可能不是最新一次匹配。",
    )


class ResumeWorkbenchTalentListResponse(BaseModel):
    success: Literal[True]
    data: ResumeWorkbenchTalentPage
    error: None
    meta: ApiMeta


class ResumeWorkbenchTalentSkill(BaseModel):
    name: str | None
    level: int = Field(ge=1, le=3)
    evidence_count: int = Field(ge=0)
    evidence_snippet: str | None
    normalization_path: list[str | None]


class ResumeWorkbenchTalentSkillGroup(BaseModel):
    label: str
    skills: list[ResumeWorkbenchTalentSkill]


class ResumeWorkbenchTalentVersion(BaseModel):
    version: str
    date: datetime
    confidence: float | None = Field(ge=0, le=1)
    current: bool
    parse_run_id: str
    status: ResumeParseStatus


class ResumeWorkbenchTalentHistoryReport(BaseModel):
    report_id: str
    job_name: str
    score: int = Field(ge=0, le=100)
    date: datetime


class ResumeWorkbenchTalentLatestReport(BaseModel):
    report_id: str
    score: int = Field(ge=0, le=100)
    job_name: str
    missing: int = Field(ge=0)
    improve: int = Field(ge=0)
    owned: int = Field(ge=0)


class ResumeWorkbenchTalentProfile(BaseModel):
    id: str
    name: str
    status_label: str
    confidence: float | None = Field(ge=0, le=1)
    manual_confirmed: bool
    degree: str | None
    years_label: str
    work_experience_years: float | None = Field(
        ge=0,
        description="years_label 的数值来源；缺少画像时为 null。",
    )
    city: None = Field(
        description="后端没有结构化城市字段；恒为 null。",
    )
    target_job: str | None
    skill_total: int = Field(ge=0)
    skill_groups: list[ResumeWorkbenchTalentSkillGroup]
    versions: list[ResumeWorkbenchTalentVersion]
    history_reports: list[ResumeWorkbenchTalentHistoryReport]
    history_truncated: bool
    history_limit: int = Field(
        ge=0,
        description="匹配历史扫描上限，供前端在截断提示里说出真实数字。",
    )
    latest_report: ResumeWorkbenchTalentLatestReport | None


class ResumeWorkbenchTalentResponse(BaseModel):
    success: Literal[True]
    data: ResumeWorkbenchTalentProfile
    error: None
    meta: ApiMeta


class ResumeWorkbenchMatchCreated(BaseModel):
    report_id: str


class ResumeWorkbenchMatchCreatedResponse(BaseModel):
    success: Literal[True]
    data: ResumeWorkbenchMatchCreated
    error: None
    meta: ApiMeta


class ResumeWorkbenchReportDimension(BaseModel):
    key: Literal[
        "required_skills",
        "preferred_skills",
        "project_experience",
        "domain_experience",
    ]
    label: str
    weight: None = Field(
        description="后端不公开维度权重；恒为 null。",
    )
    score: int = Field(ge=0, le=100)


class ResumeWorkbenchReportOwnedSkill(BaseModel):
    skill: str
    note: str


class ResumeWorkbenchReportImproveSkill(BaseModel):
    skill: str
    required: GapRequirement | None = Field(
        description=(
            "取自岗位版本上该技能真实的 required/preferred 标注；历史记录里"
            "没有这个标注时为 null，不得用匹配类型冒充「必备」。"
        ),
    )
    note: str


class ResumeWorkbenchReportMissingSkill(BaseModel):
    skill: str
    required: GapRequirement | None = Field(
        description="同 improve.required：无岗位要求依据时为 null。",
    )
    note: str
    jd_evidence_count: int | None = Field(ge=1)


class ResumeWorkbenchReportAdvantageSkill(BaseModel):
    skill: str
    note: str


class ResumeWorkbenchReportGaps(BaseModel):
    """三列差距只在岗位要求集合（必备 + 加分）上划分，额外优势单列。

    已具备 / 待提升按证据引擎的裁定强度归类（直接胜任、等价胜任 → 已具备；
    可迁移 → 待提升），与匹配评分用的是同一张强度表；岗位没要求、候选人却具备的
    技能进 advantage，不再混进「已具备」冒充岗位要求的覆盖。
    """

    owned: list[ResumeWorkbenchReportOwnedSkill]
    improve: list[ResumeWorkbenchReportImproveSkill]
    missing: list[ResumeWorkbenchReportMissingSkill]
    advantage: list[ResumeWorkbenchReportAdvantageSkill] = Field(
        description="岗位未要求但候选人具备的技能；不计入三列差距。",
    )


class ResumeWorkbenchLearningStage(BaseModel):
    label: str
    title: str
    content: str
    resources: str
    topics: list[str] = Field(description="该阶段的学习主题（规划引擎 learning_tasks）。")
    tasks: list[str] = Field(description="该阶段的实练任务（规划引擎 practice_tasks）。")
    acceptance_criteria: list[str] = Field(
        description="验收标准（规划引擎 checkpoints）。",
    )
    deliverables: list[str] = Field(
        description="交付物；规划引擎每阶段只产出一条 deliverable，为空时为空数组。",
    )
    evidence_to_collect: list[str] = Field(description="需要沉淀的验收证据。")
    retest_from: None = Field(description="后端不产出复测区间；恒为 null。")
    retest_to: None = Field(description="后端不产出复测区间；恒为 null。")


class ResumeWorkbenchReportPath(BaseModel):
    strategy: str
    stages: list[ResumeWorkbenchLearningStage]
    generator: LearningPathGenerator = Field(
        description="evidence_fallback 表示无模型时的保守兜底方案，界面必须显式标注。",
    )
    generation_warning: str | None = Field(
        description="兜底或降级时规划引擎给出的说明；正常生成为 null。",
    )


class ResumeWorkbenchMatchReport(BaseModel):
    id: str
    talent_id: str
    talent_name: str
    job_id: str
    job_name: str
    graph_version: str | None = Field(
        description="岗位版本号；岗位已不在目录中时为 null，前端按未知降级。",
    )
    created_at: datetime
    total_score: int = Field(ge=0, le=100)
    verdict: str
    dims: list[ResumeWorkbenchReportDimension]
    gaps: ResumeWorkbenchReportGaps
    path: ResumeWorkbenchReportPath | None


class ResumeWorkbenchMatchReportResponse(BaseModel):
    success: Literal[True]
    data: ResumeWorkbenchMatchReport
    error: None
    meta: ApiMeta


class ResumeWorkbenchLearningPath(BaseModel):
    learning_path_id: str
    strategy: str
    stages: list[ResumeWorkbenchLearningStage]
    generator: LearningPathGenerator = Field(
        description="evidence_fallback 表示无模型时的保守兜底方案，界面必须显式标注。",
    )
    generation_warning: str | None = Field(
        description="兜底或降级时规划引擎给出的说明；正常生成为 null。",
    )


class ResumeWorkbenchLearningPathResponse(BaseModel):
    success: Literal[True]
    data: ResumeWorkbenchLearningPath
    error: None
    meta: ApiMeta


__all__ = [
    "ResumeWorkbenchJob",
    "ResumeWorkbenchJobList",
    "ResumeWorkbenchJobListResponse",
    "ResumeWorkbenchLearningPath",
    "ResumeWorkbenchLearningPathResponse",
    "ResumeWorkbenchLearningStage",
    "ResumeWorkbenchMatchCreated",
    "ResumeWorkbenchMatchCreatedResponse",
    "ResumeWorkbenchMatchReport",
    "ResumeWorkbenchMatchReportResponse",
    "ResumeWorkbenchQueueCounts",
    "ResumeWorkbenchQueueError",
    "ResumeWorkbenchQueueItem",
    "ResumeWorkbenchQueuePage",
    "ResumeWorkbenchQueueResponse",
    "ResumeWorkbenchReportAdvantageSkill",
    "ResumeWorkbenchReportDimension",
    "ResumeWorkbenchReportGaps",
    "ResumeWorkbenchReportImproveSkill",
    "ResumeWorkbenchReportMissingSkill",
    "ResumeWorkbenchReportOwnedSkill",
    "ResumeWorkbenchReportPath",
    "ResumeWorkbenchTalentHistoryReport",
    "ResumeWorkbenchTalentLatestReport",
    "ResumeWorkbenchTalentListResponse",
    "ResumeWorkbenchTalentPage",
    "ResumeWorkbenchTalentProfile",
    "ResumeWorkbenchTalentResponse",
    "ResumeWorkbenchTalentSkill",
    "ResumeWorkbenchTalentSkillGroup",
    "ResumeWorkbenchTalentSummary",
    "ResumeWorkbenchTalentVersion",
    "ResumeWorkbenchTodayStats",
    "ResumeWorkbenchTodayStatsResponse",
]
