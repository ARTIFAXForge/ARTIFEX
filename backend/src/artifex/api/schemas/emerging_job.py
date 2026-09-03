"""新兴岗位发现 API 的请求/响应模型。"""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator

from artifex.api.schemas.common import StrictRequestModel
from artifex.api.schemas.data_source import ApiMeta
from artifex.api.schemas.job import GeneratedJobQualityScores
from artifex.models.enums import JobLevel, RequirementType, SkillCategory


class EmergingRoleGenerateRequest(StrictRequestModel):
    """Natural-language intent is not formal market or skill evidence."""

    direction: str = Field(min_length=8, max_length=1000)
    field: str | None = Field(
        default=None,
        pattern=r"^[a-z][a-z0-9_]*$",
        max_length=64,
    )
    level: JobLevel | None = None
    allow_web_search: bool = True

    @field_validator("direction")
    @classmethod
    def _normalize_direction(cls, value: str) -> str:
        normalized = " ".join(value.split())
        if len(normalized) < 8:
            raise ValueError("岗位方向至少需要 8 个有效字符")
        return normalized


class GeneratedJobSkill(BaseModel):
    skill_id: str
    name: str
    category: SkillCategory
    requirement_type: RequirementType
    weight: float = Field(ge=0, le=1)
    confidence: float = Field(ge=0, le=1)
    evidence_ids: list[str]
    ecosystem_evidence_ids: list[str] = Field(
        default_factory=list,
        exclude_if=lambda value: not value,
    )
    source_job_version_ids: list[str]
    source_skill_candidate_ids: list[str] = Field(
        default_factory=list,
        exclude_if=lambda value: not value,
    )
    source_topic_ids: list[str]
    reason: str


class GeneratedJobReference(BaseModel):
    job_id: str
    job_version_id: str
    name: str
    field: str


class GeneratedJobTopic(BaseModel):
    topic_id: str
    topic_name: str
    capability_name: str
    robust_cross_source: bool
    evidence_count: int = Field(ge=1)


class GeneratedJobWebSource(BaseModel):
    title: str
    url: str
    snippet: str
    source: str


class EmergingRoleGenerateData(BaseModel):
    job_id: str
    job_number: str
    job_name: str
    field: str
    level: JobLevel
    status: Literal["published"]
    source_id: str
    source_name: str
    job_version_id: str
    version: int = Field(ge=1)
    extraction_revision_id: str
    extraction_revision_no: int = Field(ge=1)
    definition: str
    responsibilities: list[str]
    application_scenarios: list[str]
    skills: list[GeneratedJobSkill]
    direction: str
    generation_summary: str
    generated_quality: GeneratedJobQualityScores | None
    reference_jobs: list[GeneratedJobReference]
    matched_topics: list[GeneratedJobTopic]
    web_sources: list[GeneratedJobWebSource]
    discovery_candidate_count: int = Field(ge=0)
    model_name: str
    prompt_version: str
    llm_requests: int = Field(ge=0)
    input_tokens: int = Field(ge=0)
    output_tokens: int = Field(ge=0)
    latency_ms: float = Field(ge=0)
    estimated_cost_cny: float | None = Field(default=None, ge=0)
    idempotent_replay: bool = False


class EmergingRoleGenerateResponse(BaseModel):
    success: Literal[True]
    data: EmergingRoleGenerateData
    error: None
    meta: ApiMeta


class EmergingRoleMember(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    job_id: str
    name: str
    field: str
    novelty: float = Field(ge=0, le=1)
    weight: float = Field(ge=0, le=1)


class EmergingRoleSkill(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    skill_id: str
    name: str
    requirement_type: str
    weight: float = Field(ge=0, le=1)
    member_count: int = Field(ge=1)


class EmergingRoleCandidateSummary(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    candidate_id: str
    discovery_run_id: str
    name: str
    field_hint: str | None
    summary: str
    novelty: float = Field(ge=0, le=1)
    coherence: float = Field(ge=0, le=1)
    member_count: int = Field(ge=1)
    status: str
    growing_share: float = Field(default=0, ge=0, le=1)
    dynamic_evaluated_skills: int = Field(default=0, ge=0)
    dynamic_sample_available: bool = False


class EmergingRolePage(BaseModel):
    items: list[EmergingRoleCandidateSummary]
    page: int = Field(ge=1)
    page_size: int = Field(ge=1, le=100)
    total: int = Field(ge=0)
    has_next: bool


class EmergingRoleCandidateDetail(EmergingRoleCandidateSummary):
    # 岗位五要素：名称 / 摘要在 Summary 里，技能画像在 skills 里，这里补齐
    # 「核心职责」与「典型行业应用场景」，均由成员岗位版本聚合而来。
    core_responsibilities: list[str]
    application_scenarios: list[str]
    members: list[EmergingRoleMember]
    skills: list[EmergingRoleSkill]


class EmergingRoleAnalyzeData(BaseModel):
    discovery_run_id: str
    analysis_version: str
    novelty_threshold: float = Field(ge=0, le=1)
    min_cluster_members: int = Field(ge=1)
    listed_count: int = Field(ge=0)
    novel_count: int = Field(ge=0)
    cluster_count: int = Field(ge=0)
    candidate_count: int = Field(ge=0)


class EmergingRoleListResponse(BaseModel):
    success: Literal[True]
    data: EmergingRolePage
    error: None
    meta: ApiMeta


class EmergingRoleDetailResponse(BaseModel):
    success: Literal[True]
    data: EmergingRoleCandidateDetail
    error: None
    meta: ApiMeta


class EmergingRoleAnalyzeResponse(BaseModel):
    success: Literal[True]
    data: EmergingRoleAnalyzeData
    error: None
    meta: ApiMeta


class EmergingRoleAnalyzeRequest(StrictRequestModel):
    """触发一轮新兴岗位发现分析的请求体（参数均可选）。"""

    novelty_threshold: float | None = Field(default=None, ge=0, le=1)
    min_cluster_members: int | None = Field(default=None, ge=1, le=100)

    @field_validator("novelty_threshold")
    @classmethod
    def _threshold(cls, value: float | None) -> float | None:
        if value is None:
            return None
        return round(value, 4)


class EmergingRoleCandidateEditRequest(StrictRequestModel):
    """编辑既有新兴岗位候选（可只更新部分字段；状态用枚举流转）。"""

    name: str | None = Field(default=None, min_length=1, max_length=300)
    summary: str | None = Field(default=None, min_length=1, max_length=4000)
    status: (
        Literal["draft", "needs_review", "approved", "rejected", "published"] | None
    ) = None


class EmergingRoleCandidateEditResponse(BaseModel):
    success: Literal[True]
    data: EmergingRoleCandidateDetail
    error: None
    meta: ApiMeta


__all__ = [
    "EmergingRoleAnalyzeData",
    "EmergingRoleAnalyzeRequest",
    "EmergingRoleAnalyzeResponse",
    "EmergingRoleCandidateDetail",
    "EmergingRoleCandidateEditRequest",
    "EmergingRoleCandidateEditResponse",
    "EmergingRoleCandidateSummary",
    "EmergingRoleGenerateData",
    "EmergingRoleGenerateRequest",
    "EmergingRoleGenerateResponse",
    "EmergingRoleListResponse",
    "EmergingRoleMember",
    "EmergingRolePage",
    "EmergingRoleSkill",
    "GeneratedJobReference",
    "GeneratedJobSkill",
    "GeneratedJobTopic",
    "GeneratedJobWebSource",
]
