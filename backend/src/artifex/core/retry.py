from __future__ import annotations

from datetime import timedelta


def capped_exponential_backoff(
    *,
    base_seconds: float,
    maximum_seconds: float,
    retry_count: int,
) -> timedelta:
    """Return ``base * 2**retry_count`` capped at the configured maximum."""

    if base_seconds <= 0:
        raise ValueError("base_seconds must be positive")
    if maximum_seconds < base_seconds:
        raise ValueError("maximum_seconds cannot be smaller than base_seconds")
    if retry_count < 0:
        raise ValueError("retry_count cannot be negative")
    return timedelta(
        seconds=min(base_seconds * (2**retry_count), maximum_seconds)
    )


__all__ = ["capped_exponential_backoff"]
