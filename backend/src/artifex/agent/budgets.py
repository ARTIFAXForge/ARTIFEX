"""Deterministic logical budgets for the Agent query loop."""

from __future__ import annotations

from dataclasses import dataclass
from enum import StrEnum

from artifex.agent.contracts import AgentBudget, BudgetState
from artifex.llm import LLMUsage


class BudgetLimit(StrEnum):
    TURNS = "turns"
    LLM_REQUESTS = "llm_requests"
    TOOL_CALLS = "tool_calls"
    REPEATED_ACTION = "repeated_action"


@dataclass(frozen=True, slots=True)
class BudgetReservation:
    state: BudgetState
    exhausted: BudgetLimit | None = None


def before_planner(
    limits: AgentBudget,
    state: BudgetState,
) -> BudgetLimit | None:
    if state.turns >= limits.max_turns:
        return BudgetLimit.TURNS
    if state.llm_requests >= limits.max_llm_requests:
        return BudgetLimit.LLM_REQUESTS
    return None


def record_planner_usage(state: BudgetState, usage: LLMUsage) -> BudgetState:
    counters = {
        "requests": usage.requests,
        "input_tokens": usage.input_tokens,
        "output_tokens": usage.output_tokens,
    }
    if any(
        not isinstance(value, int) or isinstance(value, bool) or value < 0
        for value in counters.values()
    ):
        raise ValueError("Planner usage counters must be non-negative integers")
    return BudgetState.model_validate(
        {
            **state.model_dump(mode="python"),
            "turns": state.turns + 1,
            "llm_requests": state.llm_requests + usage.requests,
            "input_tokens": state.input_tokens + usage.input_tokens,
            "output_tokens": state.output_tokens + usage.output_tokens,
        }
    )


def after_planner(
    limits: AgentBudget,
    state: BudgetState,
) -> BudgetLimit | None:
    if state.llm_requests > limits.max_llm_requests:
        return BudgetLimit.LLM_REQUESTS
    return None


def reserve_tool_call(
    limits: AgentBudget,
    state: BudgetState,
    signature: str,
    *,
    tool_key: str,
    max_calls_for_tool: int,
) -> BudgetReservation:
    if state.tool_calls >= limits.max_tool_calls:
        return BudgetReservation(state=state, exhausted=BudgetLimit.TOOL_CALLS)
    current_count = state.signature_counts.get(signature, 0)
    if current_count >= limits.max_repeated_action:
        return BudgetReservation(state=state, exhausted=BudgetLimit.REPEATED_ACTION)
    current_tool_count = state.tool_counts.get(tool_key, 0)
    if current_tool_count >= max_calls_for_tool:
        return BudgetReservation(state=state, exhausted=BudgetLimit.TOOL_CALLS)
    signature_counts = dict(state.signature_counts)
    signature_counts[signature] = current_count + 1
    tool_counts = dict(state.tool_counts)
    tool_counts[tool_key] = current_tool_count + 1
    return BudgetReservation(
        state=state.model_copy(
            update={
                "tool_calls": state.tool_calls + 1,
                "signature_counts": signature_counts,
                "tool_counts": tool_counts,
            }
        )
    )


__all__ = [
    "BudgetLimit",
    "BudgetReservation",
    "after_planner",
    "before_planner",
    "record_planner_usage",
    "reserve_tool_call",
]
