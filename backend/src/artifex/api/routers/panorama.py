"""新一代信息技术岗位全景图谱 API 路由。

只读聚合视图，把已发布岗位的能力细化到技能点，并按 领域(行业)/技术栈(技能分类)/岗位级别
三个维度展开查询。静态契约 ``contracts/api/openapi.yaml`` 中 ``panorama`` 标签的接口。
"""

from __future__ import annotations

from dishka.integrations.fastapi import FromDishka
from fastapi import APIRouter, Query

from artifex.api.access import AccessControlledRoute, require_workspace
from artifex.api.responses import api_success
from artifex.api.schemas.common import BoundedQueryCode
from artifex.api.schemas.panorama import (
    PanoramaCategoryCount,
    PanoramaFieldCount,
    PanoramaJobItem,
    PanoramaJobListData,
    PanoramaJobListResponse,
    PanoramaJobSkill,
    PanoramaLevelCount,
    PanoramaOverviewData,
    PanoramaOverviewResponse,
    PanoramaSkillItem,
    PanoramaSkillJob,
    PanoramaSkillListData,
    PanoramaSkillListResponse,
    PanoramaTopSkill,
)
from artifex.identity.permissions import Permission
from artifex.panorama.schema import JobView, OverviewView, PageView, SkillView
from artifex.panorama.service import PanoramaService

router = APIRouter(
    prefix="/panorama",
    tags=["panorama"],
    route_class=AccessControlledRoute,
)


@router.get(
    "/overview",
    operation_id="getPanoramaOverview",
    response_model=PanoramaOverviewResponse,
)
@require_workspace(Permission.CATALOG_READ)
async def get_panorama_overview(
    service: FromDishka[PanoramaService],
    field: BoundedQueryCode | None = Query(default=None),
    level: BoundedQueryCode | None = Query(default=None),
    category: BoundedQueryCode | None = Query(default=None),
    top_n: int = Query(default=10, ge=1, le=50),
) -> dict[str, object]:
    """全景总览：领域/级别/技术栈分布 + 热度最高技能点。"""
    view: OverviewView = await service.overview(
        field=field, level=level, category=category, top_n=top_n
    )
    data = PanoramaOverviewData(
        total_jobs=view.total_jobs,
        total_skills=view.total_skills,
        total_fields=view.total_fields,
        total_levels=view.total_levels,
        by_field=[
            PanoramaFieldCount(field=item.field, name=item.name, job_count=item.job_count)
            for item in view.by_field
        ],
        by_level=[
            PanoramaLevelCount(level=item.level, job_count=item.job_count)
            for item in view.by_level
        ],
        by_category=[
            PanoramaCategoryCount(category=item.category, name=item.name, job_count=item.job_count)
            for item in view.by_category
        ],
        top_skills=[
            PanoramaTopSkill(
                skill_id=item.skill_id,
                name=item.name,
                category=item.category,
                demand_jobs=item.demand_jobs,
                avg_weight=item.avg_weight,
            )
            for item in view.top_skills
        ],
    )
    return api_success(data.model_dump(mode="json"))


@router.get(
    "/jobs",
    operation_id="listPanoramaJobs",
    response_model=PanoramaJobListResponse,
)
@require_workspace(Permission.CATALOG_READ)
async def list_panorama_jobs(
    service: FromDishka[PanoramaService],
    field: BoundedQueryCode | None = Query(default=None),
    level: BoundedQueryCode | None = Query(default=None),
    category: BoundedQueryCode | None = Query(default=None),
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=20, ge=1, le=100),
) -> dict[str, object]:
    """岗位列表：按岗位聚合技能点，支持领域/级别/技术栈过滤与分页。"""
    view: PageView = await service.jobs(
        field=field, level=level, category=category, page=page, page_size=page_size
    )
    items: list[PanoramaJobItem] = []
    for item in view.items:
        job: JobView = item  # type: ignore[assignment]
        items.append(
            PanoramaJobItem(
                job_id=job.job_id,
                name=job.name,
                field=job.field,
                field_name=job.field_name,
                level=job.level,
                skill_count=job.skill_count,
                top_skills=[
                    PanoramaJobSkill(
                        skill_id=s.skill_id,
                        name=s.name,
                        weight=s.weight,
                        required=s.required,
                    )
                    for s in job.top_skills
                ],
            )
        )
    data = PanoramaJobListData(
        items=items,
        page=view.page,
        page_size=view.page_size,
        total=view.total,
        has_next=view.has_next,
    )
    return api_success(data.model_dump(mode="json"))


@router.get(
    "/skills",
    operation_id="listPanoramaSkills",
    response_model=PanoramaSkillListResponse,
)
@require_workspace(Permission.CATALOG_READ)
async def list_panorama_skills(
    service: FromDishka[PanoramaService],
    field: BoundedQueryCode | None = Query(default=None),
    level: BoundedQueryCode | None = Query(default=None),
    category: BoundedQueryCode | None = Query(default=None),
    min_demand: int = Query(default=1, ge=1),
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=20, ge=1, le=100),
) -> dict[str, object]:
    """技能点需求聚合：跨岗位/领域覆盖、平均权重与代表岗位。"""
    view: PageView = await service.skills(
        field=field,
        level=level,
        category=category,
        min_demand=min_demand,
        page=page,
        page_size=page_size,
    )
    items: list[PanoramaSkillItem] = []
    for item in view.items:
        skill: SkillView = item  # type: ignore[assignment]
        items.append(
            PanoramaSkillItem(
                skill_id=skill.skill_id,
                name=skill.name,
                category=skill.category,
                demand_jobs=skill.demand_jobs,
                demand_fields=skill.demand_fields,
                avg_weight=skill.avg_weight,
                top_jobs=[
                    PanoramaSkillJob(
                        job_id=ref.job_id,
                        name=ref.name,
                        level=ref.level,
                        weight=ref.weight,
                        required=ref.required,
                    )
                    for ref in skill.top_jobs
                ],
            )
        )
    data = PanoramaSkillListData(
        items=items,
        page=view.page,
        page_size=view.page_size,
        total=view.total,
        has_next=view.has_next,
    )
    return api_success(data.model_dump(mode="json"))


__all__ = [
    "get_panorama_overview",
    "list_panorama_jobs",
    "list_panorama_skills",
    "router",
]
