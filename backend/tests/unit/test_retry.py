from datetime import timedelta

import pytest

from artifex.core.retry import capped_exponential_backoff


def test_capped_exponential_backoff_grows_and_caps() -> None:
    assert capped_exponential_backoff(
        base_seconds=2,
        maximum_seconds=10,
        retry_count=0,
    ) == timedelta(seconds=2)
    assert capped_exponential_backoff(
        base_seconds=2,
        maximum_seconds=10,
        retry_count=2,
    ) == timedelta(seconds=8)
    assert capped_exponential_backoff(
        base_seconds=2,
        maximum_seconds=10,
        retry_count=4,
    ) == timedelta(seconds=10)


@pytest.mark.parametrize(
    ("base_seconds", "maximum_seconds", "retry_count"),
    ((0, 10, 0), (2, 1, 0), (2, 10, -1)),
)
def test_capped_exponential_backoff_rejects_invalid_configuration(
    base_seconds: float,
    maximum_seconds: float,
    retry_count: int,
) -> None:
    with pytest.raises(ValueError):
        capped_exponential_backoff(
            base_seconds=base_seconds,
            maximum_seconds=maximum_seconds,
            retry_count=retry_count,
        )
