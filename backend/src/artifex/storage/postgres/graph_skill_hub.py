"""图谱技能中心视图的数据读取仓储。

以「已发布岗位 × 最新已发布版本技能」为唯一扫描面，围绕单个技能点输出需求强度、
领域/级别分布、代表岗位、共现技能与证据预览。最新版本口径与全景聚合共用
``panorama.latest_version_subquery``，避免两处统计口径漂移。

共现技能走一次 CTE 自连接 + GROUP BY，并用 HAVING 掐掉长尾，绝不把候选对拉回
Python 做 O(n²) 配对。工作区隔离在每条查询上显式落到谓词里——CTE 里的实体不受
会话级 loader criteria 覆盖，必须自己写死。
"""

from __future__ import annotations

from typing import Any, Literal

from sqlalchemy import Select, case, func, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import aliased

from artifex.models.extraction import Evidence
from artifex.models.job import Job, JobSkillEvidence, JobVersion, JobVersionSkill
from artifex.models.occupation_field import OccupationField
from artifex.models.skill import Skill, SkillAlias
from artifex.storage.postgres.panorama import (
    CURATED_STATUSES,
    latest_version_subquery,
)


RequirementFilter = Literal["any", "required", "preferred"]

# 共现长尾阈值：只出现在一个岗位上的组合没有解释力，直接在 SQL 里掐掉。
MIN_CO_OCCURRENCE = 2


