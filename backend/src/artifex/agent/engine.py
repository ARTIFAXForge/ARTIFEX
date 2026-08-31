"""Stable facade for the F0 in-memory Agent query graph."""

from __future__ import annotations

from artifex.agent.contracts import (
    AgentAuthorizationSnapshot,
    AgentInputRequest,
    AgentRunRequest,
    AgentRunResult,
    AgentRuntimeCapabilities,
    BudgetState,
    TerminalReason,
    ToolObservation,
)
from artifex.agent.permissions import ToolAdmissionService
from artifex.agent.planner import AgentTurnPlanner
from artifex.agent.query import AgentQueryGraph
from artifex.agent.tools import ToolActionPort, ToolCallPipeline, ToolRegistry
from artifex.identity.permissions import Permission


class AgentRunEngine:
    """Run the non-durable F0 loop without owning HTTP, DB, or Worker state."""

    def __init__(
        self,
        planner: AgentTurnPlanner,
        registry: ToolRegistry | None = None,
        *,
        capabilities: AgentRuntimeCapabilities | None = None,
        admission: ToolAdmissionService | None = None,
        action_port: ToolActionPort | None = None,
    ) -> None:
        self.registry = registry if registry is not None else ToolRegistry()
        self.capabilities = (
            capabilities if capabilities is not None else AgentRuntimeCapabilities()
        )
        pipeline = ToolCallPipeline(
            self.registry,
            admission if admission is not None else ToolAdmissionService(),
            action_port,
        )
        self.query_graph = AgentQueryGraph(
            planner,
            self.registry,
            pipeline,
            self.capabilities,
        )

    async def run(
        self,
        request: AgentRunRequest,
        authorization: AgentAuthorizationSnapshot,
    ) -> AgentRunResult:
        if request.mode not in self.capabilities.enabled_modes:
            return _preflight_denied(request, "AGENT_MODE_DISABLED")
        if Permission.AGENT_RUN not in authorization.permissions:
            return _preflight_denied(request, "AGENT_PERMISSION_MISSING")

        state = await self.query_graph.ainvoke(request, authorization)
        terminal_reason = state.get("terminal_reason")
        if terminal_reason is None and state.get("pending_input") is not None:
            terminal_reason = TerminalReason.WAITING_INPUT.value
        if terminal_reason is None and state.get("pending_action") is not None:
            terminal_reason = TerminalReason.WAITING_HUMAN.value
        return AgentRunResult(
            run_id=request.run_id,
            terminal_reason=TerminalReason(
                terminal_reason or TerminalReason.FAILED.value
            ),
            final_response=state.get("final_response"),
            pending_call_id=state.get("pending_call_id"),
            pending_input=(
                AgentInputRequest.model_validate(state["pending_input"])
                if state.get("pending_input") is not None
                else None
            ),
            error_code=state.get("error_code"),
            observations=tuple(
                ToolObservation.model_validate(item)
                for item in state.get("observations", [])
            ),
            budget_state=BudgetState.model_validate(state["budget_state"]),
        )


def _preflight_denied(
    request: AgentRunRequest,
    error_code: str,
) -> AgentRunResult:
    return AgentRunResult(
        run_id=request.run_id,
        terminal_reason=TerminalReason.DENIED,
        error_code=error_code,
        budget_state=BudgetState(),
    )


__all__ = ["AgentRunEngine"]
