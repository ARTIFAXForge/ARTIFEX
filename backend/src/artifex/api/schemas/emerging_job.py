"""新兴岗位发现 API 的请求/响应模型。"""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator

from artifex.api.schemas.common import StrictRequestModel
from artifex.api.schemas.data_source import ApiMeta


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


class EmergingRolePage(BaseModel):
    items: list[EmergingRoleCandidateSummary]
    page: int = Field(ge=1)
    page_size: int = Field(ge=1, le=100)
    total: int = Field(ge=0)
    has_next: bool


class EmergingRoleCandidateDetail(EmergingRoleCandidateSummary):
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


__all__ = [
    "EmergingRoleAnalyzeData",
    "EmergingRoleAnalyzeRequest",
    "EmergingRoleAnalyzeResponse",
    "EmergingRoleCandidateDetail",
    "EmergingRoleCandidateSummary",
    "EmergingRoleListResponse",
    "EmergingRoleMember",
    "EmergingRolePage",
    "EmergingRoleSkill",
]