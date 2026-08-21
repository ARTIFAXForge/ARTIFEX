from __future__ import annotations

from collections.abc import Set


def jaccard_similarity(left: Set[str], right: Set[str]) -> float:
    """Return set intersection over union, treating two empty sets as equal."""

    union = left | right
    return len(left & right) / len(union) if union else 1.0


__all__ = ["jaccard_similarity"]
