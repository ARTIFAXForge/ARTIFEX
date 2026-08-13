from __future__ import annotations

import asyncio
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from typing import Any

import pytest
from psycopg.rows import dict_row

from artifex.agent import checkpoint_postgres as checkpoint_postgres
from artifex.agent.checkpoint_postgres import (
    AGENT_CHECKPOINT_SCHEMA_VERSION,
    AgentCheckpointReadiness,
    AgentCheckpointSaverResource,
    AgentCheckpointSchemaNotReadyError,
    create_agent_checkpoint_pool,
    create_agent_checkpoint_saver,
    probe_agent_checkpoint_schema,
)


def _ready() -> AgentCheckpointReadiness:
    return AgentCheckpointReadiness(
        ready=True,
        expected_schema_version=AGENT_CHECKPOINT_SCHEMA_VERSION,
        current_schema_version=AGENT_CHECKPOINT_SCHEMA_VERSION,
    )


class FakeCursor:
    def __init__(
        self,
        *,
        rows: list[dict[str, Any]] | None = None,
        row: dict[str, Any] | None = None,
    ) -> None:
        self._rows = rows or []
        self._row = row

    async def fetchall(self) -> list[dict[str, Any]]:
        return self._rows

    async def fetchone(self) -> dict[str, Any] | None:
        return self._row


class FakeConnection:
    def __init__(
        self,
        *,
        versions: list[int] | None = None,
        fail_when: str | None = None,
    ) -> None:
        self.versions = (
            list(range(AGENT_CHECKPOINT_SCHEMA_VERSION + 1))
            if versions is None
            else versions
        )
        self.fail_when = fail_when
        self.statements: list[str] = []

    async def execute(
        self,
        statement: str,
        params: object | None = None,
    ) -> FakeCursor:
        del params
        normalized = " ".join(statement.split())
        self.statements.append(normalized)
        if self.fail_when is not None and self.fail_when in normalized:
            raise RuntimeError("schema object is unavailable")
        if "FROM checkpoint_migrations" in normalized:
            return FakeCursor(rows=[{"v": version} for version in self.versions])
        return FakeCursor()


class FakePool:
    def __init__(self, connection: FakeConnection | None = None) -> None:
        self.fake_connection = connection or FakeConnection()
        self.open_calls: list[dict[str, Any]] = []
        self.close_calls: list[dict[str, Any]] = []
        self.connection_entries = 0

    async def open(self, *, wait: bool, timeout: float) -> None:
        self.open_calls.append({"wait": wait, "timeout": timeout})

    async def close(self, *, timeout: float) -> None:
        self.close_calls.append({"timeout": timeout})

    @asynccontextmanager
    async def connection(self) -> AsyncIterator[FakeConnection]:
        self.connection_entries += 1
        yield self.fake_connection


class FakeSaver:
    def __init__(self, source: object) -> None:
        self.source = source
        self.setup_calls = 0

    async def setup(self) -> None:
        self.setup_calls += 1


