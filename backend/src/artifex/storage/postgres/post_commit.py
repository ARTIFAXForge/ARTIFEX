from __future__ import annotations

from collections.abc import Awaitable, Callable
from inspect import isawaitable

from loguru import logger
from sqlalchemy.ext.asyncio import AsyncSession


POST_COMMIT_CALLBACKS_KEY = "artifex_post_commit_callbacks"
ROLLBACK_CALLBACKS_KEY = "artifex_rollback_callbacks"
PostCommitCallback = Callable[[], Awaitable[None] | None]
RollbackCallback = Callable[[], Awaitable[None] | None]


def add_post_commit_callback(
    session: AsyncSession,
    callback: PostCommitCallback,
) -> None:
    callbacks = session.info.setdefault(POST_COMMIT_CALLBACKS_KEY, [])
    if not isinstance(callbacks, list):
        raise RuntimeError("Post-commit callback state is invalid")
    callbacks.append(callback)


def discard_post_commit_callbacks(session: AsyncSession) -> None:
    session.info.pop(POST_COMMIT_CALLBACKS_KEY, None)


def add_rollback_callback(
    session: AsyncSession,
    callback: RollbackCallback,
) -> None:
    callbacks = session.info.setdefault(ROLLBACK_CALLBACKS_KEY, [])
    if not isinstance(callbacks, list):
        raise RuntimeError("Rollback callback state is invalid")
    callbacks.append(callback)


def discard_rollback_callbacks(session: AsyncSession) -> None:
    session.info.pop(ROLLBACK_CALLBACKS_KEY, None)


async def run_post_commit_callbacks(session: AsyncSession) -> None:
    callbacks = session.info.pop(POST_COMMIT_CALLBACKS_KEY, [])
    if not isinstance(callbacks, list):
        raise RuntimeError("Post-commit callback state is invalid")
    for callback in callbacks:
        try:
            result = callback()
            if isawaitable(result):
                await result
        except Exception as error:
            logger.opt(exception=error).error("Post-commit cleanup failed")


async def run_rollback_callbacks(session: AsyncSession) -> None:
    callbacks = session.info.pop(ROLLBACK_CALLBACKS_KEY, [])
    if not isinstance(callbacks, list):
        raise RuntimeError("Rollback callback state is invalid")
    for callback in callbacks:
        try:
            result = callback()
            if isawaitable(result):
                await result
        except Exception as error:
            logger.opt(exception=error).error("Rollback cleanup failed")


__all__ = [
    "PostCommitCallback",
    "RollbackCallback",
    "add_post_commit_callback",
    "add_rollback_callback",
    "discard_post_commit_callbacks",
    "discard_rollback_callbacks",
    "run_post_commit_callbacks",
    "run_rollback_callbacks",
]
