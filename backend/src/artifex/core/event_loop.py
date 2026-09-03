"""Event-loop factories shared by Windows operator entry points.

psycopg 的异步连接不能跑在 Windows 默认的 ProactorEventLoop 上（直接抛 InterfaceError）。
``artifex.main`` 一直自己切 Selector 策略，但 ``tools/`` 下的运维脚本（如 build_graph.py）
和 ``tests/integration`` 用裸 ``asyncio.run()``，在 Windows 上一律不可用。策略切换收口到
``ensure_selector_event_loop_policy``，并在导入 ``artifex`` 包时执行一次，所有入口共享；
Linux/macOS 上是空操作。
"""

from __future__ import annotations

import asyncio
import sys


def selector_loop_factory(
    *,
    use_subprocess: bool = False,
) -> asyncio.AbstractEventLoop:
    """Return the selector loop required by psycopg's async driver on Windows."""

    del use_subprocess
    return asyncio.SelectorEventLoop()


def ensure_selector_event_loop_policy() -> None:
    """Windows 上把默认事件循环策略切到 Selector；其他平台什么也不做。"""

    if sys.platform != "win32":
        return
    selector_policy = getattr(asyncio, "WindowsSelectorEventLoopPolicy", None)
    if selector_policy is None:
        return
    if isinstance(asyncio.get_event_loop_policy(), selector_policy):
        return
    asyncio.set_event_loop_policy(selector_policy())
