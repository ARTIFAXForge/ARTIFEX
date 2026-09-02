"""岗位全景图谱的聚合算法、视图构建与服务编排单测。

纯聚合函数(``panorama.schema``)直接用构造的 ``ScanRow`` 数据测；服务编排用假仓储驱动。
"""

from __future__ import annotations

import asyncio
from unittest.mock import AsyncMock, MagicMock

import pytest

from artifex.core.query_limits import MAX_QUERY_CODE_CHARS, QueryInputValidationError
from artifex.panorama.schema import (
    ScanRow,
    build_job_items,
    build_overview,
    build_skill_items,
)
from artifex.panorama.service import PanoramaService


def _row(
    *,
    job_id: str,
    job_name: str,
    level: str = "senior",
    field: str = "IT",
    skill_id: str,
    skill_name: str | None = None,
    category: str = "software_development",
    weight: float = 0.5,
    is_required: bool = False,
) -> ScanRow:
    return ScanRow(
        job_id=job_id,
        job_name=job_name,
        level=level,
        field=field,
        skill_id=skill_id,
        skill_name=skill_name or skill_id,
        category=category,
        weight=weight,
        is_required=is_required,
    )


def _sample_rows() -> list[ScanRow]:
    return [
        _row(job_id="j1", job_name="后端", skill_id="s_py", skill_name="Python",
             weight=0.9, is_required=True),
        _row(job_id="j1", job_name="后端", skill_id="s_sql", skill_name="SQL",
             weight=0.6),
        _row(job_id="j2", job_name="前端", level="intermediate", field="IT",
             skill_id="s_js", skill_name="JavaScript", weight=0.8, is_required=True),
        _row(job_id="j2", job_name="前端", level="intermediate", field="IT",
             skill_id="s_sql", skill_name="SQL", weight=0.4),
        _row(job_id="j3", job_name="数据", level="expert", field="AI",
             skill_id="s_py", skill_name="Python", weight=0.85, is_required=True,
             category="data_ai"),
    ]


def test_overview_aggregates_dimensions_and_top_skills() -> None:
    rows = _sample_rows()
    view = build_overview(
        rows=rows,
        field_counts={"IT": 2, "AI": 1},
        level_counts={"senior": 1, "intermediate": 1, "expert": 1},
        field_names={"IT": "信息技术", "AI": "人工智能"},
        category_names={"data_ai": "数据/AI"},
    )
    assert view.total_jobs == 3
    assert view.total_skills == 3  # py, sql, js
    assert view.total_fields == 2
    assert view.total_levels == 3
    assert {item.field for item in view.by_field} == {"IT", "AI"}
    assert view.by_field[0].field == "IT"
    # top_skills 按需求岗位数降序：py(2) 优先于 js/sql(1)
    assert view.top_skills[0].skill_id == "s_py"
    assert view.top_skills[0].demand_jobs == 2
    # 按技能分类聚合的岗位分布
    cats = {item.category: item.job_count for item in view.by_category}
    assert cats["software_development"] == 2  # j1,j2
    assert cats["data_ai"] == 1  # j3


def test_overview_empty_input_is_safe() -> None:
    view = build_overview(
        rows=[],
        field_counts={},
        level_counts={},
        field_names={},
        category_names={},
    )
    assert view.total_jobs == 0
    assert view.by_field == ()
    assert view.by_level == ()
    assert view.by_category == ()
    assert view.top_skills == ()


def test_overview_derives_job_count_from_rows_when_counts_empty() -> None:
    """回归(A2)：field_counts 为空但有扫描行时，total_jobs 回退到去重岗位数。"""
    rows = _sample_rows()
    view = build_overview(
        rows=rows,
        field_counts={},
        level_counts={},
        field_names={},
        category_names={"software_development": "软件研发", "data_ai": "数据/AI"},
    )
    assert view.total_jobs == 3  # j1,j2,j3
    assert view.total_fields == 2  # IT, AI
    assert view.total_skills == 3


