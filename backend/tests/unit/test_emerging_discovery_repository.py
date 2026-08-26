from __future__ import annotations

import asyncio
from datetime import UTC, datetime, timedelta
from unittest.mock import AsyncMock, MagicMock

from sqlalchemy.dialects import postgresql
from sqlalchemy.ext.asyncio import AsyncSession

from artifex.storage.postgres.discovery import (
    EmergingRoleDiscoveryRepository,
    _build_skill_growth,
)


NOW = datetime(2026, 8, 26, 8, tzinfo=UTC)


def _compiled(statement: object) -> str:
    return str(
        statement.compile(  # type: ignore[attr-defined]
            dialect=postgresql.dialect(),
            compile_kwargs={"literal_binds": True},
        )
    )


def test_discovery_listings_use_only_authoritative_published_heads() -> None:
    result = MagicMock()
    result.all.return_value = []
    session = MagicMock(spec=AsyncSession)
    session.execute = AsyncMock(return_value=result)

    listings = asyncio.run(EmergingRoleDiscoveryRepository(session).list_listings())

    assert listings == ()
    sql = _compiled(session.execute.await_args.args[0])
    assert "jobs.status = 'published'" in sql
    assert "jobs.published_version IS NOT NULL" in sql
    assert "job_versions.version = jobs.published_version" in sql
    assert "job_versions.review_status = 'published'" in sql
    assert "skills.status = 'published'" in sql
    assert "skills.merged_into_skill_id IS NULL" in sql


def test_skill_trend_query_uses_only_authoritative_published_heads() -> None:
    result = MagicMock()
    result.all.return_value = []
    session = MagicMock(spec=AsyncSession)
    session.execute = AsyncMock(return_value=result)

    trends = asyncio.run(
        EmergingRoleDiscoveryRepository(session).list_skill_demand_trends()
    )

    assert trends is None
    sql = _compiled(session.execute.await_args.args[0])
    assert "JOIN jobs ON jobs.job_id = job_versions.job_id" in sql
    assert "jobs.status = 'published'" in sql
    assert "job_versions.version = jobs.published_version" in sql
    assert "job_versions.review_status = 'published'" in sql
    assert "skills.status = 'published'" in sql


def test_two_distinct_dates_form_two_non_empty_trend_windows() -> None:
    trends = _build_skill_growth(
        (
            ("posting_early", NOW, "skill_python"),
            ("posting_recent", NOW + timedelta(days=1), "skill_python"),
        )
    )

    assert trends is not None
    assert trends["skill_python"].early_count == 1
    assert trends["skill_python"].recent_count == 1
    assert trends["skill_python"].early_share == 1.0
    assert trends["skill_python"].recent_share == 1.0


def test_odd_number_of_dates_keeps_the_recent_half_non_empty() -> None:
    trends = _build_skill_growth(
        tuple(
            (f"posting_{index}", NOW + timedelta(days=index), "skill_python")
            for index in range(3)
        )
    )

    assert trends is not None
    assert trends["skill_python"].early_count == 1
    assert trends["skill_python"].recent_count == 2