def test_pool_factory_uses_independent_safe_psycopg_options(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    captured: dict[str, Any] = {}
    sentinel = object()

    def capture_pool(**kwargs: Any) -> object:
        captured.update(kwargs)
        return sentinel

    monkeypatch.setattr(
        checkpoint_postgres,
        "AsyncConnectionPool",
        capture_pool,
    )

    pool = create_agent_checkpoint_pool(
        "postgresql://db/artifex",
        min_size=2,
        max_size=5,
        timeout=7.5,
    )

    assert pool is sentinel
    assert captured == {
        "conninfo": "postgresql://db/artifex",
        "kwargs": {
            "autocommit": True,
            "prepare_threshold": 0,
            "row_factory": dict_row,
        },
        "min_size": 2,
        "max_size": 5,
        "open": False,
        "name": "artifex-agent-checkpoints",
        "timeout": 7.5,
    }


def test_saver_factory_uses_strict_serializer_without_pickle() -> None:
    async def create_saver() -> object:
        return create_agent_checkpoint_saver(FakePool())  # type: ignore[arg-type]

    saver = asyncio.run(create_saver())

    assert saver.serde.pickle_fallback is False  # type: ignore[attr-defined]


def test_probe_accepts_only_the_exact_official_schema() -> None:
    async def run() -> None:
        connection = FakeConnection()
        result = await probe_agent_checkpoint_schema(
            FakePool(connection),
            timeout=1.0,
        )

        assert result == _ready()
        assert any(
            "FROM checkpoint_migrations" in statement
            for statement in connection.statements
        )
        assert any(
            "FROM checkpoints LIMIT 0" in statement
            for statement in connection.statements
        )
        assert any(
            "FROM checkpoint_blobs LIMIT 0" in statement
            for statement in connection.statements
        )
        assert any(
            "task_path" in statement and "FROM checkpoint_writes" in statement
            for statement in connection.statements
        )

    asyncio.run(run())


@pytest.mark.parametrize(
    "versions",
    [
        [],
        [0, 1, 3],
        list(range(AGENT_CHECKPOINT_SCHEMA_VERSION)),
        list(range(AGENT_CHECKPOINT_SCHEMA_VERSION + 2)),
    ],
)
def test_probe_rejects_empty_gapped_behind_and_ahead_ledgers(
    versions: list[int],
) -> None:
    result = asyncio.run(
        probe_agent_checkpoint_schema(
            FakePool(FakeConnection(versions=versions)),
            timeout=1.0,
        )
    )

    assert result.ready is False
    assert result.error_code == "schema_version_mismatch"


def test_probe_fails_closed_when_a_required_table_or_column_is_missing() -> None:
    connection = FakeConnection(fail_when="FROM checkpoint_writes")

    result = asyncio.run(
        probe_agent_checkpoint_schema(FakePool(connection), timeout=1.0)
    )

    assert result.ready is False
    assert result.current_schema_version is None
    assert result.error_code == "schema_unavailable"
    assert result.error_type == "RuntimeError"


def test_resource_lifecycle_never_runs_setup_and_creates_per_run_savers() -> None:
    async def run() -> None:
        pool = FakePool()
        created_savers: list[FakeSaver] = []
        probe_calls: list[tuple[object, float]] = []

        def pool_factory(*args: Any, **kwargs: Any) -> FakePool:
            assert args == ("postgresql://db/artifex",)
            assert kwargs == {"min_size": 2, "max_size": 6, "timeout": 8.0}
            return pool

        def saver_factory(
            source: object,
            *,
            allowed_modules: object,
        ) -> FakeSaver:
            assert source is pool
            assert allowed_modules == (("artifex.agent.contracts",),)
            saver = FakeSaver(source)
            created_savers.append(saver)
            return saver

        async def readiness_probe(
            source: object,
            *,
            timeout: float,
        ) -> AgentCheckpointReadiness:
            probe_calls.append((source, timeout))
            return _ready()

        resource = AgentCheckpointSaverResource(
            "postgresql://db/artifex",
            min_size=2,
            max_size=6,
            connect_timeout=8.0,
            probe_timeout=3.0,
            close_timeout=4.0,
            allowed_modules=(("artifex.agent.contracts",),),
            pool_factory=pool_factory,  # type: ignore[arg-type]
            saver_factory=saver_factory,  # type: ignore[arg-type]
            readiness_probe=readiness_probe,
        )

        await resource.start()
        await resource.start()
        first = resource.create_saver()
        second = resource.saver

        assert resource.ready is True
        assert first is not second
        assert probe_calls == [(pool, 3.0)]
        assert pool.open_calls == [{"wait": True, "timeout": 8.0}]
        assert all(saver.setup_calls == 0 for saver in created_savers)

        await resource.close()
        await resource.close()

        assert resource.ready is False
        assert resource.readiness.error_code == "closed"
        assert pool.close_calls == [{"timeout": 4.0}]
        with pytest.raises(AgentCheckpointSchemaNotReadyError):
            resource.create_saver()

    asyncio.run(run())


def test_resource_start_preserves_not_ready_reason_and_closes_pool() -> None:
    async def run() -> None:
        pool = FakePool()
        missing = AgentCheckpointReadiness(
            ready=False,
            expected_schema_version=AGENT_CHECKPOINT_SCHEMA_VERSION,
            current_schema_version=None,
            error_code="schema_unavailable",
            error_type="UndefinedTable",
        )

        async def readiness_probe(
            source: object,
            *,
            timeout: float,
        ) -> AgentCheckpointReadiness:
            assert source is pool
            assert timeout == 2.0
            return missing

        resource = AgentCheckpointSaverResource(
            "postgresql://db/artifex",
            probe_timeout=2.0,
            pool_factory=lambda *args, **kwargs: pool,  # type: ignore[arg-type]
            readiness_probe=readiness_probe,
        )

        with pytest.raises(AgentCheckpointSchemaNotReadyError) as captured:
            await resource.start()

        assert captured.value.readiness is missing
        assert resource.readiness is missing
        assert pool.close_calls == [{"timeout": 5.0}]

    asyncio.run(run())


def test_close_cannot_be_overwritten_by_an_in_flight_probe() -> None:
    async def run() -> None:
        pool = FakePool()
        probe_entered = asyncio.Event()
        release_probe = asyncio.Event()
        probe_count = 0

        async def readiness_probe(
            source: object,
            *,
            timeout: float,
        ) -> AgentCheckpointReadiness:
            nonlocal probe_count
            del source, timeout
            probe_count += 1
            if probe_count > 1:
                probe_entered.set()
                await release_probe.wait()
            return _ready()

        resource = AgentCheckpointSaverResource(
            "postgresql://db/artifex",
            pool_factory=lambda *args, **kwargs: pool,  # type: ignore[arg-type]
            readiness_probe=readiness_probe,
        )
        await resource.start()

        probe_task = asyncio.create_task(resource.probe_readiness())
        await probe_entered.wait()
        close_task = asyncio.create_task(resource.close())
        await asyncio.sleep(0)
        assert close_task.done() is False
        assert resource.ready is False
        assert resource.readiness.error_code == "closed"

        release_probe.set()
        await asyncio.gather(probe_task, close_task)

        assert resource.ready is False
        assert resource.readiness.error_code == "closed"
        assert pool.close_calls == [{"timeout": 5.0}]

    asyncio.run(run())


def test_resource_probe_exception_fails_closed() -> None:
    async def run() -> None:
        pool = FakePool()
        calls = 0

        async def readiness_probe(
            source: object,
            *,
            timeout: float,
        ) -> AgentCheckpointReadiness:
            nonlocal calls
            del source, timeout
            calls += 1
            if calls == 1:
                return _ready()
            raise RuntimeError("database connection lost")

        resource = AgentCheckpointSaverResource(
            "postgresql://db/artifex",
            pool_factory=lambda *args, **kwargs: pool,  # type: ignore[arg-type]
            readiness_probe=readiness_probe,
        )
        await resource.start()

        result = await resource.probe_readiness()

        assert result.ready is False
        assert result.error_code == "probe_failed"
        assert result.error_type == "RuntimeError"
        with pytest.raises(AgentCheckpointSchemaNotReadyError):
            resource.create_saver()
        await resource.close()

    asyncio.run(run())


def test_probe_timeout_fails_closed() -> None:
    class SlowConnection(FakeConnection):
        async def execute(
            self,
            statement: str,
            params: object | None = None,
        ) -> FakeCursor:
            await asyncio.sleep(1)
            return await super().execute(statement, params)

    result = asyncio.run(
        probe_agent_checkpoint_schema(
            FakePool(SlowConnection()),
            timeout=0.001,
        )
    )

    assert result.ready is False
    assert result.error_code == "schema_probe_timeout"
    assert result.error_type == "TimeoutError"
