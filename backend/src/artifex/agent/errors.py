"""Stable errors exposed by the in-process Agent foundation."""

from __future__ import annotations


class AgentFoundationError(RuntimeError):
    """Base error carrying a stable machine-readable code."""

    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code


class DecisionSourceDisabledError(AgentFoundationError):
    def __init__(self, source: str) -> None:
        super().__init__(
            "DECISION_SOURCE_DISABLED",
            f"Decision source is not enabled: {source}",
        )


class DecisionIntegrityError(AgentFoundationError):
    def __init__(self, message: str) -> None:
        super().__init__("DECISION_BINDING_INVALID", message)


class ToolRegistrationError(AgentFoundationError):
    pass


class ToolNotFoundError(AgentFoundationError):
    def __init__(self, name: str, version: str) -> None:
        super().__init__(
            "TOOL_NOT_FOUND",
            f"Tool is not registered: {name}@{version}",
        )


__all__ = [
    "AgentFoundationError",
    "DecisionIntegrityError",
    "DecisionSourceDisabledError",
    "ToolNotFoundError",
    "ToolRegistrationError",
]