def test_job_items_group_by_job_and_paginate() -> None:
    rows = _sample_rows()
    page = build_job_items(rows=rows, field_names={"IT": "信息技术"}, page=1, page_size=10)
    assert page.total == 3
    assert page.has_next is False
    by_id = {item.job_id: item for item in page.items}
    j1 = by_id["j1"]
    assert j1.field_name == "信息技术"
    assert j1.skill_count == 2
    # top_skills 必选优先、权重降序：Python(required,0.9) 在 SQL 之前
    assert j1.top_skills[0].skill_id == "s_py"
    assert j1.top_skills[0].required is True

    page2 = build_job_items(rows=rows, field_names={}, page=1, page_size=2)
    assert len(page2.items) == 2
    assert page2.has_next is True


def test_skill_items_aggregate_across_fields_and_filter_by_demand() -> None:
    rows = _sample_rows()
    page = build_skill_items(rows=rows, min_demand=1, page=1, page_size=10)
    by_id = {item.skill_id: item for item in page.items}
    py = by_id["s_py"]
    assert py.demand_jobs == 2  # j1, j3
    assert py.demand_fields == 2  # IT, AI
    # top_jobs 必选优先
    assert py.top_jobs[0].job_id in {"j1", "j3"}

    # 过滤掉只需求 1 的：py(2) 与 sql(2) 保留，js(1) 被过滤
    page_min2 = build_skill_items(rows=rows, min_demand=2, page=1, page_size=10)
    assert {item.skill_id for item in page_min2.items} == {"s_py", "s_sql"}


class _FakeRepo:
    def __init__(self, rows: list[ScanRow]) -> None:
        self.rows = rows

    async def scan(self, **kwargs) -> list[ScanRow]:
        return self.rows

    async def field_names(self) -> dict[str, str]:
        return {"IT": "信息技术", "AI": "人工智能"}


def test_service_overview_orchestrates_repository() -> None:
    service = PanoramaService(_FakeRepo(_sample_rows()))
    view = asyncio.run(service.overview())
    assert view.total_jobs == 3
    assert view.total_skills == 3
    assert view.top_skills[0].skill_id == "s_py"
    # 领域/级别分布从扫描行派生，与 de-facto 口径一致
    assert {item.field for item in view.by_field} == {"IT", "AI"}


def test_panorama_rejects_oversized_filter_before_cache_or_repository() -> None:
    repository = MagicMock()
    repository.scan = AsyncMock()
    cache = MagicMock()
    cache.get_or_load = AsyncMock()
    service = PanoramaService(repository, cache=cache, workspace_id="ws_1")

    with pytest.raises(QueryInputValidationError, match="field"):
        asyncio.run(
            service.overview(field="f" * (MAX_QUERY_CODE_CHARS + 1))
        )

    cache.get_or_load.assert_not_awaited()
    repository.scan.assert_not_awaited()


def test_repository_scan_queries_compile_without_autocorrelation_error() -> None:
    """回归：子查询必须显式 correlate 父表，避免 SQLAlchemy 自动关联外层 FROM 报错。"""
    from sqlalchemy.dialects import postgresql

    from artifex.storage.postgres.panorama import PanoramaRepository

    repo = object.__new__(PanoramaRepository)  # 仅测试查询编译，不连库

    scan_sql = str(
        repo._scan_query(field=None, level=None, category="data_ai")[0].compile(
            dialect=postgresql.dialect()
        )
    )
    assert "job_versions" in scan_sql
    assert "job_version_skills" in scan_sql

    field_sql = str(
        repo._field_counts_query(field="IT", level=None, category=None).compile(
            dialect=postgresql.dialect()
        )
    )
    assert "count(" in field_sql
    assert "GROUP BY" in field_sql or "group" in field_sql

    level_sql = str(
        repo._level_counts_query(field=None, level=None, category=None).compile(
            dialect=postgresql.dialect()
        )
    )
    assert "GROUP BY" in level_sql or "group" in level_sql
