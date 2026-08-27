"""Single-call Tool pipeline with mandatory input, admission, and output checks."""

from __future__ import annotations

import asyncio
from typing import TYPE_CHECKING, Protocol

from loguru import logger
from pydantic import BaseModel, ValidationError

from artifex.agent.contracts import (
    AdmissionRoute,
    AgentDecisionResume,
    AgentPendingAction,
    ObservationStatus,
    ProposedToolCall,
    ToolExecutionContext,
    ToolObservation,
)
from artifex.agent.digest import tool_input_digest
from artifex.agent.errors import ToolNotFoundError
from artifex.agent.execution import SafeToolExecutor
from artifex.agent.security import AgentCapability, DefaultPostConditionValidator, PostConditionFailure, SafetyDecision, SafetyGateway, ToolActionRequest
from artifex.agent.tools.registry import ToolRegistry
from artifex.agent.tools.spec import RegisteredTool

if TYPE_CHECKING:
    from artifex.agent.permissions.admission import ToolAdmissionService


class ToolActionPortError(RuntimeError):
    """Expected fail-closed error from persistent Action orchestration."""

    def __init__(
        self,
        code: str,
        message: str,
        *,
        status: ObservationStatus = ObservationStatus.DENIED,
    ) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.status = status


class ToolActionPort(Protocol):
    """Durable proposal and approved execution seam for R2 Tools."""

    async def propose(
        self,
        tool: RegisteredTool,
        value: BaseModel,
        call: ProposedToolCall,
        *,
        context: ToolExecutionContext,
        risk,
        input_digest: str,
    ) -> AgentPendingAction: ...

    async def execute(
        self,
        pending: AgentPendingAction,
        decision: AgentDecisionResume,
        *,
        context: ToolExecutionContext,
    ) -> ToolObservation: ...


