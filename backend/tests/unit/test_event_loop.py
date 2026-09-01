from __future__ import annotations

import asyncio

from artifex.core.event_loop import selector_loop_factory


def test_selector_loop_factory_returns_selector_loop() -> None:
    loop = selector_loop_factory(use_subprocess=True)
    try:
        assert isinstance(loop, asyncio.SelectorEventLoop)
    finally:
        loop.close()
