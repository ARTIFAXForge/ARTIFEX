"""岗位全景图谱的服务编排。

读取已发布岗位 × 技能点的扁平扫描，调用纯聚合函数(``panorama.schema``)生成
总览/岗位列表/技能点需求三类只读视图。只读，不做写操作；工作区隔离已由仓储借会话施加。

口径约定：全景图谱基于「有至少一个已发布技能点的已发布岗位」做能力分解，岗位数 = 扫描行中
去重岗位数。总览的领域/级别分布从同一次扫描派生，保证与总岗位数口径一致，避免重复重型查询。
"""

from __future__ import annotations

from artifex.models.enums import SkillCategory, get_skill_category_display_name
from artifex.panorama.schema import (
    OverviewView,
    PageView,
    ScanRow,
    build_job_items,
    build_overview,
    build_skill_items,
)
from artifex.storage.postgres.panorama import PanoramaRepository

# 技术栈(技能分类)的稳定中文展示名，复用工库映射，避免前段重复翻译。
_CATEGORY_NAMES = {
    category.value: get_skill_category_display_name(category)
    for category in SkillCategory
}


def _distinct_job_counts(rows: list[ScanRow]) -> tuple[dict[str, int], dict[str, int]]:
    """按领域/级别统计去重岗位数（与 scan 同一次扫描，口径一致）。"""
    field_jobs: dict[str, set[str]] = {}
    level_jobs: dict[str, set[str]] = {}
    for row in rows:
        field_jobs.setdefault(row.field, set()).add(row.job_id)
        level_jobs.setdefault(row.level, set()).add(row.job_id)
    return (
        {code: len(jobs) for code, jobs in field_jobs.items()},
        {code: len(jobs) for code, jobs in level_jobs.items()},
    )


class PanoramaService:
    def __init__(self, repository: PanoramaRepository) -> None:
        self._repository = repository

    async def overview(
        self,
        *,
        field: str | None = None,
        level: str | None = None,
        category: str | None = None,
        top_n: int = 10,
    ) -> OverviewView:
        rows = await self._repository.scan(field=field, level=level, category=category)
        field_counts, level_counts = _distinct_job_counts(rows)
        field_names = await self._repository.field_names()
        return build_overview(
            rows=rows,
            field_counts=field_counts,
            level_counts=level_counts,
            field_names=field_names,
            category_names=_CATEGORY_NAMES,
            top_n=top_n,
        )

    async def jobs(
        self,
        *,
        field: str | None = None,
        level: str | None = None,
        category: str | None = None,
        page: int,
        page_size: int,
    ) -> PageView:
        rows = await self._repository.scan(field=field, level=level, category=category)
        field_names = await self._repository.field_names()
        return build_job_items(
            rows=rows,
            field_names=field_names,
            page=page,
            page_size=page_size,
        )

    async def skills(
        self,
        *,
        field: str | None = None,
        level: str | None = None,
        category: str | None = None,
        min_demand: int,
        page: int,
        page_size: int,
    ) -> PageView:
        rows = await self._repository.scan(field=field, level=level, category=category)
        return build_skill_items(
            rows=rows,
            min_demand=min_demand,
            page=page,
            page_size=page_size,
        )


__all__ = ["PanoramaService"]