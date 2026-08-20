from __future__ import annotations

import asyncio
from contextlib import suppress
from typing import Any


async def wait_for_event(event: asyncio.Event, *, timeout: float) -> bool:
    """Wait until ``event`` is set, returning false when ``timeout`` expires."""

    try:
        await asyncio.wait_for(event.wait(), timeout=timeout)
    except TimeoutError:
        return False
    return True


async def cancel_and_wait(task: asyncio.Task[Any]) -> None:
    """Cancel a background task and consume only its cancellation outcome."""

    task.cancel()
    with suppress(asyncio.CancelledError):
        await task


__all__ = ["cancel_and_wait", "wait_for_event"]
