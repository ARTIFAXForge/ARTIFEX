from __future__ import annotations

import asyncio
from decimal import Decimal
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

from sqlalchemy.dialects import postgresql
from sqlalchemy.ext.asyncio import AsyncSession

from artifex.storage.postgres.discovery import EmergingRoleDiscoveryRepository


def _compiled(statement: object) -> str:
    return str(
        statement.compile(  # type: ignore[attr-defined]
            dialect=postgresql.dialect(),
            compile_kwargs={"literal_binds": True},
        )
    )


def _rows(values: list[object]) -> MagicMock:
    result = MagicMock()
    result.all.return_value = values
    return result


def test_discovery_listings_use_only_authoritative_published_heads() -> None:
    result = MagicMock()
    result.all.return_value = []
    session = MagicMock(spec=AsyncSession)
    session.execute = AsyncMock(return_value=result)

    listings = asyncio.run(EmergingRoleDiscoveryRepository(session).list_listings())

    assert listings == ()
    # 技能画像与岗位五要素里的职责 / 场景分三条语句读（合并会让行数按
    # 「技能 × 职责 × 场景」膨胀），每一条都必须只认已发布岗位的权威头版本。
    statements = [call.args[0] for call in session.execute.await_args_list]
    assert len(statements) == 3
    skills_sql, responsibilities_sql, scenarios_sql = (
        _compiled(statement) for statement in statements
    )
    for sql in (skills_sql, responsibilities_sql, scenarios_sql):
        assert "jobs.status = 'published'" in sql
        assert "job_versions.version = jobs.published_version" in sql
        assert "job_versions.review_status = 'published'" in sql
    assert "jobs.published_version IS NOT NULL" in skills_sql
    assert "skills.status = 'published'" in skills_sql
    assert "skills.merged_into_skill_id IS NULL" in skills_sql
    # 职责 / 场景保持岗位版本上的 sort_order 顺序，供候选按覆盖成员数聚合。
    assert "FROM job_responsibilities" in responsibilities_sql
    assert "ORDER BY job_responsibilities.job_version_id" in responsibilities_sql
    assert "job_responsibilities.sort_order" in responsibilities_sql
    assert "FROM job_scenarios" in scenarios_sql
    assert "ORDER BY job_scenarios.job_version_id" in scenarios_sql
    assert "job_scenarios.sort_order" in scenarios_sql


def test_discovery_listings_attach_brief_texts_to_their_own_job_version() -> None:
    # 职责 / 场景按 job_version_id 归位：不能把 A 岗位的职责挂到 B 岗位上，
    # 也不能因为某个岗位没有职责就漏掉这条 listing。
    skill_row = SimpleNamespace(
        job_id="job_1",
        job_version_id="jv_1",
        job_name="RAG 工程师",
        normalized_name="rag_engineer",
        field="data_ai",
        skill_id="skill_rag",
        name="RAG 检索增强",
        requirement_type="required",
        weight=Decimal("0.9"),
    )
    results = [
        _rows([skill_row]),
        _rows(
            [
                SimpleNamespace(job_version_id="jv_1", content="搭建 RAG 流水线"),
                SimpleNamespace(job_version_id="jv_other", content="别的岗位的职责"),
            ]
        ),
        _rows([SimpleNamespace(job_version_id="jv_other", content="别的岗位的场景")]),
    ]
    session = MagicMock(spec=AsyncSession)
    session.execute = AsyncMock(side_effect=results)

    listings = asyncio.run(EmergingRoleDiscoveryRepository(session).list_listings())

    assert len(listings) == 1
    assert listings[0].job_version_id == "jv_1"
    assert listings[0].responsibilities == ("搭建 RAG 流水线",)
    assert listings[0].application_scenarios == ()


