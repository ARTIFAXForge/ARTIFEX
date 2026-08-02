from __future__ import annotations

import asyncio

import pytest

from artifex.storage.postgres.skill_resolution import (
    SkillResolutionRunLock,
    SkillResolutionRunLockLostError,
)


class FakeConnection:
    def __init__(self, scalar_values: list[object]) -> None:
        self.scalar_values = scalar_values
        self.statements: list[str] = []
        self.commit_count = 0
        self.close_count = 0
        self.invalidated = False
        self.closed = False

    async def scalar(self, statement):
        self.statements.append(str(statement))
        return self.scalar_values.pop(0)

    async def commit(self) -> None:
        self.commit_count += 1

    async def invalidate(self) -> None:
        self.invalidated = True
        self.closed = True

    async def close(self) -> None:
        self.close_count += 1
        self.closed = True


class FakeEngine:
    def __init__(self, connection: FakeConnection) -> None:
        self.connection = connection

    async def connect(self) -> FakeConnection:
        return self.connection


class BlockingAcquireConnection(FakeConnection):
    def __init__(self) -> None:
        super().__init__([])
        self.acquire_started = asyncio.Event()

    async def scalar(self, statement):
        self.statements.append(str(statement))
        self.acquire_started.set()
        await asyncio.Event().wait()
        raise AssertionError("unreachable")


def test_session_run_lock_ends_transactions_and_explicitly_unlocks() -> None:
    connection = FakeConnection([True, 4321, True, True])
    lock = SkillResolutionRunLock(FakeEngine(connection))  # type: ignore[arg-type]

    async def exercise() -> int:
        async with lock.try_acquire() as lease:
            assert lease is not None
            assert connection.commit_count == 1
            await lease.assert_owned()
            assert connection.commit_count == 2
            return lease.backend_pid

    assert asyncio.run(exercise()) == 4321
    assert connection.commit_count == 3
    assert connection.invalidated is False
    assert connection.close_count == 1
    assert "pg_try_advisory_lock" in connection.statements[0]
    assert "pg_advisory_unlock" in connection.statements[-1]


def test_busy_session_run_lock_does_not_attempt_unlock() -> None:
    connection = FakeConnection([False, 4321])
    lock = SkillResolutionRunLock(FakeEngine(connection))  # type: ignore[arg-type]

    async def exercise() -> None:
        async with lock.try_acquire() as lease:
            assert lease is None

    asyncio.run(exercise())

    assert connection.commit_count == 1
    assert all("pg_advisory_unlock" not in value for value in connection.statements)
    assert connection.close_count == 1


def test_failed_explicit_unlock_invalidates_physical_connection() -> None:
    connection = FakeConnection([True, 4321, False])
    lock = SkillResolutionRunLock(FakeEngine(connection))  # type: ignore[arg-type]

    async def exercise() -> None:
        async with lock.try_acquire() as lease:
            assert lease is not None

    with pytest.raises(SkillResolutionRunLockLostError, match="显式释放前已丢失"):
        asyncio.run(exercise())

    assert connection.invalidated is True
    assert connection.closed is True


def test_lost_lease_is_not_masked_by_a_second_unlock_attempt() -> None:
    connection = FakeConnection([True, 4321, False])
    lock = SkillResolutionRunLock(FakeEngine(connection))  # type: ignore[arg-type]

    async def exercise() -> None:
        async with lock.try_acquire() as lease:
            assert lease is not None
            await lease.assert_owned()

    with pytest.raises(SkillResolutionRunLockLostError, match="所有权已丢失"):
        asyncio.run(exercise())

    assert connection.invalidated is True
    assert sum("pg_advisory_unlock" in value for value in connection.statements) == 0


def test_cancellation_during_uncertain_acquire_invalidates_connection() -> None:
    connection = BlockingAcquireConnection()
    lock = SkillResolutionRunLock(FakeEngine(connection))  # type: ignore[arg-type]

    async def exercise() -> None:
        async def acquire() -> None:
            async with lock.try_acquire():
                raise AssertionError("lock acquisition should still be blocked")

        task = asyncio.create_task(acquire())
        await asyncio.wait_for(connection.acquire_started.wait(), timeout=1)
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task

    asyncio.run(exercise())

    assert connection.invalidated is True
    assert connection.closed is True
