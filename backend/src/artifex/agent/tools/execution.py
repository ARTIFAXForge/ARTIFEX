"""Single-call Tool pipeline with mandatory input, admission, and output checks."""

from __future__ import annotations

import asyncio
from typing import TYPE_CHECKING

from pydantic import BaseModel, ValidationError

from artifex.agent.contracts import (
    AdmissionRoute,
    ObservationStatus,
    ProposedToolCall,
    ToolExecutionContext,
    ToolObservation,
)
from artifex.agent.digest import tool_input_digest
from artifex.agent.errors import ToolNotFoundError
from artifex.agent.tools.registry import ToolRegistry

if TYPE_CHECKING:
    from artifex.agent.permissions.admission import ToolAdmissionService


class ToolCallPipeline:
    """Execute only R0/R1 calls; surface R2 as a durable-wait boundary."""

    def __init__(
        self,
        registry: ToolRegistry,
        admission: ToolAdmissionService,
    ) -> None:
        self._registry = registry
        self._admission = admission

    async def execute(
        self,
        call: ProposedToolCall,
        *,
        context: ToolExecutionContext,
    ) -> ToolObservation:
        try:
            call = ProposedToolCall.model_validate(call.model_dump(mode="python"))
            input_digest = tool_input_digest(
                {
                    "tool_name": call.tool_name,
                    "tool_version": call.tool_version,
                    "arguments": call.arguments,
                }
            )
        except (TypeError, ValueError):
            return _error_observation(
                call,
                ObservationStatus.INVALID,
                "TOOL_INPUT_INVALID",
                "Tool input is not canonical JSON",
                None,
            )
        try:
            tool = self._registry.resolve(call.tool_name, call.tool_version)
        except ToolNotFoundError:
            return _error_observation(
                call,
                ObservationStatus.INVALID,
                "TOOL_NOT_FOUND",
                "Tool name and version are not registered",
                input_digest,
            )

        try:
            value = tool.spec.input_model.model_validate(
                call.arguments,
                extra="forbid",
            )
        except ValidationError:
            return _error_observation(
                call,
                ObservationStatus.INVALID,
                "TOOL_INPUT_INVALID",
                "Tool input does not match the registered Schema",
                input_digest,
            )

        decision = await self._admission.decide(tool, value, context=context)
        if decision.route is AdmissionRoute.DENY:
            return _error_observation(
                call,
                ObservationStatus.DENIED,
                decision.error_code or "TOOL_DENIED",
                decision.reason or "Tool admission denied",
                input_digest,
            )
        if decision.route is AdmissionRoute.REQUIRE_HUMAN:
            return _error_observation(
                call,
                ObservationStatus.WAITING_HUMAN,
                "HUMAN_DECISION_REQUIRED",
                "The exact Tool call requires a formal Human decision",
                input_digest,
            )
        if decision.route is AdmissionRoute.REQUIRE_AI:
            return _error_observation(
                call,
                ObservationStatus.WAITING_AI,
                "AI_DECISION_REQUIRED",
                "The exact Tool call requires a formal AI decision",
                input_digest,
            )

        try:
            async with asyncio.timeout(tool.spec.contract.timeout_seconds):
                raw_output = await tool.handler.invoke(value, context=context)
        except asyncio.CancelledError:
            raise
        except TimeoutError:
            return _error_observation(
                call,
                ObservationStatus.FAILED,
                "TOOL_TIMEOUT",
                "Tool execution exceeded its declared timeout",
                input_digest,
            )
        except Exception:
            return _error_observation(
                call,
                ObservationStatus.FAILED,
                "TOOL_EXECUTION_FAILED",
                "Tool execution failed",
                input_digest,
            )

        try:
            candidate = (
                raw_output.model_dump(mode="python")
                if isinstance(raw_output, BaseModel)
                else raw_output
            )
            output = tool.spec.output_model.model_validate(candidate, extra="forbid")
        except (TypeError, ValueError):
            return _error_observation(
                call,
                ObservationStatus.FAILED,
                "TOOL_OUTPUT_INVALID",
                "Tool output does not match the registered Schema",
                input_digest,
            )
        try:
            return ToolObservation(
                call_id=call.call_id,
                tool_name=call.tool_name,
                tool_version=call.tool_version,
                status=ObservationStatus.SUCCEEDED,
                output=output.model_dump(mode="json"),
                input_digest=input_digest,
            )
        except (TypeError, ValueError):
            return _error_observation(
                call,
                ObservationStatus.FAILED,
                "TOOL_OUTPUT_INVALID",
                "Tool output is not canonical JSON",
                input_digest,
            )


def invocation_signature(call: ProposedToolCall) -> str:
    """Return the repeat-detection signature for one exact proposed call."""

    return tool_input_digest(
        {
            "tool_name": call.tool_name,
            "tool_version": call.tool_version,
            "arguments": call.arguments,
        }
    )


def _error_observation(
    call: ProposedToolCall,
    status: ObservationStatus,
    error_code: str,
    message: str,
    input_digest: str | None,
) -> ToolObservation:
    return ToolObservation(
        call_id=call.call_id,
        tool_name=call.tool_name,
        tool_version=call.tool_version,
        status=status,
        error_code=error_code,
        message=message,
        input_digest=input_digest,
    )


__all__ = ["ToolCallPipeline", "invocation_signature"]
