from __future__ import annotations

import asyncio

from artifex.core.event_loop import (
    ensure_selector_event_loop_policy,
    selector_loop_factory,
)


def test_selector_loop_factory_returns_selector_loop() -> None:
    loop = selector_loop_factory(use_subprocess=True)
    try:
        assert isinstance(loop, asyncio.SelectorEventLoop)
    finally:
        loop.close()


def test_ensure_selector_policy_is_idempotent_and_platform_aware() -> None:
    import asyncio
    import sys

    before = asyncio.get_event_loop_policy()
    ensure_selector_event_loop_policy()
    ensure_selector_event_loop_policy()
    after = asyncio.get_event_loop_policy()
    if sys.platform == "win32":
        assert isinstance(after, asyncio.WindowsSelectorEventLoopPolicy)
        # 第二次调用不能再换一个新策略对象
        ensure_selector_event_loop_policy()
        assert asyncio.get_event_loop_policy() is after
    else:
        assert after is before
