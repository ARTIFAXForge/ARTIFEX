"""Event-loop factories shared by Windows operator entry points."""

from __future__ import annotations

import asyncio


def selector_loop_factory(
    *,
    use_subprocess: bool = False,
) -> asyncio.AbstractEventLoop:
    """Return the selector loop required by psycopg's async driver on Windows."""

    del use_subprocess
    return asyncio.SelectorEventLoop()
