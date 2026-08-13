"""Claude Code-style explicit Agent loop implemented as a LangGraph."""

from __future__ import annotations

import asyncio
from typing import Any, Literal, TypedDict, cast

from langgraph.graph import END, START, StateGraph

from artifex.agent.budgets import (
    after_planner,
    before_planner,
    record_planner_usage,
    reserve_tool_call,
)
from artifex.agent.contracts import (
    AgentAuthorizationSnapshot,
    AgentRunRequest,
    AgentRuntimeCapabilities,
    BudgetState,
    ObservationStatus,
    PlannerRequest,
    PlannerTurn,
    PlannerTurnKind,
    ProposedToolCall,
    TerminalReason,
    ToolExecutionContext,
    ToolObservation,
)
from artifex.agent.planner import AgentTurnPlanner, PlannerExecutionError
from artifex.agent.tools import ToolCallPipeline, ToolRegistry, invocation_signature
from artifex.agent.errors import ToolNotFoundError


AGENT_GRAPH_VERSION = "agent-query-graph/1.0.0"


class AgentGraphState(TypedDict, total=False):
    """Checkpoint-ready state: only JSON-safe values and no live dependencies."""

    graph_version: str
    request: dict[str, Any]
    authorization: dict[str, Any]
    budget_state: dict[str, Any]
    observations: list[dict[str, Any]]
    pending_calls: list[dict[str, Any]]
    final_response: str | None
    pending_call_id: str | None
    terminal_reason: str | None
    error_code: str | None
    planner_model: str | None
    planner_prompt_version: str | None