class GraphSkillHubRepository:
    def __init__(self, session: AsyncSession, workspace_id: str) -> None:
        self._session = session
        self._workspace_id = workspace_id

    async def get_skill(self, skill_id: str) -> dict[str, Any] | None:
        row = (
            await self._session.execute(
                select(
                    Skill.skill_id,
                    Skill.name,
                    Skill.normalized_name,
                    Skill.category,
                    Skill.description,
                    Skill.status,
                    Skill.merged_into_skill_id,
                ).where(
                    Skill.workspace_id == self._workspace_id,
                    Skill.skill_id == skill_id,
                )
            )
        ).one_or_none()
        if row is None:
            return None
        return {
            "skill_id": str(row.skill_id),
            "name": str(row.name),
            "normalized_name": str(row.normalized_name),
            "category": str(row.category),
            "description": row.description,
            "status": str(row.status),
            "merged_into_skill_id": row.merged_into_skill_id,
        }

    async def aliases(self, skill_id: str) -> list[str]:
        """技能别名：同义技能在图上散成多点时，前端靠它把节点认回同一个技能。"""
        rows = (
            await self._session.execute(
                select(SkillAlias.alias)
                .where(
                    SkillAlias.workspace_id == self._workspace_id,
                    SkillAlias.skill_id == skill_id,
                )
                .order_by(SkillAlias.alias)
            )
        ).all()
        return [str(row.alias) for row in rows]

    def _scan(
        self,
        *,
        skill_id: str,
        requirement: RequirementFilter,
        field: str | None,
        level: str | None,
    ) -> tuple[Select[Any], Any]:
        """锚定技能的扁平扫描：每个 (岗位, 该技能) 一条；同时交出最新版本别名。"""
        latest = aliased(JobVersion)
        conditions: list[Any] = [
            Job.workspace_id == self._workspace_id,
            latest.workspace_id == self._workspace_id,
            JobVersionSkill.workspace_id == self._workspace_id,
            Job.status.in_(CURATED_STATUSES),
            latest.review_status.in_(CURATED_STATUSES),
            latest.job_version_id == latest_version_subquery(Job, latest),
            JobVersionSkill.skill_id == skill_id,
        ]
        if requirement != "any":
            conditions.append(JobVersionSkill.requirement_type == requirement)
        if field:
            conditions.append(Job.field == field)
        if level:
            conditions.append(Job.level == level)
        query = (
            select(Job, JobVersionSkill)
            .join(latest, latest.job_id == Job.job_id)
            .join(
                JobVersionSkill,
                JobVersionSkill.job_version_id == latest.job_version_id,
            )
            .where(*conditions)
        )
        return query, latest

    async def demand(
        self,
        *,
        skill_id: str,
        requirement: RequirementFilter,
        field: str | None,
        level: str | None,
    ) -> dict[str, Any]:
        """需求强度：岗位数/领域数/必备与加分拆分/平均权重与置信度。"""
        required_job = case(
            (
                JobVersionSkill.requirement_type == "required",
                Job.job_id,
            ),
            else_=None,
        )
        preferred_job = case(
            (
                JobVersionSkill.requirement_type == "preferred",
                Job.job_id,
            ),
            else_=None,
        )
        query, _latest = self._scan(
            skill_id=skill_id,
            requirement=requirement,
            field=field,
            level=level,
        )
        query = query.with_only_columns(
            func.count(func.distinct(Job.job_id)).label("demand_job_count"),
            func.count(func.distinct(Job.field)).label("demand_field_count"),
            func.count(func.distinct(required_job)).label("required_job_count"),
            func.count(func.distinct(preferred_job)).label("preferred_job_count"),
            func.avg(JobVersionSkill.weight).label("avg_weight"),
            func.avg(JobVersionSkill.confidence).label("avg_confidence"),
        )
        row = (await self._session.execute(query)).one()
        return {
            "demand_job_count": int(row.demand_job_count or 0),
            "demand_field_count": int(row.demand_field_count or 0),
            "required_job_count": int(row.required_job_count or 0),
            "preferred_job_count": int(row.preferred_job_count or 0),
            "avg_weight": None if row.avg_weight is None else float(row.avg_weight),
            "avg_confidence": (
                None if row.avg_confidence is None else float(row.avg_confidence)
            ),
        }

    async def counts_by_field(
        self,
        *,
        skill_id: str,
        requirement: RequirementFilter,
        field: str | None,
        level: str | None,
    ) -> list[tuple[str, int]]:
        scan, _latest = self._scan(
            skill_id=skill_id,
            requirement=requirement,
            field=field,
            level=level,
        )
        query = (
            scan
            .with_only_columns(Job.field, func.count(func.distinct(Job.job_id)))
            .group_by(Job.field)
            .order_by(func.count(func.distinct(Job.job_id)).desc(), Job.field)
        )
        rows = (await self._session.execute(query)).all()
        return [(str(code), int(count or 0)) for code, count in rows if code]

    async def counts_by_level(
        self,
        *,
        skill_id: str,
        requirement: RequirementFilter,
        field: str | None,
        level: str | None,
    ) -> list[tuple[str, int]]:
        scan, _latest = self._scan(
            skill_id=skill_id,
            requirement=requirement,
            field=field,
            level=level,
        )
        query = (
            scan
            .with_only_columns(Job.level, func.count(func.distinct(Job.job_id)))
            .group_by(Job.level)
            .order_by(func.count(func.distinct(Job.job_id)).desc(), Job.level)
        )
        rows = (await self._session.execute(query)).all()
        return [(str(value), int(count or 0)) for value, count in rows if value]

    async def jobs(
        self,
        *,
        skill_id: str,
        requirement: RequirementFilter,
        field: str | None,
        level: str | None,
        limit: int,
    ) -> list[dict[str, Any]]:
        """代表岗位：按权重、置信度倒序，证据条数走关联子查询只取计数。"""
        evidence_count = (
            select(func.count())
            .select_from(JobSkillEvidence)
            .where(
                JobSkillEvidence.workspace_id == self._workspace_id,
                JobSkillEvidence.job_version_skill_id
                == JobVersionSkill.job_version_skill_id,
            )
            .correlate(JobVersionSkill)
            .scalar_subquery()
        )
        scan, latest = self._scan(
            skill_id=skill_id,
            requirement=requirement,
            field=field,
            level=level,
        )
        query = (
            scan
            .with_only_columns(
                Job.job_id,
                latest.job_name.label("job_name"),
                Job.field,
                Job.level,
                JobVersionSkill.requirement_type,
                JobVersionSkill.weight,
                JobVersionSkill.confidence,
                evidence_count.label("evidence_count"),
            )
            .order_by(
                JobVersionSkill.weight.desc(),
                JobVersionSkill.confidence.desc(),
                Job.job_id,
            )
            .limit(limit)
        )
        rows = (await self._session.execute(query)).all()
        return [
            {
                "job_id": str(row.job_id),
                "job_name": str(row.job_name),
                "field": row.field,
                "level": row.level,
                "requirement": str(row.requirement_type),
                "weight": float(row.weight),
                "confidence": float(row.confidence),
                "evidence_count": int(row.evidence_count or 0),
            }
            for row in rows
        ]

    def _scope_pairs(self, *, field: str | None, level: str | None) -> Any:
        """过滤范围内去重后的 (岗位, 技能) 对，作为共现自连接的唯一扫描面。"""
        latest = aliased(JobVersion)
        conditions: list[Any] = [
            Job.workspace_id == self._workspace_id,
            latest.workspace_id == self._workspace_id,
            JobVersionSkill.workspace_id == self._workspace_id,
            Job.status.in_(CURATED_STATUSES),
            latest.review_status.in_(CURATED_STATUSES),
            latest.job_version_id == latest_version_subquery(Job, latest),
        ]
        if field:
            conditions.append(Job.field == field)
        if level:
            conditions.append(Job.level == level)
        return (
            select(
                Job.job_id.label("job_id"),
                JobVersionSkill.skill_id.label("skill_id"),
                JobVersionSkill.requirement_type.label("requirement_type"),
            )
            .join(latest, latest.job_id == Job.job_id)
            .join(
                JobVersionSkill,
                JobVersionSkill.job_version_id == latest.job_version_id,
            )
            .where(*conditions)
            .distinct()
            .cte("skill_hub_scope")
        )

    async def total_job_count(self, *, field: str | None, level: str | None) -> int:
        """coverage_rate 的分母：同一过滤范围内的在册岗位总数。"""
        latest = aliased(JobVersion)
        conditions: list[Any] = [
            Job.workspace_id == self._workspace_id,
            latest.workspace_id == self._workspace_id,
            Job.status.in_(CURATED_STATUSES),
            latest.review_status.in_(CURATED_STATUSES),
            latest.job_version_id == latest_version_subquery(Job, latest),
        ]
        if field:
            conditions.append(Job.field == field)
        if level:
            conditions.append(Job.level == level)
        query = (
            select(func.count(func.distinct(Job.job_id)))
            .select_from(Job)
            .join(latest, latest.job_id == Job.job_id)
            .where(*conditions)
        )
        return int((await self._session.execute(query)).scalar() or 0)

    def co_occurrence_query(
        self,
        *,
        skill_id: str,
        requirement: RequirementFilter,
        field: str | None,
        level: str | None,
        limit: int,
    ) -> Select[Any]:
        """共现技能查询（同步构造，供编译测试断言 SQL 形态）。

        一次自连接：``scope × anchor`` 取出与锚定技能同岗位的其他技能，再挂上
        每个技能自身的岗位数用于算 Jaccard / Lift。HAVING 掐掉只共现一次的长尾。
        """
        scope = self._scope_pairs(field=field, level=level)
        anchor_conditions: list[Any] = [scope.c.skill_id == skill_id]
        if requirement != "any":
            anchor_conditions.append(scope.c.requirement_type == requirement)
        anchor = (
            select(scope.c.job_id)
            .where(*anchor_conditions)
            .distinct()
            .cte("skill_hub_anchor")
        )
        totals = (
            select(
                scope.c.skill_id.label("skill_id"),
                func.count(func.distinct(scope.c.job_id)).label("job_count"),
            )
            .group_by(scope.c.skill_id)
            .cte("skill_hub_totals")
        )
        co_occurrence = func.count(func.distinct(scope.c.job_id))
        return (
            select(
                scope.c.skill_id.label("skill_id"),
                Skill.name.label("name"),
                Skill.category.label("category"),
                co_occurrence.label("co_occurrence_count"),
                totals.c.job_count.label("skill_job_count"),
            )
            .select_from(scope)
            .join(anchor, anchor.c.job_id == scope.c.job_id)
            .join(totals, totals.c.skill_id == scope.c.skill_id)
            .join(Skill, Skill.skill_id == scope.c.skill_id)
            .where(
                scope.c.skill_id != skill_id,
                Skill.workspace_id == self._workspace_id,
                Skill.status.in_(CURATED_STATUSES),
            )
            .group_by(
                scope.c.skill_id,
                Skill.name,
                Skill.category,
                totals.c.job_count,
            )
            .having(co_occurrence >= MIN_CO_OCCURRENCE)
            .order_by(co_occurrence.desc(), Skill.name)
            .limit(limit)
        )

    async def co_occurring_skills(
        self,
        *,
        skill_id: str,
        requirement: RequirementFilter,
        field: str | None,
        level: str | None,
        limit: int,
    ) -> list[dict[str, Any]]:
        rows = (
            await self._session.execute(
                self.co_occurrence_query(
                    skill_id=skill_id,
                    requirement=requirement,
                    field=field,
                    level=level,
                    limit=limit,
                )
            )
        ).all()
        return [
            {
                "skill_id": str(row.skill_id),
                "name": str(row.name),
                "category": str(row.category),
                "co_occurrence_count": int(row.co_occurrence_count or 0),
                "skill_job_count": int(row.skill_job_count or 0),
            }
            for row in rows
        ]

    async def evidence_preview(
        self,
        *,
        skill_id: str,
        requirement: RequirementFilter,
        field: str | None,
        level: str | None,
        limit: int,
    ) -> list[dict[str, Any]]:
        """证据预览：只出 text_span 短片段，source_text 原文不出接口。"""
        scan, latest = self._scan(
            skill_id=skill_id,
            requirement=requirement,
            field=field,
            level=level,
        )
        query = (
            scan
            .join(
                JobSkillEvidence,
                JobSkillEvidence.job_version_skill_id
                == JobVersionSkill.job_version_skill_id,
            )
            .join(Evidence, Evidence.evidence_id == JobSkillEvidence.evidence_id)
            .with_only_columns(
                Evidence.evidence_id,
                Evidence.text_span,
                Evidence.confidence,
                Job.job_id,
                latest.job_name.label("job_name"),
            )
            .where(
                JobSkillEvidence.workspace_id == self._workspace_id,
                Evidence.workspace_id == self._workspace_id,
            )
            .order_by(Evidence.confidence.desc(), Evidence.evidence_id)
            .limit(limit)
        )
        rows = (await self._session.execute(query)).all()
        return [
            {
                "evidence_id": str(row.evidence_id),
                "job_id": str(row.job_id),
                "job_name": str(row.job_name),
                "text_span": str(row.text_span),
                "confidence": float(row.confidence),
            }
            for row in rows
        ]

    async def field_names(self, codes: list[str]) -> dict[str, str]:
        wanted = sorted({code for code in codes if code})
        if not wanted:
            return {}
        rows = (
            await self._session.execute(
                select(
                    OccupationField.code,
                    OccupationField.display_name,
                ).where(
                    OccupationField.workspace_id == self._workspace_id,
                    OccupationField.code.in_(wanted),
                )
            )
        ).all()
        return {str(code): str(name) for code, name in rows if name}


__all__ = [
    "MIN_CO_OCCURRENCE",
    "GraphSkillHubRepository",
    "RequirementFilter",
]
