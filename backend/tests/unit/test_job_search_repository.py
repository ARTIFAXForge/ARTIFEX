from __future__ import annotations

import asyncio
from unittest.mock import AsyncMock, MagicMock

from sqlalchemy.dialects import postgresql
from sqlalchemy.ext.asyncio import AsyncSession

import artifex.storage.postgres.jobs as jobs_module
from artifex.storage.postgres.jobs import JobRepository


class _EmptyMappings:
    def mappings(self) -> _EmptyMappings:
        return self

    def all(self) -> list[object]:
        return []


def test_published_job_search_uses_bounded_skill_subquery_without_count_page() -> None:
    session = MagicMock(spec=AsyncSession)
    session.execute = AsyncMock(return_value=_EmptyMappings())

    rows = asyncio.run(
        JobRepository(session).search_published_candidates(
            job_ids=(),
            normalized_name_query="ai 工程",
            field_codes=("artificial_intelligence",),
            levels=("senior",),
            skill_ids=("skill_python", "skill_pytorch"),
            skill_match="all",
            skill_requirement="required",
            limit=11,
        )
    )

    assert rows == []
    statement = session.execute.await_args.args[0]
    sql = str(statement.compile(dialect=postgresql.dialect())).casefold()
    assert "job_versions.version = jobs.published_version" in sql
    assert "job_versions.review_status" in sql
    assert "job_name_matches as materialized" in sql
    assert sql.count("ilike") >= 3
    assert "similarity(jobs.normalized_name" in sql
    assert " %% " in sql
    assert "job_version_skills.skill_id in" in sql
    assert "count(distinct(job_version_skills.skill_id))" in sql
    assert "ilike" in sql
    assert " limit " in f" {sql} "
    assert " offset " not in f" {sql} "
    assert "select count(*)" not in sql


def test_published_job_search_recalls_cjk_keywords_and_ranks_term_coverage() -> None:
    session = MagicMock(spec=AsyncSession)
    session.execute = AsyncMock(return_value=_EmptyMappings())

    asyncio.run(
        JobRepository(session).search_published_candidates(
            job_ids=(),
            normalized_name_query="人工智能算法",
            field_codes=(),
            levels=(),
            skill_ids=(),
            skill_match="all",
            skill_requirement="required",
            limit=6,
        )
    )

    statement = session.execute.await_args.args[0]
    compiled = statement.compile(dialect=postgresql.dialect())
    values = {str(value) for value in compiled.params.values()}
    sql = str(compiled).casefold()

    assert "%人工%" in values
    assert "%智能%" in values
    assert "%算法%" in values
    assert "similarity(jobs.normalized_name" in sql
    assert "order by case" in sql


def test_published_job_search_bounds_keyword_recall_terms() -> None:
    terms = jobs_module._job_search_terms(  # noqa: SLF001
        "人工智能算法工程平台机器学习自然语言处理"
    )

    assert terms[0] == "人工智能算法工程平台机器学习自然语言处理"
    assert "人工" in terms
    assert "算法" in terms
    assert len(terms) == 8


def test_empty_graph_candidate_set_never_degrades_into_full_scan() -> None:
    session = MagicMock(spec=AsyncSession)
    session.execute = AsyncMock()

    rows = asyncio.run(
        JobRepository(session).search_published_candidates(
            job_ids=(),
            normalized_name_query="ai",
            field_codes=(),
            levels=(),
            skill_ids=(),
            skill_match="all",
            skill_requirement="required",
            limit=11,
            candidate_pairs=(),
        )
    )

    assert rows == []
    session.execute.assert_not_awaited()


def test_graph_completeness_requires_exact_synced_published_version() -> None:
    session = MagicMock(spec=AsyncSession)
    session.scalar = AsyncMock(return_value=None)

    complete = asyncio.run(JobRepository(session).published_graph_is_complete())

    assert complete is True
    statement = session.scalar.await_args.args[0]
    sql = str(statement).casefold()
    assert "left outer join graph_projection_states" in sql
    assert "graph_projection_states.status" in sql
    assert "desired_revision_id" in sql
    assert "job_versions.job_version_id" in sql
    assert " limit " in f" {sql} "
