from __future__ import annotations

import asyncio
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from artifex.graph.rebuild import GraphRebuilder
from artifex.graph.projection import JobGraphProjection


class FakeSessionContext:
    async def __aenter__(self) -> FakeSessionContext:
        return self

    async def __aexit__(self, *_args: object) -> None:
        return None


class FakeNeo4jSession(FakeSessionContext):
    def __init__(self) -> None:
        self.transaction = MagicMock()
        self.callbacks: list[tuple[object, tuple[object, ...]]] = []

    async def execute_write(self, callback: object, *args: object) -> object:
        self.callbacks.append((callback, args))
        return await callback(self.transaction, *args)  # type: ignore[operator]


def projection(version: int) -> JobGraphProjection:
    return JobGraphProjection(
        job_id=f"job_{version}",
        job_version_id=f"jobv_{version}",
        version=version,
        normalized_name=f"job {version}",
        job_name=f"Job {version}",
        definition="Verification projection",
        field="software_engineering",
        level="senior",
        status="published",
        confidence=0.9,
        published_at=None,
        skills=(),
    )


def test_rebuilder_optionally_clears_then_projects_all_latest_jobs() -> None:
    postgres_session = FakeSessionContext()
    neo4j_session = FakeNeo4jSession()
    projection_repository = MagicMock()
    projection_repository.list_latest_published_job_projections = AsyncMock(
        return_value=(projection(1), projection(2))
    )
    operation_order: list[str] = []
    graph_repository = MagicMock()
    graph_repository.clear_business_graph = AsyncMock(
        side_effect=lambda **_kwargs: operation_order.append("clear")
    )
    graph_repository.replace_job_projections_batch = AsyncMock(
        side_effect=lambda items: operation_order.extend(
            [f"batch:{item.job_id}" for item in items]
        )
    )

    with (
        patch(
            "artifex.graph.rebuild.GraphProjectionRepository",
            return_value=projection_repository,
        ),
        patch(
            "artifex.graph.rebuild.Neo4jGraphRepository",
            return_value=graph_repository,
        ),
    ):
        result = asyncio.run(
            GraphRebuilder(
                lambda: postgres_session,  # type: ignore[arg-type,return-value]
                lambda: neo4j_session,  # type: ignore[arg-type,return-value]
            ).rebuild(replace=True)
        )

    assert result.discovered_jobs == 2
    assert result.projected_jobs == 2
    assert result.replaced_graph is True
    graph_repository.clear_business_graph.assert_awaited_once_with(
        workspace_id="ws_default"
    )
    graph_repository.replace_job_projections_batch.assert_awaited_once_with(
        (projection(1), projection(2))
    )
    assert operation_order == ["clear", "batch:job_1", "batch:job_2"]
    assert len(neo4j_session.callbacks) == 1


def test_rebuilder_uses_one_transaction_when_projection_write_fails() -> None:
    postgres_session = FakeSessionContext()
    neo4j_session = FakeNeo4jSession()
    projection_repository = MagicMock()
    projection_repository.list_latest_published_job_projections = AsyncMock(
        return_value=(projection(1), projection(2))
    )
    graph_repository = MagicMock()
    graph_repository.clear_business_graph = AsyncMock()
    graph_repository.replace_job_projections_batch = AsyncMock(
        side_effect=RuntimeError("projection failed")
    )

    with (
        patch(
            "artifex.graph.rebuild.GraphProjectionRepository",
            return_value=projection_repository,
        ),
        patch(
            "artifex.graph.rebuild.Neo4jGraphRepository",
            return_value=graph_repository,
        ),
        pytest.raises(RuntimeError, match="projection failed"),
    ):
        asyncio.run(
            GraphRebuilder(
                lambda: postgres_session,  # type: ignore[arg-type,return-value]
                lambda: neo4j_session,  # type: ignore[arg-type,return-value]
            ).rebuild(replace=True)
        )

    assert len(neo4j_session.callbacks) == 1
    graph_repository.clear_business_graph.assert_awaited_once_with(
        workspace_id="ws_default"
    )
    graph_repository.replace_job_projections_batch.assert_awaited_once_with(
        (projection(1), projection(2))
    )
