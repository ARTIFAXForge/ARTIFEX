"""Process-wide capacity guard shared by ARTIFEX LLM workflows."""

from __future__ import annotations

import asyncio


class LLMCapacityLimiter:
    """Own the app-scope semaphore configured by ``ARTIFEX_LLM_CONCURRENCY``."""

    def __init__(self, capacity: int) -> None:
        if capacity < 1:
            raise ValueError("LLM capacity must be positive")
        self.capacity = capacity
        self.semaphore = asyncio.Semaphore(capacity)


__all__ = ["LLMCapacityLimiter"]
