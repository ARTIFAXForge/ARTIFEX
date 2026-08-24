"""A single executable seam that refuses to call a Tool before the Gateway allows it."""

from __future__ import annotations

from collections.abc import Awaitable, Callable
from typing import Any

from artifex.agent.security import AgentCapability, ApprovalBinding, DefaultPostConditionValidator, PostConditionFailure, SafetyDecision, SafetyEvaluation, SafetyGateway, ToolActionRequest


class SafeToolExecutor:
    def __init__(self, gateway: SafetyGateway, handlers: dict[str, Callable[[dict[str, Any]], Awaitable[Any]]], *, post_condition_validator=None) -> None:
        self._gateway = gateway
        self._handlers = dict(handlers)
        self._post_condition_validator = post_condition_validator or DefaultPostConditionValidator()

    async def execute(self, action: ToolActionRequest, capability: AgentCapability, *, approval: ApprovalBinding | None = None) -> Any:
        evaluation = await self._gateway.evaluate_action(action, capability, approval=approval)
        if evaluation.decision is not SafetyDecision.ALLOW:
            return evaluation
        handler = self._handlers.get(action.tool_name)
        if handler is None:
            raise LookupError(f"No safe handler registered for {action.tool_name}")
        return await self.execute_approved(action, evaluation, handler)

    async def execute_approved(self, action: ToolActionRequest, evaluation: SafetyEvaluation, handler: Callable[[dict[str, Any]], Awaitable[Any]]) -> Any:
        """Invoke a handler only after the caller presents an ALLOW evaluation."""
        if evaluation.decision is not SafetyDecision.ALLOW:
            raise PermissionError("SafeToolExecutor requires an ALLOW evaluation")
        result = await handler(action.arguments)
        try:
            await self._post_condition_validator.validate(action, result)
        except PostConditionFailure:
            raise
        return result
