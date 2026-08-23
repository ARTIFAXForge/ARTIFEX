"""Single-session conversation context used by the Agent planner."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Literal

ContextRole = Literal["user", "assistant", "system"]
CONTEXT_TOKEN_BUDGET = 12_000
RECENT_CONTEXT_TOKEN_BUDGET = 3_000


@dataclass(frozen=True, slots=True)
class ContextMessage:
    sequence: int
    role: ContextRole
    text: str
    token_count: int

    def model_dump(self) -> dict[str, object]:
        return {"sequence": self.sequence, "role": self.role, "text": self.text, "token_count": self.token_count}


def estimate_tokens(text: str) -> int:
    return max(1, (len(text) + 3) // 4)


def bounded_context(messages: tuple[ContextMessage, ...], *, max_tokens: int = CONTEXT_TOKEN_BUDGET) -> tuple[ContextMessage, ...]:
    """Keep newest complete messages and mark omitted history explicitly."""
    if max_tokens <= 0:
        return ()
    selected: list[ContextMessage] = []
    used = 0
    for message in reversed(messages):
        if used + message.token_count > max_tokens:
            break
        selected.append(message)
        used += message.token_count
    selected.reverse()
    omitted = len(messages) - len(selected)
    if omitted <= 0:
        return tuple(selected)
    summary = ContextMessage(
        sequence=messages[0].sequence,
        role="system",
        text=f"[Earlier conversation compacted: {omitted} messages omitted]",
        token_count=estimate_tokens(f"{omitted} messages omitted"),
    )
    return (summary, *selected)


__all__ = ["CONTEXT_TOKEN_BUDGET", "RECENT_CONTEXT_TOKEN_BUDGET", "ContextMessage", "bounded_context", "estimate_tokens"]
