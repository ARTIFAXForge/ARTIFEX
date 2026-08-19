"""Provider-neutral Planner adapter over the existing StructuredLLMRuntime."""

from __future__ import annotations

import asyncio
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from typing import Any, Protocol

from openai import APIConnectionError, APIError, APITimeoutError, RateLimitError
from pydantic import ValidationError

from artifex.agent.contracts import (
    PlannerRequest,
    PlannerTurn,
    PlannerTurnKind,
)
from artifex.core.reasoning import ReasoningEffort
from artifex.llm import (
    LLMCapacityLimiter,
    LLMUsage,
    LLMUsageAccumulator,
    StructuredLLMRuntime,
    StructuredOutputError,
    StructuredOutputRetry,
    UnsupportedReasoningEffortError,
)
from artifex.llm.prompts.agent import (
    AGENT_PLANNER_INSTRUCTIONS,
    AGENT_PLANNER_PROMPT_VERSION,
    render_agent_planner_prompt,
)


@dataclass(frozen=True, slots=True)
class PlannedTurn:
    turn: PlannerTurn
    usage: LLMUsage
    model_name: str
    prompt_version: str = AGENT_PLANNER_PROMPT_VERSION


class AgentTurnPlanner(Protocol):
    async def plan(self, request: PlannerRequest) -> PlannedTurn: ...


class PlannerExecutionError(RuntimeError):
    """Expected Planner failure retaining usage already consumed."""

    def __init__(self, error_code: str, usage: LLMUsage) -> None:
        super().__init__(error_code)
        self.error_code = error_code
        self.usage = usage


class StructuredAgentTurnPlanner:
    """Run one bounded planning turn without exposing Provider SDK types."""

    def __init__(
        self,
        runtime: StructuredLLMRuntime,
        capacity_limiter: LLMCapacityLimiter,
        *,
        timeout_seconds: float = 60.0,
        retries: int = 1,
        model_settings: Mapping[str, Any] | None = None,
        reasoning_settings_factory: (
            Callable[[ReasoningEffort], Mapping[str, Any]] | None
        ) = None,
    ) -> None:
        if timeout_seconds <= 0:
            raise ValueError("planner timeout must be positive")
        if retries < 0:
            raise ValueError("planner retries cannot be negative")
        self._runtime = runtime
        self._capacity_limiter = capacity_limiter
        self._timeout_seconds = timeout_seconds
        self._retries = retries
        self._model_settings = dict(model_settings or {})
        self._reasoning_settings_factory = reasoning_settings_factory

    async def plan(self, request: PlannerRequest) -> PlannedTurn:
        expected_tools = {(tool.name, tool.version) for tool in request.tools}
        retries = min(self._retries, request.remaining_llm_requests - 1)
        usage = LLMUsageAccumulator()
        model_settings = dict(self._model_settings)
        if request.reasoning_effort is not None:
            if self._reasoning_settings_factory is None:
                raise PlannerExecutionError(
                    "PLANNER_REASONING_EFFORT_UNSUPPORTED",
                    LLMUsage(),
                )
            try:
                model_settings = dict(
                    self._reasoning_settings_factory(request.reasoning_effort)
                )
            except UnsupportedReasoningEffortError as error:
                raise PlannerExecutionError(
                    "PLANNER_REASONING_EFFORT_UNSUPPORTED",
                    LLMUsage(),
                ) from error

        def validate_tools(turn: PlannerTurn) -> PlannerTurn:
            if turn.kind is PlannerTurnKind.FINAL:
                return turn
            unknown = [
                f"{call.tool_name}@{call.tool_version}"
                for call in turn.tool_calls
                if (call.tool_name, call.tool_version) not in expected_tools
            ]
            if unknown:
                raise StructuredOutputRetry(
                    "Tool 不在当前精确版本目录中: " + ", ".join(unknown)
                )
            return turn

        try:
            async with self._capacity_limiter.semaphore:
                async with asyncio.timeout(self._timeout_seconds):
                    result = await self._runtime.run(
                        output_type=PlannerTurn,
                        instructions=AGENT_PLANNER_INSTRUCTIONS,
                        prompt=render_agent_planner_prompt(
                            request.model_dump(
                                mode="json",
                                exclude={"reasoning_effort"},
                            )
                        ),
                        output_validator=validate_tools,
                        retries=retries,
                        model_settings=model_settings,
                        usage=usage,
                    )
        except asyncio.CancelledError:
            raise
        except StructuredOutputError as error:
            raise PlannerExecutionError(
                "PLANNER_OUTPUT_INVALID",
                error.usage,
            ) from error
        except (StructuredOutputRetry, ValidationError) as error:
            raise PlannerExecutionError(
                "PLANNER_OUTPUT_INVALID",
                usage.snapshot(),
            ) from error
        except TimeoutError as error:
            raise PlannerExecutionError(
                "PLANNER_TIMEOUT",
                usage.snapshot(),
            ) from error
        except APIError as error:
            raise PlannerExecutionError(
                _provider_error_code(error),
                usage.snapshot(),
            ) from error
        return PlannedTurn(
            turn=result.output,
            usage=result.usage,
            model_name=result.model_name,
        )


def _provider_error_code(error: Exception) -> str:
    if isinstance(error, (TimeoutError, APITimeoutError)):
        return "PLANNER_TIMEOUT"
    if isinstance(error, RateLimitError):
        return "PLANNER_RATE_LIMITED"
    if isinstance(error, APIConnectionError):
        return "PLANNER_PROVIDER_UNAVAILABLE"
    return "PLANNER_PROVIDER_ERROR"


__all__ = [
    "AgentTurnPlanner",
    "PlannedTurn",
    "PlannerExecutionError",
    "StructuredAgentTurnPlanner",
]
