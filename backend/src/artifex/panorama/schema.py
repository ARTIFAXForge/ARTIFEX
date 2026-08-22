"""岗位全景图谱的领域对象与纯聚合构建函数。

从仓储读出的「岗位 × 技能点」扁平扫描行(``ScanRow``)出发，纯函数聚合出
总览 / 岗位列表 / 技能点需求三类只读视图。与数据库解耦，便于单元测试。
"""

from __future__ import annotations

from dataclasses import dataclass
from statistics import mean


@dataclass(frozen=True, slots=True)
class ScanRow:
    """一个已发布岗位与其一个技能点的关联（含维度信息）。"""

    job_id: str
    job_name: str
    level: str
    field: str
    skill_id: str
    skill_name: str
    category: str
    weight: float
    is_required: bool


@dataclass(frozen=True, slots=True)
class FieldCount:
    field: str
    name: str
    job_count: int


@dataclass(frozen=True, slots=True)
class LevelCount:
    level: str
    job_count: int


@dataclass(frozen=True, slots=True)
class CategoryCount:
    category: str
    name: str
    job_count: int


@dataclass(frozen=True, slots=True)
class TopSkill:
    skill_id: str
    name: str
    category: str
    demand_jobs: int
    avg_weight: float


@dataclass(frozen=True, slots=True)
class OverviewView:
    total_jobs: int
    total_skills: int
    total_fields: int
    total_levels: int
    by_field: tuple[FieldCount, ...]
    by_level: tuple[LevelCount, ...]
    by_category: tuple[CategoryCount, ...]
    top_skills: tuple[TopSkill, ...]


@dataclass(frozen=True, slots=True)
class JobSkillView:
    skill_id: str
    name: str
    weight: float
    required: bool


@dataclass(frozen=True, slots=True)
class JobView:
    job_id: str
    name: str
    field: str
    field_name: str
    level: str
    skill_count: int
    top_skills: tuple[JobSkillView, ...]


@dataclass(frozen=True, slots=True)
class SkillJobView:
    job_id: str
    name: str
    level: str
    weight: float
    required: bool


@dataclass(frozen=True, slots=True)
class SkillView:
    skill_id: str
    name: str
    category: str
    demand_jobs: int
    demand_fields: int
    avg_weight: float
    top_jobs: tuple[SkillJobView, ...]


@dataclass(frozen=True, slots=True)
class PageView:
    items: tuple[object, ...]
    page: int
    page_size: int
    total: int
    has_next: bool


@dataclass
class _ScanGroup:
    jobs: set[str]
    fields: set[str]
    rows: list[ScanRow]
    name: str
    category: str


def _skill_stats(rows: list[ScanRow]) -> dict[str, _ScanGroup]:
    """按技能聚合出 (职位集合, 领域集合, 该技能的行)。"""
    by_skill: dict[str, _ScanGroup] = {}
    for row in rows:
        bucket = by_skill.setdefault(
            row.skill_id,
            _ScanGroup(jobs=set(), fields=set(), rows=[], name=row.skill_name,
                      category=row.category),
        )
        bucket.jobs.add(row.job_id)
        bucket.fields.add(row.field)
        bucket.rows.append(row)
    return by_skill


def build_overview(
    *,
    rows: list[ScanRow],
    field_counts: dict[str, int],
    level_counts: dict[str, int],
    field_names: dict[str, str],
    category_names: dict[str, str],
    top_n: int = 10,
) -> OverviewView:
    """构造总览视图：领域/级别/技术栈分布 + 热度最高技能点。"""
    total_jobs = sum(field_counts.values()) or len({row.job_id for row in rows})
    distinct_skills = {row.skill_id for row in rows}
    total_fields = len(field_counts) or len({row.field for row in rows})
    total_levels = len(level_counts)

    by_field = tuple(
        FieldCount(field=code, name=field_names.get(code, code), job_count=count)
        for code, count in sorted(field_counts.items(), key=lambda kv: -kv[1])
    )
    by_level = tuple(
        LevelCount(level=level, job_count=count)
        for level, count in sorted(level_counts.items(), key=lambda kv: -kv[1])
    )

    category_jobs: dict[str, set[str]] = {}
    for row in rows:
        category_jobs.setdefault(row.category, set()).add(row.job_id)
    by_category = tuple(
        CategoryCount(
            category=code,
            name=category_names.get(code, code),
            job_count=len(jobs),
        )
        for code, jobs in sorted(
            category_jobs.items(), key=lambda kv: -len(kv[1])
        )
    )

    by_skill = _skill_stats(rows)
    top_skills = tuple(
        TopSkill(
            skill_id=skill_id,
            name=bucket.name,
            category=bucket.category,
            demand_jobs=len(bucket.jobs),
            avg_weight=round(mean(row.weight for row in bucket.rows), 4),
        )
        for skill_id, bucket in sorted(
            by_skill.items(),
            key=lambda kv: (-len(kv[1].jobs), -_avg(kv[1].rows), kv[0]),
        )[:top_n]
    )

    return OverviewView(
        total_jobs=total_jobs,
        total_skills=len(distinct_skills),
        total_fields=total_fields,
        total_levels=total_levels,
        by_field=by_field,
        by_level=by_level,
        by_category=by_category,
        top_skills=top_skills,
    )


