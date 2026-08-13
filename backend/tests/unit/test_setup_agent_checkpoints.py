from __future__ import annotations

import asyncio
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from typing import Any

import pytest

from artifex.agent.checkpoint_postgres import (
    AGENT_CHECKPOINT_SCHEMA_VERSION,
    AgentCheckpointReadiness,
)
from tools import setup_agent_checkpoints as setup_command


def _ready() -> AgentCheckpointReadiness:
    return AgentCheckpointReadiness(
        ready=True,
        expected_schema_version=AGENT_CHECKPOINT_SCHEMA_VERSION,
        current_schema_version=AGENT_CHECKPOINT_SCHEMA_VERSION,
    )


class FakeCursor:
    def __init__(self, row: dict[str, Any]) -> None:
        self._row = row

    async def fetchone(self) -> dict[str, Any]:
        return self._row


class FakeConnection:
    def __init__(self, events: list[str], *, lock_acquired: bool = True) -> None:
        self.events = events
        self.lock_acquired = lock_acquired

    async def execute(
        self,
        statement: str,
        params: object | None = None,
    ) -> FakeCursor:
        assert params == (setup_command._AGENT_CHECKPOINT_SETUP_LOCK_ID,)
        if "pg_try_advisory_lock" in statement:
            self.events.append("lock")
            return FakeCursor({"lock_acquired": self.lock_acquired})
        if "pg_advisory_unlock" in statement:
            self.events.append("unlock")
            return FakeCursor({"pg_advisory_unlock": True})
        raise AssertionError(f"unexpected SQL: {statement}")


class FakePool:
    def __init__(self, events: list[str], connection: FakeConnection) -> None:
        self.events = events
        self.fake_connection = connection
        self.open_calls: list[dict[str, Any]] = []
        self.close_calls: list[dict[str, Any]] = []

    async def open(self, *, wait: bool, timeout: float) -> None:
        self.events.append("open")
        self.open_calls.append({"wait": wait, "timeout": timeout})

    async def close(self, *, timeout: float) -> None:
        self.events.append("close")
        self.close_calls.append({"timeout": timeout})

    @asynccontextmanager
    async def connection(self) -> AsyncIterator[FakeConnection]:
        self.events.append("connection_enter")
        try:
            yield self.fake_connection
        finally:
            self.events.append("connection_exit")


class FakeSaver:
    def __init__(self, events: list[str], *, setup_error: Exception | None = None):
        self.events = events
        self.setup_error = setup_error
        self.setup_calls = 0

    async def setup(self) -> None:
        self.events.append("setup")
        self.setup_calls += 1
        if self.setup_error is not None:
            raise self.setup_error


def test_setup_uses_one_locked_connection_then_probes_and_closes() -> None:
    async def run() -> None:
        events: list[str] = []
        connection = FakeConnection(events)
        pool = FakePool(events, connection)
        saver = FakeSaver(events)
        factory_calls: list[dict[str, Any]] = []

        def pool_factory(conninfo: str, **kwargs: Any) -> FakePool:
            factory_calls.append({"conninfo": conninfo, **kwargs})
            return pool

        def saver_factory(
            source: object,
            *,
            allowed_modules: object,
        ) -> FakeSaver:
            events.append("saver_factory")
            assert source is connection
            assert allowed_modules == ()
            return saver

        async def readiness_probe(
            source: object,
            *,
            timeout: float,
        ) -> AgentCheckpointReadiness:
            events.append("probe")
            assert source is connection
            assert timeout == 4.0
            return _ready()

        result = await setup_command.setup_agent_checkpoint_schema(
            "postgresql://db/artifex",
            connect_timeout=8.0,
            probe_timeout=4.0,
            close_timeout=3.0,
            pool_factory=pool_factory,  # type: ignore[arg-type]
            saver_factory=saver_factory,  # type: ignore[arg-type]
            readiness_probe=readiness_probe,
        )

        assert result == _ready()
        assert saver.setup_calls == 1
        assert factory_calls == [
            {
                "conninfo": "postgresql://db/artifex",
                "min_size": 1,
                "max_size": 1,
                "timeout": 8.0,
            }
        ]
        assert pool.open_calls == [{"wait": True, "timeout": 8.0}]
        assert pool.close_calls == [{"timeout": 3.0}]
        assert events == [
            "open",
            "connection_enter",
            "lock",
            "saver_factory",
            "setup",
            "probe",
            "unlock",
            "connection_exit",
            "close",
        ]

    asyncio.run(run())


