from __future__ import annotations

import asyncio


async def wait_for_event(event: asyncio.Event, *, timeout: float) -> bool:
    """Wait until ``event`` is set, returning false when ``timeout`` expires."""

    try:
        await asyncio.wait_for(event.wait(), timeout=timeout)
    except TimeoutError:
        return False
    return True


__all__ = ["wait_for_event"]