class ToolCallPipeline:
    """Execute only R0/R1 calls; surface R2 as a durable-wait boundary."""

    def __init__(
        self,
        registry: ToolRegistry,
        admission: ToolAdmissionService,
        action_port: ToolActionPort | None = None,
        *,
        safety_gateway: SafetyGateway | None = None,
        safety_capability: AgentCapability | None = None,
        post_condition_validator=None,
    ) -> None:
        self._registry = registry
        self._admission = admission
        self._action_port = action_port
        if safety_gateway is not None and safety_capability is None:
            raise ValueError("safety_capability is required when safety_gateway is configured")
        self._safety_gateway = safety_gateway
        self._safety_capability = safety_capability
        self._post_condition_validator = post_condition_validator or DefaultPostConditionValidator()
        self._safe_executor = SafeToolExecutor(safety_gateway, {}) if safety_gateway is not None else None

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

        safety_action = None
        safety = None
        if self._safety_gateway is not None and self._safety_capability is not None:
            safety_action = ToolActionRequest(
                action_id=call.call_id,
                run_id=context.run_id,
                workspace_id=context.workspace_id,
                tool_name=call.tool_name,
                arguments=call.arguments,
                requested_by="planner",
                user_intent=context.purpose,
            )
            safety = await self._safety_gateway.evaluate_action(
                safety_action,
                self._safety_capability,
            )
            try:
                await _flush_safety_audit(self._safety_gateway)
            except Exception:
                return _error_observation(
                    call,
                    ObservationStatus.DENIED,
                    "AGENT_AUDIT_PERSISTENCE_FAILED",
                    "Security audit could not be persisted; Tool execution was blocked",
                    input_digest,
                )
            if safety.decision is SafetyDecision.DENY:
                return _error_observation(
                    call,
                    ObservationStatus.DENIED,
                    safety.reason_code,
                    safety.message,
                    input_digest,
                )
            # ASK_USER remains a durable Action boundary below. The existing
            # ToolActionPort owns persistence and exact Decision resumption.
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

        # The executable binding is the Tool Schema's normalized JSON, not the
        # model's syntactically valid but potentially non-canonical proposal.
        # For example, AnyHttpUrl normalizes a bare host with a trailing slash.
        # Persisting a digest of the raw proposal would fail after a JSONB
        # round-trip and could bind approval to bytes other than those executed.
        try:
            call = ProposedToolCall(
                call_id=call.call_id,
                tool_name=call.tool_name,
                tool_version=call.tool_version,
                arguments=value.model_dump(mode="json"),
            )
            input_digest = invocation_signature(call)
        except (TypeError, ValueError):
            return _error_observation(
                call,
                ObservationStatus.INVALID,
                "TOOL_INPUT_INVALID",
                "Tool input is not canonical JSON after Schema validation",
                None,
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
            try:
                pending = await self._propose_action(
                    tool,
                    value,
                    call,
                    context=context,
                    risk=decision.risk,
                    input_digest=input_digest,
                )
            except ToolActionPortError as error:
                return _error_observation(
                    call,
                    error.status,
                    error.code,
                    error.message,
                    input_digest,
                )
            return _error_observation(
                call,
                ObservationStatus.WAITING_HUMAN,
                "HUMAN_DECISION_REQUIRED",
                "The exact Tool call requires a formal Human decision",
                input_digest,
                pending_action=pending,
            )
        if decision.route is AdmissionRoute.REQUIRE_AI:
            try:
                pending = await self._propose_action(
                    tool,
                    value,
                    call,
                    context=context,
                    risk=decision.risk,
                    input_digest=input_digest,
                )
            except ToolActionPortError as error:
                return _error_observation(
                    call,
                    error.status,
                    error.code,
                    error.message,
                    input_digest,
                )
            return _error_observation(
                call,
                ObservationStatus.WAITING_AI,
                "AI_DECISION_REQUIRED",
                "The exact Tool call requires a formal AI decision",
                input_digest,
                pending_action=pending,
            )

        try:
            async with asyncio.timeout(tool.spec.contract.timeout_seconds):
                if self._safe_executor is not None and safety_action is not None and safety is not None:
                    raw_output = await self._safe_executor.execute_approved(
                        safety_action,
                        safety,
                        lambda _arguments: tool.handler.invoke(value, context=context),
                    )
                else:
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
            logger.exception(
                "Agent Tool execution failed: tool={tool}@{version} call_id={call_id}",
                tool=call.tool_name,
                version=call.tool_version,
                call_id=call.call_id,
            )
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
        if self._safety_gateway is not None and self._safety_capability is not None:
            try:
                await self._post_condition_validator.validate(safety_action, output.model_dump(mode="json"))
            except PostConditionFailure as error:
                return _error_observation(
                    call,
                    ObservationStatus.FAILED,
                    error.code,
                    str(error),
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

    async def resume_action(
        self,
        pending: AgentPendingAction,
        decision: AgentDecisionResume,
        *,
        context: ToolExecutionContext,
    ) -> ToolObservation:
        if self._action_port is None:
            return ToolObservation(
                call_id=pending.call_id,
                tool_name=pending.tool_name,
                tool_version=pending.tool_version,
                status=ObservationStatus.FAILED,
                error_code="ACTION_RUNTIME_UNAVAILABLE",
                message="Persistent Action execution is unavailable",
                input_digest=pending.input_digest,
            )
        try:
            return await self._action_port.execute(
                pending,
                decision,
                context=context,
            )
        except ToolActionPortError as error:
            return ToolObservation(
                call_id=pending.call_id,
                tool_name=pending.tool_name,
                tool_version=pending.tool_version,
                status=error.status,
                error_code=error.code,
                message=error.message,
                input_digest=pending.input_digest,
            )

    async def _propose_action(
        self,
        tool: RegisteredTool,
        value: BaseModel,
        call: ProposedToolCall,
        *,
        context: ToolExecutionContext,
        risk,
        input_digest: str,
    ) -> AgentPendingAction | None:
        if self._action_port is None:
            return None
        return await self._action_port.propose(
            tool,
            value,
            call,
            context=context,
            risk=risk,
            input_digest=input_digest,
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


async def _flush_safety_audit(gateway: SafetyGateway) -> None:
    sink = gateway.audit_sink
    if sink is not None and hasattr(sink, "flush"):
        await sink.flush()


def _error_observation(
    call: ProposedToolCall,
    status: ObservationStatus,
    error_code: str,
    message: str,
    input_digest: str | None,
    *,
    pending_action: AgentPendingAction | None = None,
) -> ToolObservation:
    return ToolObservation(
        call_id=call.call_id,
        tool_name=call.tool_name,
        tool_version=call.tool_version,
        status=status,
        error_code=error_code,
        message=message,
        input_digest=input_digest,
        pending_action=pending_action,
    )


__all__ = [
    "ToolActionPort",
    "ToolActionPortError",
    "ToolCallPipeline",
    "invocation_signature",
]
