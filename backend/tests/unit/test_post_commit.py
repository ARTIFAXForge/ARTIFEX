from __future__ import annotations

import asyncio
from unittest.mock import AsyncMock, MagicMock

from sqlalchemy.ext.asyncio import AsyncSession

from artifex.ioc.provider import AppProvider
from artifex.storage.postgres.post_commit import add_post_commit_callback


def _provider_source():
    return AppProvider.provide_postgres_session.dependency_sources[0].source


def test_post_commit_callbacks_run_after_database_commit() -> None:
    events: list[str] = []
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
        try:
            await generator.asend(None)
        except StopAsyncIteration:
            pass

    asyncio.run(exercise())

    assert events == ["commit", "cleanup"]
    session.rollback.assert_not_awaited()


def test_post_commit_callbacks_are_discarded_on_rollback() -> None:
    cleanup = AsyncMock()
    session = MagicMock(spec=AsyncSession)
    session.info = {}
    session.commit = AsyncMock()
    session.rollback = AsyncMock()
    session.close = AsyncMock()
    generator = _provider_source()(AppProvider(), lambda: session)

    async def exercise() -> None:
        assert await anext(generator) is session
        add_post_commit_callback(session, cleanup)
        try:
            await generator.asend(RuntimeError("request failed"))
        except StopAsyncIteration:
            pass

    asyncio.run(exercise())

    session.commit.assert_not_awaited()
    session.rollback.assert_awaited_once_with()
    cleanup.assert_not_awaited()


def test_post_commit_callbacks_do_not_run_when_commit_fails() -> None:
    cleanup = AsyncMock()
    session = MagicMock(spec=AsyncSession)
    session.info = {}
    session.commit = AsyncMock(side_effect=RuntimeError("commit failed"))
    session.rollback = AsyncMock()
    session.close = AsyncMock()
    generator = _provider_source()(AppProvider(), lambda: session)

    async def exercise() -> None:
        assert await anext(generator) is session
        add_post_commit_callback(session, cleanup)
        try:
            await generator.asend(None)
        except RuntimeError as error:
            assert str(error) == "commit failed"
        else:
            raise AssertionError("commit failure was not propagated")

    asyncio.run(exercise())

    cleanup.assert_not_awaited()
    session.close.assert_awaited_once_with()
