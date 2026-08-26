from __future__ import annotations

import asyncio
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

from sqlalchemy.dialects import postgresql
from sqlalchemy.ext.asyncio import AsyncSession

from artifex.storage.postgres.ecosystem_trends import EcosystemTrendRepository


def _sql(statement: object) -> str:
    return str(
        statement.compile(  # type: ignore[attr-defined]
            dialect=postgresql.dialect(),
            compile_kwargs={"literal_binds": True},
        )
    )


def test_signal_search_filters_counts_ranks_and_limits_in_postgres() -> None:
    rows = MagicMock()
    rows.all.return_value = []
    session = MagicMock(spec=AsyncSession)
    session.scalar = AsyncMock(return_value=7)
    session.scalars = AsyncMock(return_value=rows)

    signals, total = asyncio.run(
        EcosystemTrendRepository(session).search_signals(
            scan_run_id="scan_001",
            lifecycle_state="rising",
            name_query="agent graph",
            limit=3,
        )
    )

    assert signals == ()
    assert total == 7
    count_sql = _sql(session.scalar.await_args.args[0])
    page_sql = _sql(session.scalars.await_args.args[0])
    for sql in (count_sql, page_sql):
        assert "ecosystem_trend_topic_snapshots.scan_run_id = 'scan_001'" in sql
        assert "ecosystem_trend_topic_snapshots.lifecycle_state = 'rising'" in sql
        assert "ecosystem_trend_topic_aliases.normalized_alias" in sql
        assert "agent graph" in sql
    assert "ORDER BY ecosystem_trend_topic_snapshots.confidence DESC" in page_sql
    assert "independent_event_count" in page_sql
    assert "LIMIT 3" in page_sql


def test_persisted_novelty_candidate_identity_is_namespaced_by_scan() -> None:
    candidate = SimpleNamespace(
        candidate_id="wall_clock_dependent_id",
        evidence_id="evidence_001",
        cluster_id=None,
        status="pending",
        proposed_topic_id=None,
        confidence=0.8,
        discovery_method=None,
        reason_codes=("unmatched",),
    )
    discovery = SimpleNamespace(novelty_candidates=(candidate,))
    session = MagicMock(spec=AsyncSession)
    session.execute = AsyncMock()
    repository = EcosystemTrendRepository(session)

    asyncio.run(
        repository._save_novelty_candidates(  # type: ignore[attr-defined]
            scan_run_id="scan_001",
            discovery=discovery,
        )
    )
    first = session.execute.await_args.args[0].compile(
        dialect=postgresql.dialect()
    ).params["candidate_id_m0"]
    session.execute.reset_mock()
    asyncio.run(
        repository._save_novelty_candidates(  # type: ignore[attr-defined]
            scan_run_id="scan_002",
            discovery=discovery,
        )
    )
    second = session.execute.await_args.args[0].compile(
        dialect=postgresql.dialect()
    ).params["candidate_id_m0"]

    assert first.startswith("eco_novel_")
    assert second.startswith("eco_novel_")
    assert first != second
    assert "wall_clock" not in first
