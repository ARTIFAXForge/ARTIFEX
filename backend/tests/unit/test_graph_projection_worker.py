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


def claim(
    *,
    retry_count: int = 0,
    state_id: str = "gproj_001",
    job_id: str = "job_001",
) -> GraphProjectionStateClaim:
    return GraphProjectionStateClaim(
        state_id=state_id,
        workspace_id="ws_default",
        resource_type="job",
        resource_id=job_id,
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

        async def mark_graph_projection_failures(
            self,
            failures: tuple[
                tuple[GraphProjectionStateClaim, BaseException, datetime],
                ...,
            ],
            *,
            max_retries: int,
            now: datetime,
        ) -> int:
            self.failures.extend(
                (max_retries, next_retry_at, now) for _, _, next_retry_at in failures
            )
            return len(failures)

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


def test_worker_batches_projection_loads_per_workspace() -> None:
    session = FakePostgresSession()
    session_factory = MagicMock(return_value=session)
    projection_repository = MagicMock()
    projections = (
        MagicMock(job_id="job_001"),
        MagicMock(job_id="job_002"),
    )
    projection_repository.get_current_job_projections = AsyncMock(
        return_value=projections
    )
    worker = GraphProjectionWorker(
        session_factory,  # type: ignore[arg-type]
        MagicMock(),  # type: ignore[arg-type]
        settings(),
        projection_repository_factory=lambda _session: projection_repository,
        worker_id="projection-worker-1",
    )
    claims = (
        claim(state_id="gproj_001", job_id="job_001"),
        claim(state_id="gproj_002", job_id="job_002"),
    )

    loaded = asyncio.run(worker._load_projections(claims))

    assert tuple(item.projection for item in loaded) == projections
    assert all(item.error is None for item in loaded)
    assert session_factory.call_count == 1
    projection_repository.get_current_job_projections.assert_awaited_once_with(
        ("job_001", "job_002")
    )


def test_worker_batches_projection_finalization_per_workspace(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    class RecordingExtractionRepository:
        completion_batches: list[
            tuple[tuple[GraphProjectionStateClaim, int | None], ...]
        ] = []
        failure_batches: list[
            tuple[
                tuple[GraphProjectionStateClaim, BaseException, datetime],
                ...,
            ]
        ] = []

        def __init__(self, _session: FakePostgresSession) -> None:
            return None

        async def mark_graph_projections_synced(
            self,
            completions: tuple[
                tuple[GraphProjectionStateClaim, int | None],
                ...,
            ],
            *,
            now: datetime,
        ) -> int:
            del now
            self.completion_batches.append(completions)
            return len(completions)

        async def mark_graph_projection_failures(
            self,
            failures: tuple[
                tuple[GraphProjectionStateClaim, BaseException, datetime],
                ...,
            ],
            *,
            max_retries: int,
            now: datetime,
        ) -> int:
            del max_retries, now
            self.failure_batches.append(failures)
            return len(failures)

    monkeypatch.setattr(
        projection_worker_module,
        "ExtractionRepository",
        RecordingExtractionRepository,
    )
    session = FakePostgresSession()
    worker = GraphProjectionWorker(
        lambda: session,  # type: ignore[arg-type,return-value]
        MagicMock(),  # type: ignore[arg-type]
        settings(),
        worker_id="projection-worker-1",
    )
    success_one = claim(state_id="gproj_001", job_id="job_001")
    success_two = claim(state_id="gproj_002", job_id="job_002")
    failed = claim(state_id="gproj_003", job_id="job_003")

    asyncio.run(
        worker._finalize(
            (
                projection_worker_module._LoadedProjection(
                    success_one,
                    MagicMock(projection_revision=3),
                ),
                projection_worker_module._LoadedProjection(success_two, None),
                projection_worker_module._LoadedProjection(
                    failed,
                    None,
                    RuntimeError("invalid projection"),
                ),
            )
        )
    )

    assert len(RecordingExtractionRepository.completion_batches) == 1
    assert RecordingExtractionRepository.completion_batches[0] == (
        (success_one, 3),
        (success_two, None),
    )
    assert len(RecordingExtractionRepository.failure_batches) == 1
    assert tuple(
        failure[0] for failure in RecordingExtractionRepository.failure_batches[0]
    ) == (failed,)
    assert worker.metrics["succeeded"] == 2
    assert worker.metrics["failed"] == 1
    session.commit.assert_awaited_once()


def test_worker_batches_claim_release_per_workspace(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    class RecordingExtractionRepository:
        release_batches: list[tuple[GraphProjectionStateClaim, ...]] = []

        def __init__(self, _session: FakePostgresSession) -> None:
            return None

        async def release_graph_projection_claims(
            self,
            claims: tuple[GraphProjectionStateClaim, ...],
        ) -> int:
            self.release_batches.append(claims)
            return len(claims)

    monkeypatch.setattr(
        projection_worker_module,
        "ExtractionRepository",
        RecordingExtractionRepository,
    )
    session = FakePostgresSession()
    worker = GraphProjectionWorker(
        lambda: session,  # type: ignore[arg-type,return-value]
        MagicMock(),  # type: ignore[arg-type]
        settings(),
        worker_id="projection-worker-1",
    )
    claims = (
        claim(state_id="gproj_001", job_id="job_001"),
        claim(state_id="gproj_002", job_id="job_002"),
    )

    asyncio.run(worker._release_claims(claims))

    assert RecordingExtractionRepository.release_batches == [claims]
    session.commit.assert_awaited_once()


def test_worker_isolates_invalid_projection_after_batch_load_failure() -> None:
    sessions = [FakePostgresSession() for _ in range(3)]
    session_factory = MagicMock(side_effect=sessions)
    projection_repository = MagicMock()
    projection = MagicMock(job_id="job_001")
    projection_repository.get_current_job_projections = AsyncMock(
        side_effect=RuntimeError("invalid batch member")
    )
    projection_repository.get_current_job_projection = AsyncMock(
        side_effect=[projection, RuntimeError("invalid job")]
    )
    worker = GraphProjectionWorker(
        session_factory,  # type: ignore[arg-type]
        MagicMock(),  # type: ignore[arg-type]
        settings(),
        projection_repository_factory=lambda _session: projection_repository,
        worker_id="projection-worker-1",
    )
    claims = (
        claim(state_id="gproj_001", job_id="job_001"),
        claim(state_id="gproj_002", job_id="job_002"),
    )

    loaded = asyncio.run(worker._load_projections(claims))

    assert loaded[0].projection is projection
    assert loaded[0].error is None
    assert loaded[1].projection is None
    assert isinstance(loaded[1].error, RuntimeError)
    assert session_factory.call_count == 3


def test_worker_cancels_graph_write_after_batch_lease_is_lost(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    async def exercise() -> None:
        lease_checked = asyncio.Event()

        class LosingLeaseExtractionRepository:
            def __init__(self, _session: FakePostgresSession) -> None:
                return None

            async def renew_graph_projection_claims(
                self,
                _claims: tuple[GraphProjectionStateClaim, ...],
                *,
                locked_until: datetime,
            ) -> int:
                del locked_until
                lease_checked.set()
                return 0

            async def release_graph_projection_claims(
                self,
                claims: tuple[GraphProjectionStateClaim, ...],
            ) -> int:
                del claims
                return 0

        monkeypatch.setattr(
            projection_worker_module,
            "ExtractionRepository",
            LosingLeaseExtractionRepository,
        )
        session = FakePostgresSession()
        worker = GraphProjectionWorker(
            lambda: session,  # type: ignore[arg-type,return-value]
            MagicMock(),  # type: ignore[arg-type]
            settings(),
            worker_id="projection-worker-1",
        )
        worker._lease_renew_interval = 0.01
        worker._claim_states = AsyncMock(return_value=(claim(),))
        worker._load_projections = AsyncMock(
            return_value=(MagicMock(projection=MagicMock()),)
        )
        worker._finalize = AsyncMock()
        worker._record_batch_failure = AsyncMock()
        write_started = asyncio.Event()
        write_cancelled = asyncio.Event()

        async def block_write(_projections: object) -> None:
            write_started.set()
            try:
                await asyncio.Event().wait()
            except asyncio.CancelledError:
                write_cancelled.set()
                raise

        worker._write_batch = block_write  # type: ignore[method-assign]

        task = asyncio.create_task(worker.run_once())
        await asyncio.wait_for(write_started.wait(), timeout=1)
        await asyncio.wait_for(lease_checked.wait(), timeout=1)

        assert await asyncio.wait_for(task, timeout=0.5) is True
        assert write_cancelled.is_set()
        worker._finalize.assert_not_awaited()
        worker._record_batch_failure.assert_not_awaited()

    asyncio.run(exercise())