def test_setup_lock_contention_fails_before_setup_and_still_closes() -> None:
    async def run() -> None:
        events: list[str] = []
        connection = FakeConnection(events, lock_acquired=False)
        pool = FakePool(events, connection)
        saver_factory_called = False

        def saver_factory(*args: Any, **kwargs: Any) -> FakeSaver:
            nonlocal saver_factory_called
            saver_factory_called = True
            return FakeSaver(events)

        with pytest.raises(setup_command.AgentCheckpointSetupLockUnavailableError):
            await setup_command.setup_agent_checkpoint_schema(
                "postgresql://db/artifex",
                pool_factory=lambda *args, **kwargs: pool,  # type: ignore[arg-type]
                saver_factory=saver_factory,  # type: ignore[arg-type]
            )

        assert saver_factory_called is False
        assert "setup" not in events
        assert "unlock" not in events
        assert events == [
            "open",
            "connection_enter",
            "lock",
            "connection_exit",
            "close",
        ]

    asyncio.run(run())


def test_setup_failure_releases_lock_and_closes_pool() -> None:
    async def run() -> None:
        events: list[str] = []
        connection = FakeConnection(events)
        pool = FakePool(events, connection)
        saver = FakeSaver(events, setup_error=RuntimeError("migration failed"))

        with pytest.raises(RuntimeError, match="migration failed"):
            await setup_command.setup_agent_checkpoint_schema(
                "postgresql://db/artifex",
                pool_factory=lambda *args, **kwargs: pool,  # type: ignore[arg-type]
                saver_factory=lambda *args, **kwargs: saver,  # type: ignore[arg-type]
            )

        assert saver.setup_calls == 1
        assert "unlock" in events
        assert events[-2:] == ["connection_exit", "close"]

    asyncio.run(run())


def test_main_is_injectable_and_does_not_print_conninfo(
    capsys: pytest.CaptureFixture[str],
) -> None:
    calls: list[dict[str, Any]] = []

    async def setup_runner(conninfo: str, **kwargs: Any) -> AgentCheckpointReadiness:
        calls.append({"conninfo": conninfo, **kwargs})
        return _ready()

    result = setup_command.main(
        [
            "--connect-timeout-seconds",
            "9",
            "--probe-timeout-seconds",
            "4",
            "--close-timeout-seconds",
            "2",
        ],
        conninfo_loader=lambda: "postgresql://user:secret@db/artifex",
        setup_runner=setup_runner,
    )

    captured = capsys.readouterr()
    assert result == 0
    assert calls == [
        {
            "conninfo": "postgresql://user:secret@db/artifex",
            "connect_timeout": 9.0,
            "probe_timeout": 4.0,
            "close_timeout": 2.0,
        }
    ]
    assert captured.err == ""
    assert captured.out == (
        f"Agent checkpoint schema ready: version={AGENT_CHECKPOINT_SCHEMA_VERSION}\n"
    )
    assert "secret" not in captured.out


def test_main_reports_only_error_type(
    capsys: pytest.CaptureFixture[str],
) -> None:
    async def setup_runner(
        conninfo: str,
        **kwargs: Any,
    ) -> AgentCheckpointReadiness:
        del conninfo, kwargs
        raise RuntimeError("postgresql://user:secret@db/artifex")

    result = setup_command.main(
        [],
        conninfo_loader=lambda: "postgresql://user:secret@db/artifex",
        setup_runner=setup_runner,
    )

    captured = capsys.readouterr()
    assert result == 1
    assert captured.out == ""
    assert captured.err == "Agent checkpoint setup failed: RuntimeError\n"
    assert "secret" not in captured.err
