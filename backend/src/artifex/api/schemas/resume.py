from __future__ import annotations

from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, Field

from artifex.api.schemas.common import StrictRequestModel
from artifex.api.schemas.data_source import ApiMeta
from artifex.extraction.candidate_evidence import CandidateEvidenceProfile
from artifex.models.resume import (
    ResumeParseStage,
    ResumeParseStatus,
    ResumeReviewStatus,
    ResumeRunSkillReviewStatus,
    ResumeSkillResolutionMethod,
    ResumeSkillResolutionStatus,
)


class ResumeAccepted(BaseModel):
    resume_id: str
    file_name: str
    parse_status: Literal["pending"]
    parse_run_id: str | None = None
    run_no: int = Field(default=1, ge=1)


class ResumeUploadItem(BaseModel):
    id: str
    resume_id: str
    parse_run_id: str | None = None
    file_name: str
    status: Literal["waiting", "parsing"]
    progress: float = Field(default=0, ge=0, le=1)
    stage: str = "queued"
    stage_label: str = "等待解析"
    queue_position: int | None = Field(default=None, ge=1)


class ResumeUploadRejection(BaseModel):
    file_name: str
    reason: str


class ResumeUploadReceipt(BaseModel):
    accepted: int = Field(ge=0)
    rejected: list[ResumeUploadRejection]
    items: list[ResumeUploadItem]


class ResumeParseSettings(StrictRequestModel):
    normalize_skills: bool = True
    hallucination_guard: bool = True


class ResumeParseAcceptedResponse(BaseModel):
    success: Literal[True]
    data: ResumeAccepted | ResumeUploadReceipt
    error: None
    meta: ApiMeta


class ResumeRunState(BaseModel):
    parse_run_id: str
    run_no: int = Field(ge=1)
    parse_status: ResumeParseStatus
    stage: ResumeParseStage
    stage_label: str
    progress: float = Field(ge=0, le=1)
    completed_stages: list[str]
    stage_updated_at: datetime
    state_version: int = Field(ge=0)
    attempt_count: int = Field(ge=0)
    retry_count: int = Field(ge=0)
    max_retries: int = Field(ge=0)
    retryable: bool
    latency_ms: int | None = Field(default=None, ge=0)
    started_at: datetime | None
    finished_at: datetime | None
    review_status: ResumeReviewStatus | None
    review_revision: int | None = Field(default=None, ge=0)
    normalize_skills: bool
    hallucination_guard: bool
    trigger: Literal["upload", "retry", "reparse", "edit", "restore"]


class ResumeSummary(BaseModel):
    resume_id: str
    file_name: str
    parse_status: ResumeParseStatus
    created_at: datetime
    updated_at: datetime
    candidate_name: str | None = None
    overall_confidence: float | None = Field(default=None, ge=0, le=1)
    skill_count: int | None = Field(default=None, ge=0)
    pending_count: int | None = Field(default=None, ge=0)
    archived_at: datetime | None = Field(
        default=None,
        description="归档时间；未归档为 null。归档采用软删除语义。",
    )
    latest_run: ResumeRunState | None = None


class ResumePage(BaseModel):
    items: list[ResumeSummary]
    page: int = Field(ge=1)
    page_size: int = Field(ge=1, le=100)
    total: int = Field(ge=0)
    has_next: bool


class ResumeListResponse(BaseModel):
    success: Literal[True]
    data: ResumePage
    error: None
    meta: ApiMeta


class MappedJobSkill(BaseModel):
    skill_id: str
    mapping_type: Literal["exact", "equivalent", "narrower", "broader", "related"]
    confidence: float = Field(ge=0, le=1)


class CandidateResumeSkill(BaseModel):
    resume_run_skill_id: str | None = None
    resume_skill_id: str | None
    skill_name: str
    category: str | None
    level: str | None
    experience_months: int | None = Field(ge=0)
    confidence: float = Field(ge=0, le=1)
    evidence_segment_ids: list[str]
    evidence_text: str
    resolution_status: ResumeSkillResolutionStatus
    resolution_method: ResumeSkillResolutionMethod | None
    mapped_job_skills: list[MappedJobSkill]
    review_status: ResumeRunSkillReviewStatus = ResumeRunSkillReviewStatus.UNREVIEWED
    manually_confirmed: bool = False
    is_manual: bool = False


class CandidateProfile(BaseModel):
    schema_version: str
    education: list[dict[str, Any]]
    work_experience_years: float = Field(ge=0)
    work_experiences: list[dict[str, Any]]
    project_experiences: list[dict[str, Any]]
    evidence_profile: CandidateEvidenceProfile | None = None
    skills: list[CandidateResumeSkill]
    overall_confidence: float = Field(ge=0, le=1)
    warnings: list[str]


class ResumeFailure(BaseModel):
    code: str
    message: str


class ResumePreviewPage(BaseModel):
    """One previewable page of the resume as it was parsed."""

    page_no: int = Field(ge=1, description="1 起的页码。")
    width: float = Field(gt=0, description="页面宽（源单位），仅用于还原宽高比。")
    height: float = Field(gt=0, description="页面高（源单位），仅用于还原宽高比。")
    image_available: bool = Field(
        description=(
            "该页是否已渲染出预览图。为 false 时不要请求图片端点：坐标仍然可用，"
            "但没有底图可叠加。"
        )
    )


