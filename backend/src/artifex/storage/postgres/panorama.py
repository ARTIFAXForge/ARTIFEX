"""岗位全景图谱的数据读取仓储。

从「已发布岗位 × 已发布版本技能」做扁平扫描，输出纯聚合所需的行与分布计数。
工作区隔离由会话级 Workspace 作用域自动施加；只读，事务由请求作用域提交。
"""

from __future__ import annotations

from typing import Any

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import aliased

from artifex.models.enums import RequirementType, ReviewStatus
from artifex.models.job import Job, JobVersion, JobVersionSkill
from artifex.models.occupation_field import OccupationField
from artifex.models.skill import Skill
from artifex.panorama.schema import ScanRow

CURATED_STATUSES = (
    ReviewStatus.PUBLISHED.value,
    ReviewStatus.APPROVED.value,
)


def latest_version_subquery(job_ref: Any, latest: Any) -> Any:
    """某岗位的已发布最高版本 id 子查询（仅关联父表，避免自动关联外层 FROM）。

    图谱技能中心（``storage/postgres/graph_skill_hub.py``）与全景聚合共用同一份
    「最新已发布版本」口径，避免两处各写一遍导致统计口径漂移。
    """
    return (
        select(latest.job_version_id)
        .where(
            latest.job_id == job_ref.job_id,
            latest.review_status.in_(CURATED_STATUSES),
        )
        .order_by(latest.version.desc())
        .limit(1)
        .correlate(job_ref)
        .scalar_subquery()
    )


class PanoramaRepository:
    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    def _latest_version_subquery(self, job_ref: Any, latest: Any) -> Any:
        return latest_version_subquery(job_ref, latest)

    def _scan_query(
        self,
        *,
        field: str | None,
        level: str | None,
        category: str | None,
    ) -> Any:
        latest = aliased(JobVersion)
        conditions: list[Any] = [
            Job.status.in_(CURATED_STATUSES),
            latest.review_status.in_(CURATED_STATUSES),
            Skill.status.in_(CURATED_STATUSES),
            latest.job_version_id == self._latest_version_subquery(Job, latest),
        ]
        if field:
            conditions.append(Job.field == field)
        if level:
            conditions.append(Job.level == level)
        if category:
            conditions.append(Skill.category == category)
        query = (
            select(Job, JobVersionSkill, Skill)
            .join(latest, latest.job_id == Job.job_id)
            .join(JobVersionSkill, JobVersionSkill.job_version_id == latest.job_version_id)
            .join(Skill, Skill.skill_id == JobVersionSkill.skill_id)
            .where(*conditions)
        )
        # 一并交出最新版本别名，调用方才能选出可读的 job_name（而不是 slug）
        return query, latest

    async def scan(
        self,
        *,
        field: str | None = None,
        level: str | None = None,
        category: str | None = None,
        max_rows: int | None = None,
    ) -> list[ScanRow]:
        """扁平扫描：每个 (岗位, 技能点) 一条，用于聚合视图。"""
        query, latest = self._scan_query(
            field=field,
            level=level,
            category=category,
        )
        query = query.with_only_columns(
            Job.job_id.label("job_id"),
            latest.job_name.label("job_name"),
            Job.level.label("job_level"),
            Job.field.label("job_field"),
            Skill.skill_id.label("skill_id"),
            Skill.name.label("skill_name"),
            Skill.category.label("skill_category"),
            JobVersionSkill.weight.label("skill_weight"),
            JobVersionSkill.requirement_type.label("requirement_type"),
        )
        query = query.order_by(Job.normalized_name, Skill.normalized_name)
        if max_rows is not None:
            query = query.limit(max_rows)
        result = await self._session.execute(query)
        rows: list[ScanRow] = []
        for row in result.all():
            rows.append(
                ScanRow(
                    job_id=row.job_id,
                    job_name=row.job_name,
                    level=row.job_level,
                    field=row.job_field,
                    skill_id=row.skill_id,
                    skill_name=row.skill_name,
                    category=row.skill_category,
                    weight=float(row.skill_weight),
                    is_required=(
                        row.requirement_type == RequirementType.REQUIRED.value
                    ),
                )
            )
        return rows

    def _field_counts_query(self, *, field: str | None, level: str | None,
                            category: str | None) -> Any:
        """按领域(行业)聚合岗位数的查询（同步构造，供编译测试复用）。"""
        query, _latest = self._scan_query(field=field, level=level, category=category)
        return (
            query.with_only_columns(
                Job.field, func.count(func.distinct(Job.job_id))
            )
            .group_by(Job.field)
            .order_by(func.count(func.distinct(Job.job_id)).desc())
        )

    def _level_counts_query(self, *, field: str | None, level: str | None,
                            category: str | None) -> Any:
        """按岗位级别聚合岗位数的查询（同步构造，供编译测试复用）。"""
        query, _latest = self._scan_query(field=field, level=level, category=category)
        return query.with_only_columns(
            Job.level, func.count(func.distinct(Job.job_id))
        ).group_by(Job.level)

    async def field_names(self) -> dict[str, str]:
        """已发布领域的 code -> display_name。"""
        result = await self._session.execute(
            select(OccupationField.code, OccupationField.display_name).where(
                OccupationField.status.in_(CURATED_STATUSES)
            )
        )
        return {code: name for code, name in result.all()}


__all__ = ["CURATED_STATUSES", "PanoramaRepository", "latest_version_subquery"]
