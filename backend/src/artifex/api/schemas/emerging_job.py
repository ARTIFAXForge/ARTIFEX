"""新兴岗位定向生成 API 的请求/响应模型。"""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field, field_validator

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


__all__ = [
    "EmergingRoleGenerateData",
    "EmergingRoleGenerateRequest",
    "EmergingRoleGenerateResponse",
    "GeneratedJobReference",
    "GeneratedJobSkill",
    "GeneratedJobTopic",
    "GeneratedJobWebSource",
]
