"""Provider-neutral reasoning controls shared by LLM and Agent contracts."""

from enum import StrEnum


class ReasoningEffort(StrEnum):
    """Canonical reasoning levels in ascending order.

    A Provider/model advertises an exact subset of these values.  Callers must
    never silently clamp an unsupported level to a different one.
    """

    OFF = "off"
    MINIMAL = "minimal"
    LOW = "low"
    MEDIUM = "medium"
    HIGH = "high"
    XHIGH = "xhigh"
    MAX = "max"


__all__ = ["ReasoningEffort"]
