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


async def wait_for_any_event(
    stop_event: asyncio.Event,
    wakeup_event: asyncio.Event | None,
    *,
    timeout: float,
) -> bool:
    """Wait until either ``stop_event`` or ``wakeup_event`` fires, or ``timeout`` expires.

    When ``wakeup_event`` is ``None`` (for example, in unit tests constructing a worker via
    ``object.__new__``), falls back cleanly to waiting on ``stop_event`` alone.
    """
    if wakeup_event is None:
        return await wait_for_event(stop_event, timeout=timeout)
    if stop_event.is_set():
        return True
    if wakeup_event.is_set():
        wakeup_event.clear()
        return True

    stop_task = asyncio.create_task(stop_event.wait())
    wake_task = asyncio.create_task(wakeup_event.wait())
    try:
        done, pending = await asyncio.wait(
            (stop_task, wake_task),
            timeout=timeout,
            return_when=asyncio.FIRST_COMPLETED,
        )
        for task in pending:
            task.cancel()
            with suppress(asyncio.CancelledError):
                await task
        if wake_task in done and not stop_event.is_set():
            wakeup_event.clear()
        return bool(done)
    except BaseException:
        for task in (stop_task, wake_task):
            if not task.done():
                task.cancel()
                with suppress(asyncio.CancelledError):
                    await task
        raise


async def cancel_and_wait(task: asyncio.Task[Any]) -> None:
    """Cancel a background task and consume only its cancellation outcome."""

    task.cancel()
    with suppress(asyncio.CancelledError):
        await task


__all__ = ["cancel_and_wait", "wait_for_any_event", "wait_for_event"]
