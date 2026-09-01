"""Claude Code-style explicit Agent loop implemented as a LangGraph."""

from __future__ import annotations

import asyncio
from collections.abc import Mapping
from typing import Any, Literal, Protocol, TypedDict, cast
from uuid import uuid4

from langchain_core.runnables import RunnableConfig
from langgraph.checkpoint.base import BaseCheckpointSaver
from langgraph.graph import END, START, StateGraph
from langgraph.types import Command, interrupt

from artifex.agent.budgets import (
    after_planner,
    before_planner,
    record_planner_usage,
    reserve_tool_call,
)
from artifex.agent.context import CONTEXT_TOKEN_BUDGET, ContextMessage, bounded_context
from artifex.agent.contracts import (
    AgentAuthorizationSnapshot,
    AgentContextMessage,
    AgentDecisionResume,
    AgentInputExchange,
    AgentInputRequest,
    AgentInputResponse,
    AgentPendingAction,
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
from artifex.agent.permissions import AutomaticToolDecisionService
from artifex.agent.progress import (
    AgentProgressNarrator,
    AgentProgressSink,
    NullAgentProgressSink,
)
from artifex.agent.digest import tool_output_digest
from artifex.agent.tools import ToolCallPipeline, ToolRegistry, invocation_signature
from artifex.agent.errors import ToolNotFoundError
from artifex.agent.terminal import resolve_terminal_state
from artifex.identity.permissions import Permission
from artifex.models.agent import AgentRunEventType


AGENT_GRAPH_VERSION = "agent-query-graph/1.4.0"


class AgentGraphState(TypedDict, total=False):
    """Checkpoint-ready state: only JSON-safe values and no live dependencies."""

    graph_version: str
    request: dict[str, Any]
    authorization: dict[str, Any]
    budget_state: dict[str, Any]
    observations: list[dict[str, Any]]
    input_exchanges: list[dict[str, Any]]
    pending_input: dict[str, Any] | None
    pending_action: dict[str, Any] | None
    pending_calls: list[dict[str, Any]]
    final_response: str | None
    pending_call_id: str | None
    terminal_reason: str | None
    error_code: str | None
    planner_model: str | None
    planner_prompt_version: str | None
    context_history: list[dict[str, Any]]


class CurrentAgentAuthorizationPort(Protocol):
    """Reload server-owned authorization immediately before an external call."""

    async def refresh(
        self,
        request: AgentRunRequest,
        previous: AgentAuthorizationSnapshot,
    ) -> AgentAuthorizationSnapshot: ...


class AgentQueryGraph:
    """One Agent loop that can run in-memory or behind a fenced checkpointer."""

    def __init__(
        self,
        planner: AgentTurnPlanner,
        registry: ToolRegistry,
        pipeline: ToolCallPipeline,
        capabilities: AgentRuntimeCapabilities,
        *,
        checkpointer: BaseCheckpointSaver | None = None,
        authorization_port: CurrentAgentAuthorizationPort | None = None,
        progress_sink: AgentProgressSink | None = None,
        tool_decision_service: AutomaticToolDecisionService | None = None,
    ) -> None:
        self._planner = planner
        self._registry = registry
        self._pipeline = pipeline
        self._capabilities = capabilities
        self._authorization_port = authorization_port
        self._progress_sink = progress_sink or NullAgentProgressSink()
        self._progress_narrator = AgentProgressNarrator()
        self._tool_decision_service = (
            tool_decision_service or AutomaticToolDecisionService()
        )
        self._compiled = self._build(checkpointer)

    async def ainvoke(
        self,
        request: AgentRunRequest,
        authorization: AgentAuthorizationSnapshot,
    ) -> AgentGraphState:
        return await self.ainvoke_durable(
            request,
            authorization,
            checkpoint_config=None,
        )

    async def ainvoke_durable(
        self,
        request: AgentRunRequest,
        authorization: AgentAuthorizationSnapshot,
        *,
        checkpoint_config: RunnableConfig | None,
        resume: bool = False,
        resume_input: Mapping[str, object] | None = None,
        resume_decision: Mapping[str, object] | None = None,
        context_history: tuple[ContextMessage, ...] = (),
    ) -> AgentGraphState:
        """Start or resume one attempt without ever selecting Saver ``latest``.

        A resumed attempt must carry the exact, authoritative checkpoint id
        published on ``AgentRun``. The first attempt passes an explicit thread
        and namespace config without ``checkpoint_id`` and starts from the
        JSON-safe initial state.
        """

        if resume_input is not None and not resume:
            raise ValueError("Agent input resume requires resume=True")
        if resume_decision is not None and not resume:
            raise ValueError("Agent Decision resume requires resume=True")
        if resume_input is not None and resume_decision is not None:
            raise ValueError("Agent resume accepts one durable boundary at a time")
        if resume and not _has_exact_checkpoint(checkpoint_config):
            raise ValueError("durable Agent resume requires an exact checkpoint id")
        graph_config: RunnableConfig = dict(checkpoint_config or {})
        graph_config["recursion_limit"] = max(
            10,
            request.budget.max_turns * 3 + 5,
        )
        # A checkpoint contains the authorization snapshot that was current
        # when it was written. It is audit evidence, never execution authority.
        # Do not put a refreshed authorization value into the resume Command:
        # PostgreSQL checkpoints can already contain a NULL_TASK_ID pending
        # write for that channel. Combining the two writes makes LangGraph's
        # LastValue channel reject the resume with InvalidUpdateError. Every
        # node that can reach an external boundary refreshes authorization
        # from the server-owned port before doing so.
        if resume:
            if resume_input is not None:
                graph_input = Command(resume=dict(resume_input))
            elif resume_decision is not None:
                graph_input = Command(resume=dict(resume_decision))
            else:
                # A normal crash recovery has no interrupt response to
                # deliver. ``None`` tells LangGraph to continue the exact
                # checkpoint without adding another channel write.
                graph_input = None
        else:
            graph_input = self.initial_state(request, authorization, context_history)
        return cast(
            AgentGraphState,
            await self._compiled.ainvoke(graph_input, config=graph_config),
        )

    @staticmethod
    def initial_state(
        request: AgentRunRequest,
        authorization: AgentAuthorizationSnapshot,
        context_history: tuple[ContextMessage, ...] = (),
    ) -> AgentGraphState:
        return {
            "graph_version": AGENT_GRAPH_VERSION,
            "request": request.model_dump(mode="json"),
            "authorization": authorization.model_dump(mode="json"),
            "budget_state": BudgetState().model_dump(mode="json"),
            "observations": [],
            "input_exchanges": [],
            "pending_input": None,
            "pending_action": None,
            "pending_calls": [],
            "final_response": None,
            "pending_call_id": None,
            "terminal_reason": None,
            "error_code": None,
            "planner_model": None,
            "planner_prompt_version": None,
            "context_history": [
                item.model_dump()
                for item in bounded_context(
                    context_history, max_tokens=CONTEXT_TOKEN_BUDGET
                )
            ],
        }

    def _build(self, checkpointer: BaseCheckpointSaver | None):
        builder = StateGraph(AgentGraphState)
        builder.add_node("plan", self._plan_node)
        builder.add_node("wait_input", self._wait_input_node)
        builder.add_node("wait_decision", self._wait_decision_node)
        builder.add_node("execute_tools", self._execute_tools_node)
        builder.add_edge(START, "plan")
        builder.add_conditional_edges(
            "plan",
            self._route_after_plan,
            {"tools": "execute_tools", "input": "wait_input", "done": END},
        )
        builder.add_conditional_edges(
            "wait_input",
            self._route_after_input,
            {"plan": "plan", "done": END},
        )
        builder.add_conditional_edges(
            "execute_tools",
            self._route_after_tools,
            {"plan": "plan", "decision": "wait_decision", "done": END},
        )
        builder.add_conditional_edges(
            "wait_decision",
            self._route_after_decision,
            {"plan": "plan", "done": END},
        )
        return builder.compile(
            checkpointer=checkpointer,
            name="artifex_agent_query_f0",
        )

    async def _plan_node(self, state: AgentGraphState) -> AgentGraphState:
        request = AgentRunRequest.model_validate(state["request"])
        observations = tuple(
            ToolObservation.model_validate(item)
            for item in state.get("observations", [])
        )
        await self._emit_progress(
            event_type=AgentRunEventType.RUN_PROGRESS,
            phase="planning",
            summary=self._progress_narrator.planning(
                user_message=request.user_message,
                observations=observations,
                resumed_input=bool(state.get("input_exchanges")),
            ),
            node="plan",
        )
        authorization = await self._current_authorization(
            request,
            AgentAuthorizationSnapshot.model_validate(state["authorization"]),
        )
        authorization_update = _authorization_update(authorization)
        denied = self._runtime_preflight(request, authorization)
        if denied is not None:
            return {**authorization_update, **denied}
        budget_state = BudgetState.model_validate(state["budget_state"])
        exhausted = before_planner(request.budget, budget_state)
        if exhausted is not None:
            return {**authorization_update, **_budget_terminal(exhausted.value)}

        input_exchanges = tuple(
            AgentInputExchange.model_validate(item)
            for item in state.get("input_exchanges", [])
        )
        planner_request = PlannerRequest(
            run_id=request.run_id,
            workspace_id=authorization.workspace_id,
            actor_id=authorization.actor_id,
            workflow_name=request.workflow_name,
            workflow_version=request.workflow_version,
            purpose=request.purpose,
            mode=request.mode,
            model=request.model,
            reasoning_effort=request.reasoning_effort,
            user_message=request.user_message,
            observations=observations,
            input_exchanges=input_exchanges,
            context_history=tuple(
                AgentContextMessage.model_validate(item)
                for item in state.get("context_history", [])
            ),
            tools=self._registry.visible_tools(
                mode=request.mode,
                permissions=authorization.permissions,
                maximum_risk=self._capabilities.maximum_tool_risk,
            ),
            turn_number=budget_state.turns + 1,
            remaining_llm_requests=(
                request.budget.max_llm_requests - budget_state.llm_requests
            ),
            request_id=request.request_id,
        )
        try:
            planned = await self._planner.plan(
                planner_request,
                on_response_delta=self._emit_response_delta,
            )
        except asyncio.CancelledError:
            raise
        except PlannerExecutionError as error:
            budget_state = record_planner_usage(budget_state, error.usage)
            exhausted = after_planner(request.budget, budget_state)
            if exhausted is not None:
                return {
                    **authorization_update,
                    "budget_state": budget_state.model_dump(mode="json"),
                    **_budget_terminal(exhausted.value),
                }
            return {
                **authorization_update,
                "budget_state": budget_state.model_dump(mode="json"),
                "terminal_reason": TerminalReason.FAILED.value,
                "error_code": error.error_code,
                "pending_calls": [],
            }

        budget_state = record_planner_usage(budget_state, planned.usage)
        base: AgentGraphState = {
            **authorization_update,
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
            turn = PlannerTurn.model_validate(planned.turn.model_dump(mode="python"))
        except ValueError:
            return {
                **base,
                "terminal_reason": TerminalReason.FAILED.value,
                "error_code": "PLANNER_OUTPUT_INVALID",
                "pending_calls": [],
            }
        if turn.kind is PlannerTurnKind.FINAL:
            await self._emit_progress(
                event_type=AgentRunEventType.RUN_PROGRESS,
                phase="finalizing",
                summary=self._progress_narrator.finalizing(
                    user_message=request.user_message,
                    observations=observations,
                ),
                node="plan",
            )
            terminal = resolve_terminal_state(
                {
                    "observations": state.get("observations", []),
                    "pending_input": state.get("pending_input"),
                    "pending_action": state.get("pending_action"),
                },
                proposed_final_response=turn.final_response,
            )
            return {
                **base,
                **terminal,
                "pending_calls": [],
                "pending_input": None,
                "pending_action": None,
            }
        if turn.kind is PlannerTurnKind.INPUT_REQUEST:
            proposed = turn.input_request
            if proposed is None:  # Contract validation above makes this defensive.
                return {
                    **base,
                    "terminal_reason": TerminalReason.FAILED.value,
                    "error_code": "PLANNER_OUTPUT_INVALID",
                    "pending_calls": [],
                    "pending_input": None,
                    "pending_action": None,
                }
            pending = AgentInputRequest(
                pending_input_id=f"input_{uuid4().hex}",
                pending_input_version=len(input_exchanges) + 1,
                questions=proposed.questions,
            )
            await self._emit_progress(
                event_type=AgentRunEventType.RUN_PROGRESS,
                phase="waiting",
                summary=self._progress_narrator.waiting_input(
                    pending.questions,
                    requested=True,
                ),
                node="wait_input",
            )
            return {
                **base,
                "pending_calls": [],
                "pending_input": pending.model_dump(mode="json"),
                "pending_action": None,
            }
        return {
            **base,
            "pending_calls": [call.model_dump(mode="json") for call in turn.tool_calls],
            "pending_input": None,
            "pending_action": None,
        }

    async def _wait_input_node(self, state: AgentGraphState) -> AgentGraphState:
        """Pause durably and bind one exact response to the pending request.

        This node is intentionally separate from ``plan``: LangGraph re-enters
        an interrupted node on resume, so the model call is never repeated just
        because a user took time to answer.
        """

        try:
            pending = AgentInputRequest.model_validate(state.get("pending_input"))
        except ValueError:
            return {
                "terminal_reason": TerminalReason.FAILED.value,
                "error_code": "AGENT_PENDING_INPUT_INVALID",
                "pending_calls": [],
                "pending_input": None,
            }
        await self._emit_progress(
            event_type=AgentRunEventType.RUN_PROGRESS,
            phase="waiting",
            summary=self._progress_narrator.waiting_input(
                pending.questions,
                requested=False,
            ),
            node="wait_input",
        )
        raw_response = interrupt(pending.model_dump(mode="json"))
        try:
            response = AgentInputResponse.model_validate(raw_response)
            exchange = AgentInputExchange(request=pending, response=response)
        except ValueError:
            return {
                "terminal_reason": TerminalReason.FAILED.value,
                "error_code": "AGENT_INPUT_RESPONSE_INVALID",
                "pending_calls": [],
                "pending_input": None,
            }
        exchanges = list(state.get("input_exchanges", []))
        exchanges.append(exchange.model_dump(mode="json"))
        return {
            "input_exchanges": exchanges,
            "pending_input": None,
            "pending_calls": [],
            "terminal_reason": None,
            "error_code": None,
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

        observed_call_ids = {
            item["call_id"] for item in observations if "call_id" in item
        }
        for raw_call in state.get("pending_calls", []):
            # The checkpoint snapshot is audit evidence only. Reload current
            # Workspace/RBAC state for every individual Tool invocation so a
            # multi-call turn cannot continue after membership or role revocation.
            authorization = await self._current_authorization(
                request,
                authorization,
            )
            authorization_update = _authorization_update(authorization)
            denied = self._runtime_preflight(request, authorization)
            if denied is not None:
                return {
                    **authorization_update,
                    "budget_state": budget_state.model_dump(mode="json"),
                    "observations": observations,
                    **denied,
                }
            call = ProposedToolCall.model_validate(raw_call)
            if call.call_id in observed_call_ids:
                return {
                    **authorization_update,
                    "budget_state": budget_state.model_dump(mode="json"),
                    "observations": observations,
                    "pending_calls": [],
                    "terminal_reason": TerminalReason.FAILED.value,
                    "error_code": "PLANNER_CALL_ID_REUSED",
                }
            observed_call_ids.add(call.call_id)
            signature = invocation_signature(call)
            registered = None
            try:
                registered = self._registry.resolve(
                    call.tool_name,
                    call.tool_version,
                )
                max_calls = registered.spec.contract.max_calls_per_run
            except ToolNotFoundError:
                max_calls = 1
            if registered is not None:
                intent_decision = self._tool_decision_service.decide(
                    registered,
                    user_message=request.user_message,
                )
                if not intent_decision.allowed:
                    observation = ToolObservation(
                        call_id=call.call_id,
                        tool_name=call.tool_name,
                        tool_version=call.tool_version,
                        status=ObservationStatus.DENIED,
                        error_code=(
                            intent_decision.error_code or "TOOL_INTENT_NOT_EXPLICIT"
                        ),
                        message=(
                            intent_decision.reason
                            or "Automatic Tool decision denied the call"
                        ),
                        input_digest=signature,
                    )
                    observations.append(observation.model_dump(mode="json"))
                    await self._emit_tool_result(observation, node="execute_tools")
                    continue
            reservation = reserve_tool_call(
                request.budget,
                budget_state,
                signature,
                tool_key=f"{call.tool_name}@{call.tool_version}",
                max_calls_for_tool=max_calls,
            )
            if reservation.exhausted is not None:
                observation = ToolObservation(
                    call_id=call.call_id,
                    tool_name=call.tool_name,
                    tool_version=call.tool_version,
                    status=ObservationStatus.DENIED,
                    error_code="AGENT_BUDGET_EXHAUSTED",
                    message=f"Agent budget exhausted: {reservation.exhausted.value}",
                    input_digest=signature,
                )
                observations.append(observation.model_dump(mode="json"))
                await self._emit_tool_result(observation, node="execute_tools")
                return {
                    **authorization_update,
                    "budget_state": budget_state.model_dump(mode="json"),
                    "observations": observations,
                    "pending_calls": [],
                    **_budget_terminal(reservation.exhausted.value),
                }
            budget_state = reservation.state
            if registered is not None:
                await self._emit_progress(
                    event_type=AgentRunEventType.RUN_TOOL_CALLED,
                    phase="tool",
                    summary=self._progress_narrator.tool_call(call),
                    node="execute_tools",
                    call_id=call.call_id,
                    tool_name=registered.spec.name,
                    tool_version=registered.spec.version,
                    status="started",
                    input_digest=signature,
                    risk_level=int(registered.spec.contract.risk_level),
                )
            context = ToolExecutionContext(
                run_id=request.run_id,
                authorization_snapshot_ref=authorization.snapshot_ref,
                workspace_id=authorization.workspace_id,
                actor_id=authorization.actor_id,
                purpose=request.purpose,
                mode=request.mode,
                permissions=authorization.permissions,
                enabled_decision_sources=(self._capabilities.enabled_decision_sources),
                maximum_tool_risk=self._capabilities.maximum_tool_risk,
            )
            observation = await self._pipeline.execute(call, context=context)
            observations.append(observation.model_dump(mode="json"))
            await self._emit_tool_result(observation, node="execute_tools")
            if observation.status is ObservationStatus.WAITING_HUMAN:
                if observation.pending_action is not None:
                    return {
                        **authorization_update,
                        "budget_state": budget_state.model_dump(mode="json"),
                        "observations": observations,
                        "pending_calls": [],
                        "pending_call_id": call.call_id,
                        "pending_action": observation.pending_action.model_dump(
                            mode="json"
                        ),
                        "terminal_reason": None,
                    }
                return {
                    **authorization_update,
                    "budget_state": budget_state.model_dump(mode="json"),
                    "observations": observations,
                    "pending_calls": [],
                    "pending_call_id": call.call_id,
                    "terminal_reason": TerminalReason.WAITING_HUMAN.value,
                }
            if observation.status is ObservationStatus.WAITING_AI:
                if observation.pending_action is not None:
                    return {
                        **authorization_update,
                        "budget_state": budget_state.model_dump(mode="json"),
                        "observations": observations,
                        "pending_calls": [],
                        "pending_call_id": call.call_id,
                        "pending_action": observation.pending_action.model_dump(
                            mode="json"
                        ),
                        "terminal_reason": None,
                    }
                return {
                    **authorization_update,
                    "budget_state": budget_state.model_dump(mode="json"),
                    "observations": observations,
                    "pending_calls": [],
                    "pending_call_id": call.call_id,
                    "terminal_reason": TerminalReason.WAITING_AI.value,
                }
        return {
            **_authorization_update(authorization),
            "budget_state": budget_state.model_dump(mode="json"),
            "observations": observations,
            "pending_calls": [],
        }

    async def _wait_decision_node(self, state: AgentGraphState) -> AgentGraphState:
        """Interrupt once, then execute only the exact persisted Decision."""

        try:
            pending = AgentPendingAction.model_validate(state.get("pending_action"))
        except ValueError:
            return {
                "terminal_reason": TerminalReason.FAILED.value,
                "error_code": "AGENT_PENDING_ACTION_INVALID",
                "pending_calls": [],
                "pending_action": None,
            }
        raw_decision = interrupt(pending.model_dump(mode="json"))
        try:
            decision = AgentDecisionResume.model_validate(raw_decision)
        except ValueError:
            return {
                "terminal_reason": TerminalReason.FAILED.value,
                "error_code": "AGENT_DECISION_RESUME_INVALID",
                "pending_calls": [],
                "pending_action": None,
            }

        request = AgentRunRequest.model_validate(state["request"])
        authorization = await self._current_authorization(
            request,
            AgentAuthorizationSnapshot.model_validate(state["authorization"]),
        )
        authorization_update = _authorization_update(authorization)
        denied = self._runtime_preflight(request, authorization)
        if denied is not None:
            return {
                **authorization_update,
                **denied,
                "pending_action": None,
            }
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
        observation = await self._pipeline.resume_action(
            pending,
            decision,
            context=context,
        )
        observations = list(state.get("observations", []))
        if observations and observations[-1].get("call_id") == pending.call_id:
            observations.pop()
        observations.append(observation.model_dump(mode="json"))
        await self._emit_tool_result(observation, node="wait_decision")
        return {
            **authorization_update,
            "observations": observations,
            "pending_calls": [],
            "pending_call_id": None,
            "pending_action": None,
            "terminal_reason": None,
            "error_code": None,
        }

    async def _emit_response_delta(self, text: str, delta_index: int) -> None:
        """Publish one streaming slice of the final response to the log.

        Deltas are plain ``run.message_delta`` events: they ride the same
        append-only Workspace stream as every other runtime event, so the
        WebSocket downlink and HTTP replay both carry them without a second
        transport. The durable ASSISTANT_MESSAGE written at settlement stays
        the only authoritative text; deltas only make it visible earlier.
        """

        await self._progress_sink.emit(
            event_type=AgentRunEventType.RUN_MESSAGE_DELTA,
            payload={"text": text, "delta_index": delta_index},
            node="plan",
        )

    async def _emit_progress(
        self,
        *,
        event_type: AgentRunEventType,
        phase: str,
        summary: str,
        node: str,
        **fields: object,
    ) -> None:
        payload = {
            "phase": phase,
            "summary": summary,
            **fields,
        }
        await self._progress_sink.emit(
            event_type=event_type,
            payload=payload,
            node=node,
        )

    async def _emit_tool_result(
        self,
        observation: ToolObservation,
        *,
        node: str,
    ) -> None:
        status_map = {
            ObservationStatus.SUCCEEDED: "succeeded",
            ObservationStatus.FAILED: "failed",
            ObservationStatus.DENIED: "denied",
            ObservationStatus.INVALID: "invalid",
            ObservationStatus.WAITING_HUMAN: "waiting_human",
            ObservationStatus.WAITING_AI: "waiting_ai",
        }
        fields: dict[str, object] = {
            "call_id": observation.call_id,
            "tool_name": observation.tool_name,
            "tool_version": observation.tool_version,
            "status": status_map[observation.status],
            "input_digest": observation.input_digest,
        }
        if observation.error_code:
            fields["error_code"] = observation.error_code
        if isinstance(observation.output, dict):
            fields["result_keys"] = sorted(observation.output)
        if observation.output is not None:
            fields["output_digest"] = tool_output_digest(observation.output)
        if observation.pending_action is not None:
            fields.update(
                {
                    "action_id": observation.pending_action.action_id,
                    "action_version": observation.pending_action.action_version,
                    "approval_required": True,
                }
            )
        await self._emit_progress(
            event_type=AgentRunEventType.RUN_TOOL_RESULT,
            phase="waiting"
            if observation.status
            in {
                ObservationStatus.WAITING_HUMAN,
                ObservationStatus.WAITING_AI,
            }
            else "tool",
            summary=self._progress_narrator.tool_result(observation),
            node=node,
            **fields,
        )

    @staticmethod
    def _route_after_plan(
        state: AgentGraphState,
    ) -> Literal["tools", "input", "done"]:
        if state.get("terminal_reason") is not None:
            return "done"
        if state.get("pending_input") is not None:
            return "input"
        return "tools"

    @staticmethod
    def _route_after_input(state: AgentGraphState) -> Literal["plan", "done"]:
        if state.get("terminal_reason") is not None:
            return "done"
        return "plan"

    @staticmethod
    def _route_after_tools(
        state: AgentGraphState,
    ) -> Literal["plan", "decision", "done"]:
        if state.get("terminal_reason") is not None:
            return "done"
        if state.get("pending_action") is not None:
            return "decision"
        return "plan"

    @staticmethod
    def _route_after_decision(state: AgentGraphState) -> Literal["plan", "done"]:
        if state.get("terminal_reason") is not None:
            return "done"
        return "plan"

    def _runtime_preflight(
        self,
        request: AgentRunRequest,
        authorization: AgentAuthorizationSnapshot,
    ) -> AgentGraphState | None:
        """Fail closed at every node that can call a model or Tool."""

        if request.mode not in self._capabilities.enabled_modes:
            return {
                "terminal_reason": TerminalReason.DENIED.value,
                "error_code": "AGENT_MODE_DISABLED",
                "pending_calls": [],
            }
        if Permission.AGENT_RUN not in authorization.permissions:
            return {
                "terminal_reason": TerminalReason.DENIED.value,
                "error_code": "AGENT_PERMISSION_MISSING",
                "pending_calls": [],
            }
        return None

    async def _current_authorization(
        self,
        request: AgentRunRequest,
        previous: AgentAuthorizationSnapshot,
    ) -> AgentAuthorizationSnapshot:
        port = self._authorization_port
        if port is None:
            return previous
        current = AgentAuthorizationSnapshot.model_validate(
            await port.refresh(request, previous)
        )
        if (
            current.actor_id != previous.actor_id
            or current.workspace_id != previous.workspace_id
        ):
            raise ValueError("Agent authorization refresh changed actor binding")
        return current


def _budget_terminal(limit: str) -> AgentGraphState:
    return {
        "terminal_reason": TerminalReason.BUDGET_EXHAUSTED.value,
        "error_code": f"AGENT_BUDGET_{limit.upper()}",
        "pending_calls": [],
    }


def _authorization_update(
    authorization: AgentAuthorizationSnapshot,
) -> AgentGraphState:
    return {"authorization": authorization.model_dump(mode="json")}


def _has_exact_checkpoint(config: RunnableConfig | None) -> bool:
    if config is None:
        return False
    configurable = config.get("configurable")
    return bool(
        isinstance(configurable, dict)
        and configurable.get("thread_id")
        and isinstance(configurable.get("checkpoint_ns", ""), str)
        and configurable.get("checkpoint_id")
    )


__all__ = [
    "AGENT_GRAPH_VERSION",
    "AgentGraphState",
    "AgentQueryGraph",
    "CurrentAgentAuthorizationPort",
]
