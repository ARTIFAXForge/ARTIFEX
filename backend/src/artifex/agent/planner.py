"""Provider-neutral Planner adapter over the existing StructuredLLMRuntime."""

from __future__ import annotations

import asyncio
from collections.abc import Callable, Mapping
from dataclasses import dataclass
import re
from typing import Any, Protocol

from openai import (
    APIConnectionError,
    APIError,
    APIResponseValidationError,
    APITimeoutError,
    RateLimitError,
)
from loguru import logger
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
            logger.error(
                "Agent Planner provider error: run_id={} request_id={} stage={} "
                "provider={} model={} base_url={} timeout_seconds={} "
                "output_strategy={} request_capabilities={} "
                "tools_requested={} tool_choice={} response_format={} "
                "status_code={} error_type={} provider_code={} provider_type={} "
                "param={} provider_request_id={} summary={}",
                request.run_id,
                request.request_id or "<missing>",
                _provider_failure_stage(error),
                _runtime_value(self._runtime, "provider"),
                _runtime_value(self._runtime, "model_name"),
                _safe_base_url(_runtime_value(self._runtime, "base_url")),
                _runtime_value(self._runtime, "timeout_seconds") or "<unknown>",
                _runtime_value(self._runtime, "output_strategy"),
                _safe_runtime_capabilities(self._runtime),
                len(request.tools),
                "none",
                _runtime_response_format(self._runtime),
                _provider_status_code(error) or "<missing>",
                type(error).__name__,
                _safe_provider_field(error, "code") or "<missing>",
                _safe_provider_field(error, "type") or "<missing>",
                _safe_provider_field(error, "param") or "<missing>",
                _provider_request_id(error) or "<missing>",
                _safe_provider_error_summary(error),
            )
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
    if isinstance(error, APIResponseValidationError):
        return "PLANNER_PROVIDER_RESPONSE_INVALID"
    return "PLANNER_PROVIDER_ERROR"


def _provider_failure_stage(error: Exception) -> str:
    if isinstance(error, APIResponseValidationError):
        return "provider_response_validation"
    return "provider_request"


def _runtime_value(runtime: object, name: str) -> object:
    return getattr(runtime, name, "<unknown>")


def _safe_base_url(value: object) -> str:
    if not isinstance(value, str) or not value:
        return "<unknown>"
    # The configured URL is not expected to contain credentials, but keep the
    # diagnostic safe if a deployment accidentally includes userinfo/query data.
    value = re.sub(r"(?i)(https?://)([^/@]+):([^/@]+)@", r"\1<redacted>@", value)
    value = value.split("?", 1)[0].split("#", 1)[0]
    return value[:240]


def _safe_runtime_capabilities(runtime: object) -> str:
    capabilities = getattr(runtime, "request_capabilities", None)
    if capabilities is None:
        return "<unknown>"
    values = {
        name: getattr(capabilities, name)
        for name in (
            "max_tokens_parameter",
            "reasoning_enabled_by_default",
            "reasoning_can_be_disabled",
            "reasoning_effort_parameter",
            "system_prompt_role",
        )
        if hasattr(capabilities, name)
    }
    return str(values)[:500]


def _runtime_response_format(runtime: object) -> str:
    return (
        '{"type":"json_object"}'
        if getattr(runtime, "output_strategy", None) == "json_object"
        else "prompted_json"
    )


def _provider_request_id(error: Exception) -> str | None:
    request_id = getattr(error, "request_id", None)
    if isinstance(request_id, str) and request_id.strip():
        return request_id.strip()[:160]
    response = getattr(error, "response", None)
    headers = getattr(response, "headers", None)
    if headers is not None:
        for name in ("x-request-id", "request-id"):
            value = headers.get(name)
            if isinstance(value, str) and value.strip():
                return value.strip()[:160]
    return None


def _provider_status_code(error: Exception) -> int | None:
    value = getattr(error, "status_code", None)
    return value if isinstance(value, int) else None


def _safe_provider_field(error: Exception, name: str) -> str | None:
    value = getattr(error, name, None)
    if not isinstance(value, str) or not value.strip():
        return None
    return _redact_provider_text(value.strip())[:120]


def _safe_provider_error_summary(error: Exception) -> str:
    body = getattr(error, "body", None)
    if isinstance(body, Mapping):
        selected = {
            key: body[key]
            for key in ("message", "error", "code", "type", "param")
            if key in body
        }
        message = str(selected or body)
    elif isinstance(body, str) and body.strip():
        message = body
    else:
        message = str(error).strip()
    message = _redact_provider_text(message)
    message = re.sub(r"\s+", " ", message)
    return message[:500] or "<empty>"


def _redact_provider_text(value: str) -> str:
    value = re.sub(r"(?i)(bearer\s+)[^\s,;]+", r"\1<redacted>", value)
    value = re.sub(r"\bsk-[A-Za-z0-9_-]{12,}\b", "sk-<redacted>", value)
    return value


__all__ = [
    "AgentTurnPlanner",
    "PlannedTurn",
    "PlannerExecutionError",
    "StructuredAgentTurnPlanner",
]