def build_job_items(
    *,
    rows: list[ScanRow],
    field_names: dict[str, str],
    page: int,
    page_size: int,
    max_skills: int = 12,
) -> PageView:
    """岗位列表视图：按岗位聚合技能点（取权重大者）。"""
    by_job: dict[str, dict[str, object]] = {}
    for row in rows:
        bucket = by_job.setdefault(
            row.job_id,
            {
                "name": row.job_name,
                "level": row.level,
                "field": row.field,
                "skills": [],
            },
        )
        bucket["skills"].append(row)

    items: list[JobView] = []
    for job_id, bucket in by_job.items():
        skill_rows: list[ScanRow] = bucket["skills"]
        top = sorted(
            skill_rows,
            key=lambda r: (r.is_required, r.weight),
            reverse=True,
        )[:max_skills]
        items.append(
            JobView(
                job_id=job_id,
                name=bucket["name"],
                field=bucket["field"],
                field_name=field_names.get(bucket["field"], bucket["field"]),
                level=bucket["level"],
                skill_count=len({s.skill_id for s in skill_rows}),
                top_skills=tuple(
                    JobSkillView(
                        skill_id=s.skill_id,
                        name=s.skill_name,
                        weight=round(s.weight, 4),
                        required=s.is_required,
                    )
                    for s in top
                ),
            )
        )
    items.sort(key=lambda item: (item.name, item.job_id))
    total = len(items)
    start = (page - 1) * page_size
    return PageView(
        items=tuple(items[start : start + page_size]),
        page=page,
        page_size=page_size,
        total=total,
        has_next=start + page_size < total,
    )


def build_skill_items(
    *,
    rows: list[ScanRow],
    min_demand: int,
    page: int,
    page_size: int,
    max_jobs: int = 8,
) -> PageView:
    """技能点需求视图：跨岗位/领域的覆盖与平均权重，及代表岗位。"""
    by_skill = _skill_stats(rows)
    items: list[SkillView] = []
    for skill_id, bucket in by_skill.items():
        demand = len(bucket.jobs)
        if demand < min_demand:
            continue
        top = sorted(
            bucket.rows,
            key=lambda r: (r.is_required, r.weight),
            reverse=True,
        )[:max_jobs]
        items.append(
            SkillView(
                skill_id=skill_id,
                name=bucket.name,
                category=bucket.category,
                demand_jobs=demand,
                demand_fields=len(bucket.fields),
                avg_weight=round(_avg(bucket.rows), 4),
                top_jobs=tuple(
                    SkillJobView(
                        job_id=r.job_id,
                        name=r.job_name,
                        level=r.level,
                        weight=round(r.weight, 4),
                        required=r.is_required,
                    )
                    for r in top
                ),
            )
        )
    items.sort(key=lambda item: (-item.demand_jobs, -item.avg_weight, item.skill_id))
    total = len(items)
    start = (page - 1) * page_size
    return PageView(
        items=tuple(items[start : start + page_size]),
        page=page,
        page_size=page_size,
        total=total,
        has_next=start + page_size < total,
    )


def _avg(rows: list[ScanRow]) -> float:
    return mean(row.weight for row in rows)


__all__ = [
    "CategoryCount",
    "FieldCount",
    "JobSkillView",
    "JobView",
    "LevelCount",
    "OverviewView",
    "PageView",
    "ScanRow",
    "SkillJobView",
    "SkillView",
    "TopSkill",
    "build_job_items",
    "build_overview",
    "build_skill_items",
]