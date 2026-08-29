from __future__ import annotations

import asyncio
from unittest.mock import AsyncMock, MagicMock

from sqlalchemy.ext.asyncio import AsyncSession

from artifex.ioc.provider import AppProvider
from artifex.storage.postgres.post_commit import (
    add_post_commit_callback,
    add_rollback_callback,
)


def _provider_source():
    return AppProvider.provide_postgres_session.dependency_sources[0].source


def test_post_commit_callbacks_run_after_database_commit() -> None:
    events: list[str] = []
    rollback_cleanup = AsyncMock()
    session = MagicMock(spec=AsyncSession)
    session.info = {}

    async def commit() -> None:
        events.append("commit")

    async def cleanup() -> None:
        events.append("cleanup")

    session.commit = AsyncMock(side_effect=commit)
    session.rollback = AsyncMock()
    session.close = AsyncMock()
    generator = _provider_source()(AppProvider(), lambda: session)

    async def exercise() -> None:
        assert await anext(generator) is session
        add_post_commit_callback(session, cleanup)
        add_rollback_callback(session, rollback_cleanup)
        try:
            await generator.asend(None)
        except StopAsyncIteration:
            pass

    asyncio.run(exercise())

    assert events == ["commit", "cleanup"]
    session.rollback.assert_not_awaited()
    rollback_cleanup.assert_not_awaited()
    assert session.info == {}


def test_rollback_callbacks_run_after_request_exception_rollback() -> None:
    events: list[str] = []
    post_commit_cleanup = AsyncMock()
    session = MagicMock(spec=AsyncSession)
    session.info = {}
    session.commit = AsyncMock()

    async def rollback() -> None:
        events.append("rollback")

    async def rollback_cleanup() -> None:
        events.append("rollback_cleanup")

    session.rollback = AsyncMock(side_effect=rollback)
    session.close = AsyncMock()
    generator = _provider_source()(AppProvider(), lambda: session)

    async def exercise() -> None:
        assert await anext(generator) is session
        add_post_commit_callback(session, post_commit_cleanup)
        add_rollback_callback(session, rollback_cleanup)
        try:
            await generator.asend(RuntimeError("request failed"))
        except StopAsyncIteration:
            pass

    asyncio.run(exercise())

    session.commit.assert_not_awaited()
    session.rollback.assert_awaited_once_with()
    post_commit_cleanup.assert_not_awaited()
    assert events == ["rollback", "rollback_cleanup"]
    assert session.info == {}


def test_commit_failure_rolls_back_and_runs_rollback_callbacks() -> None:
    events: list[str] = []
    post_commit_cleanup = AsyncMock()
    session = MagicMock(spec=AsyncSession)
    session.info = {}

    async def commit() -> None:
        events.append("commit")
        raise RuntimeError("commit failed")

    async def rollback() -> None:
        events.append("rollback")

    async def rollback_cleanup() -> None:
        events.append("rollback_cleanup")

    session.commit = AsyncMock(side_effect=commit)
    session.rollback = AsyncMock(side_effect=rollback)
    session.close = AsyncMock()
    generator = _provider_source()(AppProvider(), lambda: session)

    async def exercise() -> None:
        assert await anext(generator) is session
        add_post_commit_callback(session, post_commit_cleanup)
        add_rollback_callback(session, rollback_cleanup)
        try:
            await generator.asend(None)
        except RuntimeError as error:
            assert str(error) == "commit failed"
        else:
            raise AssertionError("commit failure was not propagated")

    asyncio.run(exercise())

    post_commit_cleanup.assert_not_awaited()
    session.rollback.assert_awaited_once_with()
    assert events == ["commit", "rollback", "rollback_cleanup"]
    assert session.info == {}
    session.close.assert_awaited_once_with()
