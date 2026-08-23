"""新一代信息技术岗位全景图谱 API 的响应模型。

只读聚合视图，把「岗位 × 技能点」的已发布关系按 领域(行业)/技术栈(技能分类)/岗位级别 三个
维度展开。与静态 OpenAPI 契约 ``contracts/api/openapi.yaml`` 中 ``panorama`` 标签的接口对齐。
"""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field

from artifex.api.schemas.data_source import ApiMeta


class PanoramaFieldCount(BaseModel):
    """按领域(行业)聚合的岗位分布。"""

    field: str
    name: str
    job_count: int = Field(ge=0)


class PanoramaLevelCount(BaseModel):
    """按岗位级别聚合的岗位分布。"""

    level: str
    job_count: int = Field(ge=0)


class PanoramaCategoryCount(BaseModel):
    """按技术栈(技能分类)聚合的岗位分布。"""

    category: str
    name: str
    job_count: int = Field(ge=0)


class PanoramaTopSkill(BaseModel):
    """热度最高的技能点（按需求岗位数排序）。"""

    skill_id: str
    name: str
    category: str
    demand_jobs: int = Field(ge=0)
    avg_weight: float = Field(ge=0, le=1)


class PanoramaOverviewData(BaseModel):
    total_jobs: int = Field(ge=0)
    total_skills: int = Field(ge=0)
    total_fields: int = Field(ge=0)
    total_levels: int = Field(ge=0)
    by_field: list[PanoramaFieldCount]
    by_level: list[PanoramaLevelCount]
    by_category: list[PanoramaCategoryCount]
    top_skills: list[PanoramaTopSkill]


class PanoramaOverviewResponse(BaseModel):
    success: Literal[True]
    data: PanoramaOverviewData
    error: None
    meta: ApiMeta


class PanoramaJobSkill(BaseModel):
    """单个岗位的技能点缩略。"""

    skill_id: str
    name: str
    weight: float = Field(ge=0, le=1)
    required: bool


class PanoramaJobItem(BaseModel):
    """按维度过滤后的一条岗位记录（已划到技能点级别）。"""

    job_id: str
    name: str
    field: str
    field_name: str
    level: str
    skill_count: int = Field(ge=0)
    top_skills: list[PanoramaJobSkill]


class PanoramaJobListData(BaseModel):
    items: list[PanoramaJobItem]
    page: int = Field(ge=1)
    page_size: int = Field(ge=1, le=100)
    total: int = Field(ge=0)
    has_next: bool


class PanoramaJobListResponse(BaseModel):
    success: Literal[True]
    data: PanoramaJobListData
    error: None
    meta: ApiMeta


class PanoramaSkillJob(BaseModel):
    """请求该技能点的岗位引用。"""

    job_id: str
    name: str
    level: str
    weight: float = Field(ge=0, le=1)
    required: bool


class PanoramaSkillItem(BaseModel):
    """技能点需求聚合：跨岗位/领域的覆盖与平均权重。"""

    skill_id: str
    name: str
    category: str
    demand_jobs: int = Field(ge=0)
    demand_fields: int = Field(ge=0)
    avg_weight: float = Field(ge=0, le=1)
    top_jobs: list[PanoramaSkillJob]


class PanoramaSkillListData(BaseModel):
    items: list[PanoramaSkillItem]
    page: int = Field(ge=1)
    page_size: int = Field(ge=1, le=100)
    total: int = Field(ge=0)
    has_next: bool


class PanoramaSkillListResponse(BaseModel):
    success: Literal[True]
    data: PanoramaSkillListData
    error: None
    meta: ApiMeta


__all__ = [
    "PanoramaCategoryCount",
    "PanoramaFieldCount",
    "PanoramaJobItem",
    "PanoramaJobListData",
    "PanoramaJobListResponse",
    "PanoramaJobSkill",
    "PanoramaLevelCount",
    "PanoramaOverviewData",
    "PanoramaOverviewResponse",
    "PanoramaSkillItem",
    "PanoramaSkillJob",
    "PanoramaSkillListData",
    "PanoramaSkillListResponse",
    "PanoramaTopSkill",
]