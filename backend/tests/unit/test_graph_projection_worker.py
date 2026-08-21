from __future__ import annotations

import asyncio
from datetime import datetime, timedelta
from unittest.mock import AsyncMock, MagicMock

import pytest
from pydantic import SecretStr

import artifex.graph.projection_worker as projection_worker_module
from artifex.core.settings import Settings
from artifex.graph.projection_worker import GraphProjectionWorker
from artifex.storage.postgres.extractions import GraphProjectionStateClaim


class FakePostgresSession:
    def __init__(self) -> None:
        self.info: dict[str, object] = {}
        self.commit = AsyncMock()
        self.rollback = AsyncMock()
        self.active = False

    async def __aenter__(self) -> FakePostgresSession:
        assert self.active is False
        self.active = True
        return self

    async def __aexit__(self, *_args: object) -> None:
        self.active = False


def settings(*, max_retries: int = 4) -> Settings:
    return Settings(
        _env_file=None,
        llm_base_url="https://llm.example.com/v1",
        llm_api_key=SecretStr("secret-key"),
        llm_model="example-model",
        neo4j_user="neo4j",
        neo4j_password=SecretStr("neo4j-secret"),
        neo4j_db="neo4j",
        postgres_user="artifex",
        postgres_password=SecretStr("postgres-secret"),
        postgres_db="artifex",
        graph_sync_max_retries=max_retries,
        graph_sync_retry_base_seconds=2,
        graph_sync_retry_max_seconds=300,
    )


def claim(*, retry_count: int = 0) -> GraphProjectionStateClaim:
    return GraphProjectionStateClaim(
        state_id="gproj_001",
        workspace_id="ws_default",
        resource_type="job",
        resource_id="job_001",
        desired_revision_no=1,
        desired_revision_id="rev_001",
        worker_id="projection-worker-1",
        attempt_count=1,
        retry_count=retry_count,
        reclaimed=False,
    )


def test_worker_uses_shared_retry_limit_for_sweep_and_failure(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    class RecordingExtractionRepository:
        sweeps: list[int] = []
        failures: list[tuple[int, datetime, datetime]] = []

        def __init__(self, _session: FakePostgresSession) -> None:
            return None

        async def fail_exhausted_graph_projection_states(
            self,
            *,
            max_retries: int,
            now: datetime,
        ) -> int:
            self.sweeps.append(max_retries)
            return 0

        async def claim_graph_projection_states(
            self,
            **_kwargs: object,
        ) -> tuple[GraphProjectionStateClaim, ...]:
            return ()

        async def mark_graph_projection_failure(
            self,
            _claim: GraphProjectionStateClaim,
            *,
            max_retries: int,
            next_retry_at: datetime,
            now: datetime,
            **_kwargs: object,
        ) -> bool:
            self.failures.append((max_retries, next_retry_at, now))
            return True

    monkeypatch.setattr(
        projection_worker_module,
        "ExtractionRepository",
        RecordingExtractionRepository,
    )
    postgres_session = FakePostgresSession()
    worker = GraphProjectionWorker(
        lambda: postgres_session,  # type: ignore[arg-type,return-value]
        MagicMock(),  # type: ignore[arg-type]
        settings(max_retries=4),
        worker_id="projection-worker-1",
    )

    assert asyncio.run(worker.run_once()) is False
    asyncio.run(worker._record_batch_failure((claim(),), RuntimeError("unavailable")))
    asyncio.run(
        worker._record_batch_failure(
            (claim(retry_count=2),),
            RuntimeError("still unavailable"),
        )
    )

    assert RecordingExtractionRepository.sweeps == [4]
    assert RecordingExtractionRepository.failures[0][0] == 4
    next_retry_at = RecordingExtractionRepository.failures[0][1]
    failed_at = RecordingExtractionRepository.failures[0][2]
    assert next_retry_at - failed_at == timedelta(seconds=2)
    later_retry_at = RecordingExtractionRepository.failures[1][1]
    later_failure_at = RecordingExtractionRepository.failures[1][2]
    assert later_retry_at - later_failure_at == timedelta(seconds=8)
