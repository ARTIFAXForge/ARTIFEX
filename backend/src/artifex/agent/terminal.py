"""Deterministic terminal-state decisions for the Agent Runtime."""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from artifex.agent.contracts import ObservationStatus, TerminalReason


class TerminalTransitionError(ValueError):
    """A requested terminal transition contradicts durable runtime facts."""


def validate_terminal_transition(
    current_status: str,
    requested_status: str,
    facts: Mapping[str, Any],
) -> None:
    """Reject unsafe terminal transitions at the runtime boundary.

    This is deliberately small and fact-based; the PostgreSQL settlement
    contract remains the final persistence authority.
    """

    if requested_status != TerminalReason.COMPLETED.value:
        return
    if current_status in {
        TerminalReason.FAILED.value,
        TerminalReason.WAITING_INPUT.value,
        "waiting_decision",
    }:
        raise TerminalTransitionError(
            f"{current_status} cannot transition to completed without recovery"
        )
    resolved = resolve_terminal_state(facts, proposed_final_response="runtime")
    if resolved["terminal_reason"] != TerminalReason.COMPLETED.value:
        raise TerminalTransitionError(
            "runtime facts do not permit completed terminal state"
        )


def resolve_terminal_state(
    state: Mapping[str, Any],
    *,
    proposed_final_response: str | None = None,
) -> dict[str, Any]:
    """Resolve a terminal boundary from durable Runtime facts.

    Planner prose is only a proposed response.  A failed/denied/invalid
    observation, pending input, or pending approval remains authoritative even
    when the Planner emits a ``final`` turn after it.
    """

    if state.get("pending_action") is not None:
        return {
            "terminal_reason": None,
            "final_response": None,
            "error_code": None,
        }
    if state.get("pending_input") is not None:
        return {
            "terminal_reason": TerminalReason.WAITING_INPUT.value,
            "final_response": None,
            "error_code": None,
        }

    observations = [
        item if isinstance(item, Mapping) else {}
        for item in state.get("observations", [])
    ]
    # Observations are an append-only history.  Only the latest observation
    # represents the current tool boundary: an old approval wait must not
    # strand a run after the approved invocation has succeeded, and a later
    # successful retry is allowed to recover a transient failure.
    latest = observations[-1] if observations else None
    if latest is not None and latest.get("status") in {
        ObservationStatus.FAILED.value,
        ObservationStatus.DENIED.value,
        ObservationStatus.INVALID.value,
    }:
        return {
            "terminal_reason": TerminalReason.FAILED.value,
            "final_response": None,
            "error_code": latest.get("error_code") or "AGENT_TOOL_RESULT_BLOCKED",
        }

    if latest is not None and latest.get("status") in {
        ObservationStatus.WAITING_HUMAN.value,
        ObservationStatus.WAITING_AI.value,
    }:
        reason = (
            TerminalReason.WAITING_HUMAN.value
            if latest.get("status") == ObservationStatus.WAITING_HUMAN.value
            else TerminalReason.WAITING_AI.value
        )
        return {"terminal_reason": reason, "final_response": None, "error_code": None}

    response = proposed_final_response.strip() if isinstance(proposed_final_response, str) else ""
    if not response:
        return {
            "terminal_reason": TerminalReason.FAILED.value,
            "final_response": None,
            "error_code": "AGENT_COMPLETION_BOUNDARY_INVALID",
        }
    return {
        "terminal_reason": TerminalReason.COMPLETED.value,
        "final_response": response,
        "error_code": None,
    }


__all__ = [
    "TerminalTransitionError",
    "resolve_terminal_state",
    "validate_terminal_transition",
]