class ResumeEvidenceBox(BaseModel):
    """证据片段在某一页上的归一化位置（左上原点，0–1）。"""

    segment_id: str = Field(description="与 evidence_segment_ids 对应的片段 ID。")
    page_no: int = Field(ge=1)
    left: float = Field(ge=0, le=1)
    top: float = Field(ge=0, le=1)
    width: float = Field(gt=0, le=1)
    height: float = Field(gt=0, le=1)


class ResumeDetail(BaseModel):
    resume_id: str
    file_name: str
    parse_status: ResumeParseStatus
    candidate_profile: CandidateProfile | None
    warnings: list[str]
    failure: ResumeFailure | None
    pending_count: int | None = Field(default=None, ge=0)
    review_status: ResumeReviewStatus | None = None
    review_revision: int | None = Field(default=None, ge=0)
    confirmation_source: Literal["auto", "manual"] | None = None
    latest_run: ResumeRunState | None = None
    candidate_name: str | None = None
    basic_fields: list[dict[str, Any]] = Field(default_factory=list)
    experiences: list[dict[str, Any]] = Field(default_factory=list)
    educations: list[dict[str, Any]] = Field(default_factory=list)
    projects: list[dict[str, Any]] = Field(default_factory=list)
    unreviewed_count: int | None = Field(
        default=None,
        ge=0,
        description=(
            "尚未被人逐项确认的履历项数量。与 pending_count 不同：这些项没有"
            "证据表明必须人工介入，因此只做提示，不阻塞确认入库。"
        ),
    )
    pages: list[ResumePreviewPage] = Field(
        default_factory=list,
        description=(
            "可预览的简历页面。解析时无法恢复版面几何（DOCX、纯文本，或 OCR "
            "未给出文本框）时为空数组，视图必须退回纯文本证据。"
        ),
    )
    evidence_boxes: list[ResumeEvidenceBox] = Field(
        default_factory=list,
        description=(
            "证据片段在页面上的位置。通过 segment_id 与技能的 "
            "evidence_segment_ids 关联；没有定位到的片段不会出现在这里。"
        ),
    )
    layout_source: Literal["digital_pdf", "ocr"] | None = Field(
        default=None,
        description=(
            "坐标来源。digital_pdf 取自 PDF 自带文本层，精确；ocr 为识别模型"
            "的推断结果。为 null 表示没有恢复出任何坐标。"
        ),
    )
    archived_at: datetime | None = Field(
        default=None,
        description=(
            "归档时间；未归档为 null。非空表示这是一条只读档案：详情与历史版本"
            "仍可读，但所有校对与工作流写操作都会被拒绝。"
        ),
    )


class ResumeProgressResponse(BaseModel):
    success: Literal[True]
    data: ResumeRunState
    error: None
    meta: ApiMeta


class ResumeVersion(BaseModel):
    parse_run_id: str
    run_no: int = Field(ge=1)
    parse_status: ResumeParseStatus
    stage: ResumeParseStage
    progress: float = Field(ge=0, le=1)
    trigger: Literal["upload", "retry", "reparse", "edit", "restore"]
    parent_parse_run_id: str | None
    review_status: ResumeReviewStatus | None
    review_revision: int | None = Field(default=None, ge=0)
    overall_confidence: float | None = Field(default=None, ge=0, le=1)
    latency_ms: int | None = Field(default=None, ge=0)
    error_code: str | None
    error_message: str | None
    created_at: datetime
    finished_at: datetime | None
    current: bool
    change_reason: str | None = None


class ResumeEditSkill(StrictRequestModel):
    name: str = Field(min_length=1, max_length=200)
    level: str | None = Field(default=None, max_length=30)


class _ResumeEditEntry(StrictRequestModel):
    """One structured history row as the manual editor sees it.

    ``source_index`` points at the row's position in the current version's
    ``parsed_result`` collection. The service merges the edited fields onto that
    record instead of rebuilding it, so keys the editor does not expose
    (evidence anchors, block ids, per-item confidence) survive a manual edit.
    ``None`` means the row was added by hand and has no ancestor.
    """

    source_index: int | None = Field(default=None, ge=0)
    start_date: str | None = Field(default=None, max_length=100)
    end_date: str | None = Field(default=None, max_length=100)
    description: str | None = Field(default=None, max_length=2000)


class ResumeEditEducation(_ResumeEditEntry):
    school: str | None = Field(default=None, max_length=200)
    major: str | None = Field(default=None, max_length=200)
    degree: str | None = Field(default=None, max_length=100)


class ResumeEditExperience(_ResumeEditEntry):
    company: str | None = Field(default=None, max_length=200)
    title: str | None = Field(default=None, max_length=200)


class ResumeEditProject(_ResumeEditEntry):
    project_name: str | None = Field(default=None, max_length=200)
    role: str | None = Field(default=None, max_length=200)


