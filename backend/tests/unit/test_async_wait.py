from __future__ import annotations

import asyncio

from artifex.core.async_wait import cancel_and_wait, wait_for_event


def test_wait_for_event_returns_false_after_timeout() -> None:
    async def run() -> bool:
        return await wait_for_event(asyncio.Event(), timeout=0)

    assert asyncio.run(run()) is False


def test_wait_for_event_returns_true_when_event_is_set() -> None:
    async def run() -> bool:
        event = asyncio.Event()
        event.set()
        return await wait_for_event(event, timeout=1)

    assert asyncio.run(run()) is True


def test_wait_for_event_propagates_cancellation() -> None:
    async def run() -> None:
        task = asyncio.create_task(wait_for_event(asyncio.Event(), timeout=60))
        await asyncio.sleep(0)
        task.cancel()

        try:
            await task
        except asyncio.CancelledError:
            return
        raise AssertionError("wait_for_event swallowed task cancellation")

    asyncio.run(run())


def test_cancel_and_wait_consumes_task_cancellation() -> None:
    async def run() -> bool:
        task = asyncio.create_task(asyncio.sleep(60))
        await asyncio.sleep(0)

        await cancel_and_wait(task)

        return task.cancelled()

    assert asyncio.run(run()) is True


def test_cancel_and_wait_preserves_non_cancellation_failure() -> None:
    async def fail() -> None:
        raise RuntimeError("background failure")

    async def run() -> None:
        task = asyncio.create_task(fail())
        await asyncio.sleep(0)
        await cancel_and_wait(task)

    try:
        asyncio.run(run())
    except RuntimeError as error:
        assert str(error) == "background failure"
    else:
        raise AssertionError("cancel_and_wait swallowed a background task failure")