class AgentQueryGraph:
    """In-memory F0 graph; durable Run ownership is intentionally out of scope."""

    def __init__(
        self,
        planner: AgentTurnPlanner,
        registry: ToolRegistry,
        pipeline: ToolCallPipeline,
        capabilities: AgentRuntimeCapabilities,
    ) -> None:
        self._planner = planner
        self._registry = registry
        self._pipeline = pipeline
        self._capabilities = capabilities
        self._compiled = self._build()

    async def ainvoke(
        self,
        request: AgentRunRequest,
        authorization: AgentAuthorizationSnapshot,
    ) -> AgentGraphState:
        initial: AgentGraphState = {
            "graph_version": AGENT_GRAPH_VERSION,
            "request": request.model_dump(mode="json"),
            "authorization": authorization.model_dump(mode="json"),
            "budget_state": BudgetState().model_dump(mode="json"),
            "observations": [],
            "pending_calls": [],
            "final_response": None,
            "pending_call_id": None,
            "terminal_reason": None,
            "error_code": None,
            "planner_model": None,
            "planner_prompt_version": None,
        }
        return cast(
            AgentGraphState,
            await self._compiled.ainvoke(
                initial,
                config={
                    "recursion_limit": max(10, request.budget.max_turns * 3 + 5),
                },
            ),
        )

    def _build(self):
        builder = StateGraph(AgentGraphState)
        builder.add_node("plan", self._plan_node)
        builder.add_node("execute_tools", self._execute_tools_node)
        builder.add_edge(START, "plan")
        builder.add_conditional_edges(
            "plan",
            self._route_after_plan,
            {"tools": "execute_tools", "done": END},
        )
        builder.add_conditional_edges(
            "execute_tools",
            self._route_after_tools,
            {"plan": "plan", "done": END},
        )
        return builder.compile(name="artifex_agent_query_f0")

    async def _plan_node(self, state: AgentGraphState) -> AgentGraphState:
        request = AgentRunRequest.model_validate(state["request"])
        authorization = AgentAuthorizationSnapshot.model_validate(
            state["authorization"]
        )
        budget_state = BudgetState.model_validate(state["budget_state"])
        exhausted = before_planner(request.budget, budget_state)
        if exhausted is not None:
            return _budget_terminal(exhausted.value)

        observations = tuple(
            ToolObservation.model_validate(item)
            for item in state.get("observations", [])
        )
        planner_request = PlannerRequest(
            run_id=request.run_id,
            workspace_id=authorization.workspace_id,
            actor_id=authorization.actor_id,
            workflow_name=request.workflow_name,
            workflow_version=request.workflow_version,
            purpose=request.purpose,
            mode=request.mode,
            user_message=request.user_message,
            observations=observations,
            tools=self._registry.visible_tools(
                mode=request.mode,
                permissions=authorization.permissions,
                maximum_risk=self._capabilities.maximum_tool_risk,
            ),
            turn_number=budget_state.turns + 1,
            remaining_llm_requests=(
                request.budget.max_llm_requests - budget_state.llm_requests
            ),
        )
        try:
            planned = await self._planner.plan(planner_request)
        except asyncio.CancelledError:
            raise
        except PlannerExecutionError as error:
            budget_state = record_planner_usage(budget_state, error.usage)
            exhausted = after_planner(request.budget, budget_state)
            if exhausted is not None:
                return {
                    "budget_state": budget_state.model_dump(mode="json"),
                    **_budget_terminal(exhausted.value),
                }
            return {
                "budget_state": budget_state.model_dump(mode="json"),
                "terminal_reason": TerminalReason.FAILED.value,
                "error_code": error.error_code,
                "pending_calls": [],
            }

        budget_state = record_planner_usage(budget_state, planned.usage)
        base: AgentGraphState = {
            "budget_state": budget_state.model_dump(mode="json"),
            "planner_model": planned.model_name,
            "planner_prompt_version": planned.prompt_version,
        }
        exhausted = after_planner(request.budget, budget_state)
        if exhausted is not None:
            return {
                **base,
                **_budget_terminal(exhausted.value),
            }
        try:
            turn = PlannerTurn.model_validate(
                planned.turn.model_dump(mode="python")
            )
        except ValueError:
            return {
                **base,
                "terminal_reason": TerminalReason.FAILED.value,
                "error_code": "PLANNER_OUTPUT_INVALID",
                "pending_calls": [],
            }
        if turn.kind is PlannerTurnKind.FINAL:
            return {
                **base,
                "final_response": turn.final_response,
                "terminal_reason": TerminalReason.COMPLETED.value,
                "pending_calls": [],
            }
        return {
            **base,
            "pending_calls": [
                call.model_dump(mode="json") for call in turn.tool_calls
            ],
        }

    async def _execute_tools_node(
        self,
        state: AgentGraphState,
    ) -> AgentGraphState:
        request = AgentRunRequest.model_validate(state["request"])
        authorization = AgentAuthorizationSnapshot.model_validate(
            state["authorization"]
        )
        budget_state = BudgetState.model_validate(state["budget_state"])
        observations = list(state.get("observations", []))
        context = ToolExecutionContext(
            run_id=request.run_id,
            authorization_snapshot_ref=authorization.snapshot_ref,
            workspace_id=authorization.workspace_id,
            actor_id=authorization.actor_id,
            purpose=request.purpose,
            mode=request.mode,
            permissions=authorization.permissions,
            enabled_decision_sources=self._capabilities.enabled_decision_sources,
            maximum_tool_risk=self._capabilities.maximum_tool_risk,
        )

        observed_call_ids = {
            item["call_id"] for item in observations if "call_id" in item
        }
        for raw_call in state.get("pending_calls", []):
            call = ProposedToolCall.model_validate(raw_call)
            if call.call_id in observed_call_ids:
                return {
                    "budget_state": budget_state.model_dump(mode="json"),
                    "observations": observations,
                    "pending_calls": [],
                    "terminal_reason": TerminalReason.FAILED.value,
                    "error_code": "PLANNER_CALL_ID_REUSED",
                }
            observed_call_ids.add(call.call_id)
            signature = invocation_signature(call)
            try:
                registered = self._registry.resolve(
                    call.tool_name,
                    call.tool_version,
                )
                max_calls = registered.spec.contract.max_calls_per_run
            except ToolNotFoundError:
                max_calls = 1
            reservation = reserve_tool_call(
                request.budget,
                budget_state,
                signature,
                tool_key=f"{call.tool_name}@{call.tool_version}",
                max_calls_for_tool=max_calls,
            )
            if reservation.exhausted is not None:
                observations.append(
                    ToolObservation(
                        call_id=call.call_id,
                        tool_name=call.tool_name,
                        tool_version=call.tool_version,
                        status=ObservationStatus.DENIED,
                        error_code="AGENT_BUDGET_EXHAUSTED",
                        message=f"Agent budget exhausted: {reservation.exhausted.value}",
                        input_digest=signature,
                    ).model_dump(mode="json")
                )
                return {
                    "budget_state": budget_state.model_dump(mode="json"),
                    "observations": observations,
                    "pending_calls": [],
                    **_budget_terminal(reservation.exhausted.value),
                }
            budget_state = reservation.state
            observation = await self._pipeline.execute(call, context=context)
            observations.append(observation.model_dump(mode="json"))
            if observation.status is ObservationStatus.WAITING_HUMAN:
                return {
                    "budget_state": budget_state.model_dump(mode="json"),
                    "observations": observations,
                    "pending_calls": [],
                    "pending_call_id": call.call_id,
                    "terminal_reason": TerminalReason.WAITING_HUMAN.value,
                }
            if observation.status is ObservationStatus.WAITING_AI:
                return {
                    "budget_state": budget_state.model_dump(mode="json"),
                    "observations": observations,
                    "pending_calls": [],
                    "pending_call_id": call.call_id,
                    "terminal_reason": TerminalReason.WAITING_AI.value,
                }
        return {
            "budget_state": budget_state.model_dump(mode="json"),
            "observations": observations,
            "pending_calls": [],
        }

    @staticmethod
    def _route_after_plan(state: AgentGraphState) -> Literal["tools", "done"]:
        if state.get("terminal_reason") is not None:
            return "done"
        return "tools"

    @staticmethod
    def _route_after_tools(state: AgentGraphState) -> Literal["plan", "done"]:
        if state.get("terminal_reason") is not None:
            return "done"
        return "plan"


def _budget_terminal(limit: str) -> AgentGraphState:
    return {
        "terminal_reason": TerminalReason.BUDGET_EXHAUSTED.value,
        "error_code": f"AGENT_BUDGET_{limit.upper()}",
        "pending_calls": [],
    }


__all__ = ["AGENT_GRAPH_VERSION", "AgentGraphState", "AgentQueryGraph"]