class ResumeEditRequest(StrictRequestModel):
    candidate_name: str = Field(min_length=1, max_length=200)
    work_experience_years: float = Field(ge=0, le=100)
    education: list[ResumeEditEducation] = Field(
        default_factory=list, max_length=100
    )
    work_experiences: list[ResumeEditExperience] = Field(
        default_factory=list, max_length=100
    )
    project_experiences: list[ResumeEditProject] = Field(
        default_factory=list, max_length=100
    )
    skills: list[ResumeEditSkill] = Field(default_factory=list, max_length=300)
    change_reason: str = Field(min_length=1, max_length=500)
    expected_parse_run_id: str = Field(min_length=1, max_length=64)


class ResumeRestoreRequest(StrictRequestModel):
    change_reason: str = Field(min_length=1, max_length=500)


class ResumeVersionMutation(BaseModel):
    resume_id: str
    parse_run_id: str
    run_no: int = Field(ge=1)
    version: str
    status: Literal["confirmed"]
    change_reason: str


class ResumeVersionMutationResponse(BaseModel):
    success: Literal[True]
    data: ResumeVersionMutation
    error: None
    meta: ApiMeta


class ResumeVersionsData(BaseModel):
    items: list[ResumeVersion]
    total: int = Field(ge=0)


class ResumeVersionsResponse(BaseModel):
    success: Literal[True]
    data: ResumeVersionsData
    error: None
    meta: ApiMeta


class ResumeReviewPatchRequest(StrictRequestModel):
    target_type: Literal["field", "experience", "education", "project", "skill"]
    target_id: str = Field(min_length=1, max_length=200)
    action: Literal["confirm", "update", "remove"]
    value: str | None = Field(default=None, max_length=1000)
    level: str | None = Field(default=None, max_length=30)
    expected_revision: int | None = Field(default=None, ge=0)


class ResumeSkillCreateRequest(StrictRequestModel):
    name: str = Field(
        min_length=1,
        max_length=200,
        description="技能名称；去除首尾空白并规范化后必须非空",
    )
    level: str | None = Field(default=None, max_length=30)
    evidence_text: str | None = Field(default=None, max_length=4000)
    expected_revision: int | None = Field(default=None, ge=0)


class ResumeProfileItemCreateRequest(StrictRequestModel):
    target_type: Literal["experience", "education", "project"]
    value: str = Field(min_length=1, max_length=1000)
    expected_revision: int | None = Field(default=None, ge=0)


class ResumeReviewMutation(BaseModel):
    pending_count: int = Field(ge=0)
    review_revision: int = Field(ge=0)
    review_status: ResumeReviewStatus
    unreviewed_count: int = Field(ge=0)
    resume_run_skill_id: str | None = None


class ResumeReviewMutationResponse(BaseModel):
    success: Literal[True]
    data: ResumeReviewMutation
    error: None
    meta: ApiMeta


class ResumeConfirmResult(BaseModel):
    status: Literal["confirmed"]
    talent_id: str
    parse_run_id: str
    version: str
    review_revision: int = Field(ge=0)
    confirmed_at: datetime


class ResumeConfirmResponse(BaseModel):
    success: Literal[True]
    data: ResumeConfirmResult
    error: None
    meta: ApiMeta


class ResumeWorkflowResult(BaseModel):
    resume_id: str
    status: str
    parse_run_id: str | None = None
    run_no: int | None = Field(default=None, ge=1)
    talent_id: str | None = None


class ResumeWorkflowResponse(BaseModel):
    success: Literal[True]
    data: ResumeWorkflowResult
    error: None
    meta: ApiMeta


class ResumeParseResponse(BaseModel):
    success: Literal[True]
    data: ResumeDetail
    error: None
    meta: ApiMeta


__all__ = [
    "CandidateProfile",
    "CandidateResumeSkill",
    "MappedJobSkill",
    "ResumeAccepted",
    "ResumeConfirmResponse",
    "ResumeConfirmResult",
    "ResumeParseAcceptedResponse",
    "ResumeParseSettings",
    "ResumeUploadItem",
    "ResumeUploadReceipt",
    "ResumeUploadRejection",
    "ResumeListResponse",
    "ResumeEvidenceBox",
    "ResumePage",
    "ResumePreviewPage",
    "ResumeSummary",
    "ResumeDetail",
    "ResumeEditEducation",
    "ResumeEditExperience",
    "ResumeEditProject",
    "ResumeEditRequest",
    "ResumeEditSkill",
    "ResumeProgressResponse",
    "ResumeProfileItemCreateRequest",
    "ResumeReviewMutation",
    "ResumeReviewMutationResponse",
    "ResumeReviewPatchRequest",
    "ResumeRunState",
    "ResumeRestoreRequest",
    "ResumeSkillCreateRequest",
    "ResumeVersion",
    "ResumeVersionMutation",
    "ResumeVersionMutationResponse",
    "ResumeVersionsData",
    "ResumeVersionsResponse",
    "ResumeWorkflowResponse",
    "ResumeWorkflowResult",
    "ResumeParseResponse",
    "ResumeFailure",
]
