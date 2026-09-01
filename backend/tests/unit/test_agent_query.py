from __future__ import annotations

import asyncio
from collections import deque
from collections.abc import Sequence
import json

import pytest
from langgraph.checkpoint.memory import InMemorySaver
from langgraph.pregel._loop import NULL_TASK_ID
from pydantic import BaseModel, ConfigDict

from artifex.agent import (
    AgentBudget,
    AgentAuthorizationSnapshot,
    AgentRunEngine,
    AgentRunRequest,
    AgentRuntimeCapabilities,
    DecisionSource,
    DeclaredRiskClassifier,
    IdempotencyStrategy,
    ObservationStatus,
    PlannedTurn,
    PlannerExecutionError,
    PlannerTurn,
    PlannerTurnKind,
    ProposedToolCall,
    RedactionPolicy,
    ReconciliationStrategy,
    RegisteredTool,
    RiskLevel,
    SideEffectKind,
    SupervisionMode,
    TerminalReason,
    ToolConcurrency,
    ToolRegistry,
    VersionedRef,
    build_tool_spec,
)
from artifex.llm import LLMUsage
from artifex.agent.permissions import ToolAdmissionService
from artifex.agent.progress import AgentProgressPayload
from artifex.agent.contracts import (
    AgentDecisionResume,
    AgentInputQuestion,
    AgentInputResponse,
    AgentPendingAction,
    DecisionOutcome,
    ProposedInputRequest,
    ToolExecutionContext,
    ToolObservation,
)
from artifex.agent.query import AgentQueryGraph
from artifex.agent.tools import ToolCallPipeline
from artifex.agent.tools.data_sources import DATA_SOURCE_CREATE_TOOL
from artifex.core.reasoning import ReasoningEffort
from artifex.identity.permissions import Permission
from artifex.models.agent import AgentRunEventType


class ReadInput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    key: str


class ReadOutput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    value: str


class ReadHandler:
    def __init__(self) -> None:
        self.calls = 0

    async def invoke(self, value: ReadInput, *, context) -> ReadOutput:
        del context
        self.calls += 1
        return ReadOutput(value=f"value:{value.key}")


class SequencePlanner:
    def __init__(
        self,
        turns: Sequence[PlannerTurn],
        *,
        usages: Sequence[LLMUsage] | None = None,
    ) -> None:
        self._turns = deque(turns)
        self._usages = deque(usages or [LLMUsage(requests=1)] * len(turns))
        self.requests = []

    async def plan(self, request, **_kwargs: object):
        self.requests.append(request)
        return PlannedTurn(
            turn=self._turns.popleft(),
            usage=self._usages.popleft(),
            model_name="test-model",
        )


class FailingPlanner:
    def __init__(self, error: Exception) -> None:
        self.error = error

    async def plan(self, request, **_kwargs: object):
        del request
        raise self.error


class SequenceAuthorizationPort:
    def __init__(self, snapshots: Sequence[AgentAuthorizationSnapshot]) -> None:
        self._snapshots = deque(snapshots)
        self.calls = 0

    async def refresh(self, request, previous):
        del request, previous
        self.calls += 1
        return self._snapshots.popleft()


class DurableActionPort:
    def __init__(self) -> None:
        self.proposals = 0
        self.executions: list[tuple[AgentPendingAction, AgentDecisionResume]] = []

    async def propose(
        self,
        tool,
        value,
        call,
        *,
        context,
        risk,
        input_digest,
    ) -> AgentPendingAction:
        del tool, value, context
        self.proposals += 1
        return AgentPendingAction(
            action_id="action-1",
            action_version=1,
            action_digest="a" * 64,
            invocation_id="invocation-1",
            call_id=call.call_id,
            tool_name=call.tool_name,
            tool_version=call.tool_version,
            input_digest=input_digest,
            risk_level=risk.effective_risk,
            summary={"operation": "test-write"},
        )

    async def execute(
        self,
        pending: AgentPendingAction,
        decision: AgentDecisionResume,
        *,
        context: ToolExecutionContext,
    ) -> ToolObservation:
        del context
        self.executions.append((pending, decision))
        return ToolObservation(
            call_id=pending.call_id,
            tool_name=pending.tool_name,
            tool_version=pending.tool_version,
            status=ObservationStatus.SUCCEEDED,
            output={"value": "created"},
            input_digest=pending.input_digest,
        )


class RecordingProgressSink:
    def __init__(self) -> None:
        self.events: list[tuple[AgentRunEventType, dict[str, object], str | None]] = []

    async def emit(
        self,
        *,
        event_type: AgentRunEventType,
        payload,
        node: str | None = None,
    ) -> None:
        AgentProgressPayload.model_validate(dict(payload))
        self.events.append((event_type, dict(payload), node))


def test_query_graph_emits_safe_progress_and_tool_events() -> None:
    async def run() -> None:
        progress = RecordingProgressSink()
        handler = ReadHandler()
        registry = ToolRegistry([_read_tool(handler)])
        graph = AgentQueryGraph(
            SequencePlanner(
                [
                    _tool_turn("call-1"),
                    PlannerTurn(kind=PlannerTurnKind.FINAL, final_response="完成"),
                ]
            ),
            registry,
            ToolCallPipeline(registry, ToolAdmissionService()),
            AgentRuntimeCapabilities(),
            progress_sink=progress,
        )

        result = await graph.ainvoke(_request(), _authorization())

        assert result["terminal_reason"] == TerminalReason.COMPLETED.value
        assert [event[0] for event in progress.events] == [
            AgentRunEventType.RUN_PROGRESS,
            AgentRunEventType.RUN_TOOL_CALLED,
            AgentRunEventType.RUN_TOOL_RESULT,
            AgentRunEventType.RUN_PROGRESS,
            AgentRunEventType.RUN_PROGRESS,
        ]
        called = progress.events[1][1]
        assert called["tool_name"] == "analysis.read"
        assert called["status"] == "started"
        assert "arguments" not in called
        assert "key" not in called
        assert len(progress.events[2][1]["output_digest"]) == 64
        assert [event[1]["summary"] for event in progress.events] == [
            "正在理解你的问题并准备回复",
            "正在执行 analysis.read@1 对应的操作",
            "analysis.read已完成",
            "analysis.read已完成，正在确认下一步处理方式",
            "正在整理已获得的信息并生成回复",
        ]

    asyncio.run(run())


def test_query_graph_runs_read_tool_then_observes_and_finishes() -> None:
    handler = ReadHandler()
    planner = SequencePlanner(
        [
            _tool_turn("call-1"),
            PlannerTurn(kind=PlannerTurnKind.FINAL, final_response="已找到结果"),
        ]
    )
    engine = AgentRunEngine(planner, ToolRegistry([_read_tool(handler)]))

    result = asyncio.run(engine.run(_request(), _authorization()))

    assert result.terminal_reason is TerminalReason.COMPLETED
    assert result.final_response == "已找到结果"
    assert handler.calls == 1
    assert result.observations[0].status is ObservationStatus.SUCCEEDED
    assert result.observations[0].output == {"value": "value:job-1"}
    assert planner.requests[1].observations == result.observations
    assert result.budget_state.turns == 2
    assert result.budget_state.llm_requests == 2
    assert result.budget_state.tool_calls == 1


def test_automatic_tool_decision_blocks_implicit_data_source_write() -> None:
    progress = RecordingProgressSink()
    planner = SequencePlanner(
        [
            _data_source_tool_turn("call-1"),
            PlannerTurn(
                kind=PlannerTurnKind.FINAL,
                final_response="没有执行数据源创建。",
            ),
        ]
    )
    port = DurableActionPort()
    registry = ToolRegistry((DATA_SOURCE_CREATE_TOOL,))
    graph = AgentQueryGraph(
        planner,
        registry,
        ToolCallPipeline(registry, ToolAdmissionService(), port),
        AgentRuntimeCapabilities(
            enabled_decision_sources=(DecisionSource.HUMAN,),
        ),
        progress_sink=progress,
    )

    result = asyncio.run(
        graph.ainvoke(
            _request(user_message="随便发点什么"),
            _authorization(permissions=(Permission.AGENT_RUN, Permission.DATA_MANAGE)),
        )
    )

    assert result["terminal_reason"] == TerminalReason.FAILED.value
    assert result["budget_state"]["tool_calls"] == 0
    assert result["observations"][0]["error_code"] == "TOOL_INTENT_NOT_EXPLICIT"
    assert port.proposals == 0
    assert all(
        event_type is not AgentRunEventType.RUN_TOOL_CALLED
        for event_type, _, _ in progress.events
    )
    denied_events = [
        payload
        for event_type, payload, _ in progress.events
        if event_type is AgentRunEventType.RUN_TOOL_RESULT
    ]
    assert len(denied_events) == 1
    assert denied_events[0]["status"] == "denied"
    assert denied_events[0]["error_code"] == "TOOL_INTENT_NOT_EXPLICIT"


def test_automatic_tool_decision_allows_explicit_data_source_write_proposal() -> None:
    planner = SequencePlanner([_data_source_tool_turn("call-1")])
    port = DurableActionPort()
    registry = ToolRegistry((DATA_SOURCE_CREATE_TOOL,))
    graph = AgentQueryGraph(
        planner,
        registry,
        ToolCallPipeline(registry, ToolAdmissionService(), port),
        AgentRuntimeCapabilities(
            enabled_decision_sources=(DecisionSource.HUMAN,),
        ),
    )

    result = asyncio.run(
        graph.ainvoke(
            _request(user_message="帮我创建一个数据源"),
            _authorization(permissions=(Permission.AGENT_RUN, Permission.DATA_MANAGE)),
        )
    )

    assert result["pending_action"] is not None
    assert result["budget_state"]["tool_calls"] == 1
    assert result["observations"][0]["status"] == ObservationStatus.WAITING_HUMAN
    assert port.proposals == 1


def test_query_graph_passes_effective_reasoning_effort_to_planner() -> None:
    planner = SequencePlanner(
        [PlannerTurn(kind=PlannerTurnKind.FINAL, final_response="done")]
    )
    engine = AgentRunEngine(planner, ToolRegistry())

    asyncio.run(
        engine.run(
            _request(reasoning_effort=ReasoningEffort.MAX),
            _authorization(),
        )
    )

    assert planner.requests[0].reasoning_effort is ReasoningEffort.MAX


def test_query_reloads_authorization_before_each_external_boundary() -> None:
    handler = ReadHandler()
    planner = SequencePlanner([_tool_turn("call-1")])
    authorization_port = SequenceAuthorizationPort(
        [
            _authorization(),
            _authorization(permissions=(Permission.ANALYSIS_RUN,)),
        ]
    )
    registry = ToolRegistry([_read_tool(handler)])
    graph = AgentQueryGraph(
        planner,
        registry,
        ToolCallPipeline(registry, ToolAdmissionService()),
        AgentRuntimeCapabilities(),
        authorization_port=authorization_port,
    )

    state = asyncio.run(graph.ainvoke(_request(), _authorization()))

    assert planner.requests
    assert authorization_port.calls == 2
    assert handler.calls == 0
    assert state["terminal_reason"] == TerminalReason.DENIED.value
    assert state["error_code"] == "AGENT_PERMISSION_MISSING"
    persisted = AgentAuthorizationSnapshot.model_validate(state["authorization"])
    assert Permission.AGENT_RUN not in persisted.permissions


def test_query_graph_state_is_json_safe() -> None:
    planner = SequencePlanner(
        [PlannerTurn(kind=PlannerTurnKind.FINAL, final_response="done")]
    )
    engine = AgentRunEngine(planner)

    state = asyncio.run(engine.query_graph.ainvoke(_request(), _authorization()))

    json.dumps(state, allow_nan=False)
    assert state["graph_version"] == "agent-query-graph/1.4.0"


def test_query_graph_interrupts_for_read_only_input_without_replanning() -> None:
    planner = SequencePlanner([_input_turn()])
    engine = AgentRunEngine(planner)

    result = asyncio.run(engine.run(_request(), _authorization()))

    assert result.terminal_reason is TerminalReason.WAITING_INPUT
    assert result.pending_input is not None
    assert result.pending_input.pending_input_version == 1
    assert result.pending_input.pending_input_id.startswith("input_")
    assert result.pending_input.questions[0].question_id == "target_role"
    assert len(planner.requests) == 1


def test_durable_input_resume_binds_exact_response_and_feeds_next_planner_turn() -> (
    None
):
    async def run() -> None:
        saver = InMemorySaver()
        planner = SequencePlanner(
            [
                _input_turn(),
                PlannerTurn(
                    kind=PlannerTurnKind.FINAL,
                    final_response="已按目标岗位完成分析",
                ),
            ]
        )
        registry = ToolRegistry()
        graph = AgentQueryGraph(
            planner,
            registry,
            ToolCallPipeline(registry, ToolAdmissionService()),
            AgentRuntimeCapabilities(),
            checkpointer=saver,
        )
        config = {
            "configurable": {
                "thread_id": "run-1",
                "checkpoint_ns": "",
            }
        }

        interrupted = await graph.ainvoke_durable(
            _request(),
            _authorization(),
            checkpoint_config=config,
        )

        assert "__interrupt__" in interrupted
        pending = interrupted["pending_input"]
        assert pending is not None
        assert len(planner.requests) == 1
        checkpoint = await saver.aget_tuple(config)
        assert checkpoint is not None

        resumed = await graph.ainvoke_durable(
            _request(),
            _authorization(),
            checkpoint_config=checkpoint.config,
            resume=True,
            resume_input=AgentInputResponse(
                pending_input_id=pending["pending_input_id"],
                pending_input_version=pending["pending_input_version"],
                answers={"target_role": "后端工程师"},
            ).model_dump(mode="json"),
        )

        assert resumed["terminal_reason"] == TerminalReason.COMPLETED.value
        assert resumed["final_response"] == "已按目标岗位完成分析"
        assert resumed["pending_input"] is None
        assert len(planner.requests) == 2
        exchange = planner.requests[1].input_exchanges[0]
        assert exchange.request.pending_input_id == pending["pending_input_id"]
        assert exchange.response.answers == {"target_role": "后端工程师"}

    asyncio.run(run())


def test_durable_input_resume_fails_closed_on_stale_or_incomplete_answer() -> None:
    async def run() -> None:
        saver = InMemorySaver()
        planner = SequencePlanner([_input_turn()])
        registry = ToolRegistry()
        graph = AgentQueryGraph(
            planner,
            registry,
            ToolCallPipeline(registry, ToolAdmissionService()),
            AgentRuntimeCapabilities(),
            checkpointer=saver,
        )
        config = {
            "configurable": {
                "thread_id": "run-1",
                "checkpoint_ns": "",
            }
        }
        await graph.ainvoke_durable(
            _request(),
            _authorization(),
            checkpoint_config=config,
        )
        checkpoint = await saver.aget_tuple(config)
        assert checkpoint is not None

        failed = await graph.ainvoke_durable(
            _request(),
            _authorization(),
            checkpoint_config=checkpoint.config,
            resume=True,
            resume_input={
                "pending_input_id": "input_stale",
                "pending_input_version": 1,
                "answers": {"target_role": "后端工程师"},
            },
        )

        assert failed["terminal_reason"] == TerminalReason.FAILED.value
        assert failed["error_code"] == "AGENT_INPUT_RESPONSE_INVALID"
        assert failed["pending_input"] is None
        assert len(planner.requests) == 1

    asyncio.run(run())


def test_durable_action_interrupt_resumes_exact_decision_without_replanning() -> None:
    async def run() -> None:
        saver = InMemorySaver()
        planner = SequencePlanner(
            [
                _tool_turn("call-1"),
                PlannerTurn(
                    kind=PlannerTurnKind.FINAL,
                    final_response="数据源已创建",
                ),
            ]
        )
        port = DurableActionPort()
        tool = _write_tool(ReadHandler())
        registry = ToolRegistry((tool,))
        graph = AgentQueryGraph(
            planner,
            registry,
            ToolCallPipeline(registry, ToolAdmissionService(), port),
            AgentRuntimeCapabilities(
                enabled_decision_sources=(DecisionSource.HUMAN,),
            ),
            checkpointer=saver,
        )
        config = {
            "configurable": {
                "thread_id": "run-1",
                "checkpoint_ns": "",
            }
        }

        interrupted = await graph.ainvoke_durable(
            _request(),
            _authorization(),
            checkpoint_config=config,
        )

        assert "__interrupt__" in interrupted
        assert interrupted["pending_action"] is not None
        assert port.proposals == 1
        assert not port.executions
        assert len(planner.requests) == 1
        checkpoint = await saver.aget_tuple(config)
        assert checkpoint is not None
        pending = AgentPendingAction.model_validate(interrupted["pending_action"])

        resumed = await graph.ainvoke_durable(
            _request(),
            _authorization(),
            checkpoint_config=checkpoint.config,
            resume=True,
            resume_decision=AgentDecisionResume(
                decision_id="decision-1",
                action_id=pending.action_id,
                action_version=pending.action_version,
                action_digest=pending.action_digest,
                outcome=DecisionOutcome.APPROVE,
            ).model_dump(mode="json"),
        )

        assert resumed["terminal_reason"] == TerminalReason.COMPLETED.value
        assert resumed["final_response"] == "数据源已创建"
        assert resumed["pending_action"] is None
        assert len(port.executions) == 1
        assert len(planner.requests) == 2
        assert (
            planner.requests[1].observations[-1].status is ObservationStatus.SUCCEEDED
        )

    asyncio.run(run())


def test_durable_decision_resume_does_not_duplicate_pending_authorization_write() -> (
    None
):
    class PendingAuthorizationSaver(InMemorySaver):
        inject_authorization_write = False

        async def aget_tuple(self, config):
            checkpoint = await super().aget_tuple(config)
            if checkpoint is None or not self.inject_authorization_write:
                return checkpoint
            self.inject_authorization_write = False
            return checkpoint._replace(
                pending_writes=[
                    (
                        NULL_TASK_ID,
                        "authorization",
                        _authorization().model_dump(mode="json"),
                    ),
                    *(checkpoint.pending_writes or ()),
                ]
            )

    async def run() -> None:
        saver = PendingAuthorizationSaver()
        planner = SequencePlanner(
            [
                _tool_turn("call-1"),
                PlannerTurn(kind=PlannerTurnKind.FINAL, final_response="数据源已创建"),
            ]
        )
        port = DurableActionPort()
        tool = _write_tool(ReadHandler())
        registry = ToolRegistry((tool,))
        graph = AgentQueryGraph(
            planner,
            registry,
            ToolCallPipeline(registry, ToolAdmissionService(), port),
            AgentRuntimeCapabilities(
                enabled_decision_sources=(DecisionSource.HUMAN,),
            ),
            checkpointer=saver,
        )
        config = {
            "configurable": {
                "thread_id": "run-pending-authorization",
                "checkpoint_ns": "",
            }
        }

        interrupted = await graph.ainvoke_durable(
            _request(),
            _authorization(),
            checkpoint_config=config,
        )
        pending = AgentPendingAction.model_validate(interrupted["pending_action"])
        checkpoint = await saver.aget_tuple(config)
        assert checkpoint is not None
        saver.inject_authorization_write = True

        resumed = await graph.ainvoke_durable(
            _request(),
            _authorization(),
            checkpoint_config=checkpoint.config,
            resume=True,
            resume_decision=AgentDecisionResume(
                decision_id="decision-1",
                action_id=pending.action_id,
                action_version=pending.action_version,
                action_digest=pending.action_digest,
                outcome=DecisionOutcome.APPROVE,
            ).model_dump(mode="json"),
        )

        assert resumed["terminal_reason"] == TerminalReason.COMPLETED.value
        assert len(port.executions) == 1

    asyncio.run(run())


def test_resume_input_requires_explicit_durable_resume() -> None:
    graph = AgentRunEngine(SequencePlanner([_input_turn()])).query_graph

    with pytest.raises(ValueError, match="resume=True"):
        asyncio.run(
            graph.ainvoke_durable(
                _request(),
                _authorization(),
                checkpoint_config=None,
                resume_input={
                    "pending_input_id": "input_1",
                    "pending_input_version": 1,
                    "answers": {"target_role": "后端工程师"},
                },
            )
        )


def test_durable_resume_requires_an_exact_authoritative_checkpoint() -> None:
    planner = SequencePlanner(
        [PlannerTurn(kind=PlannerTurnKind.FINAL, final_response="not reached")]
    )
    graph = AgentRunEngine(planner).query_graph

    with pytest.raises(ValueError, match="exact checkpoint id"):
        asyncio.run(
            graph.ainvoke_durable(
                _request(),
                _authorization(),
                checkpoint_config={
                    "configurable": {
                        "thread_id": "run-1",
                        "checkpoint_ns": "run:run-1:attempt:2",
                    }
                },
                resume=True,
            )
        )

    assert not planner.requests

    with pytest.raises(ValueError, match="exact checkpoint id"):
        asyncio.run(
            graph.ainvoke_durable(
                _request(),
                _authorization(),
                checkpoint_config={
                    "configurable": {
                        "thread_id": "run-1",
                        "checkpoint_ns": "",
                    }
                },
                resume=True,
            )
        )


def test_initial_state_remains_json_safe_for_checkpoint_seed() -> None:
    state = AgentRunEngine(
        SequencePlanner(
            [PlannerTurn(kind=PlannerTurnKind.FINAL, final_response="unused")]
        )
    ).query_graph.initial_state(_request(), _authorization())

    json.dumps(state, allow_nan=False)
    assert state["request"]["run_id"] == "run-1"
    assert state["authorization"]["workspace_id"] == "workspace-1"


def test_query_stops_before_planner_when_mode_or_permission_is_disabled() -> None:
    mode_planner = SequencePlanner(
        [PlannerTurn(kind=PlannerTurnKind.FINAL, final_response="not reached")]
    )
    mode_result = asyncio.run(
        AgentRunEngine(mode_planner).run(
            _request(mode=SupervisionMode.REVIEW_FOR_ME),
            _authorization(),
        )
    )
    assert mode_result.terminal_reason is TerminalReason.DENIED
    assert mode_result.error_code == "AGENT_MODE_DISABLED"
    assert not mode_planner.requests

    permission_planner = SequencePlanner(
        [PlannerTurn(kind=PlannerTurnKind.FINAL, final_response="not reached")]
    )
    permission_result = asyncio.run(
        AgentRunEngine(permission_planner).run(
            _request(),
            _authorization(permissions=(Permission.ANALYSIS_RUN,)),
        )
    )
    assert permission_result.terminal_reason is TerminalReason.DENIED
    assert permission_result.error_code == "AGENT_PERMISSION_MISSING"
    assert not permission_planner.requests


def test_query_counts_physical_llm_requests_including_repairs() -> None:
    planner = SequencePlanner(
        [PlannerTurn(kind=PlannerTurnKind.FINAL, final_response="too expensive")],
        usages=[LLMUsage(requests=2, input_tokens=20, output_tokens=5)],
    )
    result = asyncio.run(
        AgentRunEngine(planner).run(
            _request(budget=AgentBudget(max_llm_requests=1)),
            _authorization(),
        )
    )

    assert result.terminal_reason is TerminalReason.BUDGET_EXHAUSTED
    assert result.error_code == "AGENT_BUDGET_LLM_REQUESTS"
    assert result.final_response is None
    assert result.budget_state.turns == 1
    assert result.budget_state.llm_requests == 2


def test_query_preserves_expected_planner_failure_usage() -> None:
    result = asyncio.run(
        AgentRunEngine(
            FailingPlanner(
                PlannerExecutionError(
                    "PLANNER_OUTPUT_INVALID",
                    LLMUsage(requests=1, input_tokens=20, output_tokens=5),
                )
            )
        ).run(_request(), _authorization())
    )

    assert result.terminal_reason is TerminalReason.FAILED
    assert result.error_code == "PLANNER_OUTPUT_INVALID"
    assert result.budget_state.turns == 1
    assert result.budget_state.llm_requests == 1
    assert result.budget_state.input_tokens == 20


def test_query_rejects_negative_planner_usage_at_boundary() -> None:
    planner = SequencePlanner(
        [PlannerTurn(kind=PlannerTurnKind.FINAL, final_response="invalid")],
        usages=[LLMUsage(requests=-1, input_tokens=-1, output_tokens=0)],
    )

    try:
        asyncio.run(AgentRunEngine(planner).run(_request(), _authorization()))
    except ValueError as error:
        assert "non-negative" in str(error)
    else:
        raise AssertionError("negative provider usage must be rejected")


def test_query_does_not_mask_programming_errors_as_planner_failures() -> None:
    async def run() -> None:
        await AgentRunEngine(FailingPlanner(RuntimeError("programming defect"))).run(
            _request(), _authorization()
        )

    try:
        asyncio.run(run())
    except RuntimeError as error:
        assert str(error) == "programming defect"
    else:
        raise AssertionError("programming errors must escape the query graph")


def test_query_stops_repeated_exact_action_before_second_execution() -> None:
    handler = ReadHandler()
    planner = SequencePlanner([_tool_turn("call-1"), _tool_turn("call-2")])
    progress = RecordingProgressSink()
    registry = ToolRegistry([_read_tool(handler)])
    result = asyncio.run(
        AgentQueryGraph(
            planner,
            registry,
            ToolCallPipeline(registry, ToolAdmissionService()),
            AgentRuntimeCapabilities(),
            progress_sink=progress,
        ).ainvoke(_request(budget=AgentBudget(max_repeated_action=1)), _authorization())
    )

    assert result["terminal_reason"] == TerminalReason.BUDGET_EXHAUSTED.value
    assert result["error_code"] == "AGENT_BUDGET_REPEATED_ACTION"
    assert handler.calls == 1
    assert result["observations"][-1]["error_code"] == "AGENT_BUDGET_EXHAUSTED"
    denied_events = [
        payload
        for event_type, payload, _ in progress.events
        if event_type is AgentRunEventType.RUN_TOOL_RESULT
        and payload["status"] == "denied"
    ]
    assert len(denied_events) == 1
    assert denied_events[0]["error_code"] == "AGENT_BUDGET_EXHAUSTED"


def test_r2_tool_ends_at_human_decision_boundary_without_side_effect() -> None:
    handler = ReadHandler()
    action_port = DurableActionPort()
    planner = SequencePlanner([_tool_turn("call-1")])
    result = asyncio.run(
        AgentRunEngine(
            planner,
            ToolRegistry([_write_tool(handler)]),
            action_port=action_port,
        ).run(_request(), _authorization())
    )

    assert result.terminal_reason is TerminalReason.WAITING_HUMAN
    assert result.pending_call_id == "call-1"
    assert result.observations[-1].status is ObservationStatus.WAITING_HUMAN
    assert result.observations[-1].pending_action is not None
    assert action_port.proposals == 1
    assert handler.calls == 0


def test_runtime_risk_capability_hides_tool_from_planner_catalog() -> None:
    planner = SequencePlanner(
        [PlannerTurn(kind=PlannerTurnKind.FINAL, final_response="done")]
    )
    engine = AgentRunEngine(
        planner,
        ToolRegistry([_write_tool(ReadHandler())]),
        capabilities=AgentRuntimeCapabilities(maximum_tool_risk=RiskLevel.R1),
    )

    result = asyncio.run(engine.run(_request(), _authorization()))

    assert result.terminal_reason is TerminalReason.COMPLETED
    assert planner.requests[0].tools == ()


def test_query_rejects_call_id_reuse_across_turns() -> None:
    handler = ReadHandler()
    planner = SequencePlanner([_tool_turn("call-1"), _tool_turn("call-1")])

    result = asyncio.run(
        AgentRunEngine(planner, ToolRegistry([_read_tool(handler)])).run(
            _request(),
            _authorization(),
        )
    )

    assert result.terminal_reason is TerminalReason.FAILED
    assert result.error_code == "PLANNER_CALL_ID_REUSED"
    assert handler.calls == 1


def _request(
    *,
    mode: SupervisionMode = SupervisionMode.ASK_ME,
    budget: AgentBudget | None = None,
    reasoning_effort: ReasoningEffort | None = None,
    user_message: str = "Find job-1",
) -> AgentRunRequest:
    return AgentRunRequest(
        run_id="run-1",
        session_id="session-1",
        workflow_name="analysis-query",
        workflow_version="1",
        purpose="Answer a bounded analysis question",
        mode=mode,
        reasoning_effort=reasoning_effort,
        user_message=user_message,
        budget=budget or AgentBudget(),
    )


def _authorization(
    *,
    permissions: tuple[Permission, ...] = (
        Permission.AGENT_RUN,
        Permission.ANALYSIS_RUN,
    ),
) -> AgentAuthorizationSnapshot:
    return AgentAuthorizationSnapshot(
        snapshot_ref=VersionedRef(id="authz", revision=1),
        actor_id="actor-1",
        workspace_id="workspace-1",
        permissions=permissions,
        workspace_authz_epoch=1,
    )


def _tool_turn(call_id: str) -> PlannerTurn:
    return PlannerTurn(
        kind=PlannerTurnKind.TOOL_CALLS,
        tool_calls=(
            ProposedToolCall(
                call_id=call_id,
                tool_name="analysis.read",
                tool_version="1",
                arguments={"key": "job-1"},
            ),
        ),
    )


def _data_source_tool_turn(call_id: str) -> PlannerTurn:
    return PlannerTurn(
        kind=PlannerTurnKind.TOOL_CALLS,
        tool_calls=(
            ProposedToolCall(
                call_id=call_id,
                tool_name="data_sources.create",
                tool_version="1",
                arguments={
                    "name": "ARTIFEX routing regression source",
                    "source_type": "job_board",
                    "base_url": "https://example.com/jobs",
                    "trust_level": "high",
                },
            ),
        ),
    )


def _input_turn() -> PlannerTurn:
    return PlannerTurn(
        kind=PlannerTurnKind.INPUT_REQUEST,
        input_request=ProposedInputRequest(
            questions=(
                AgentInputQuestion(
                    question_id="target_role",
                    prompt="请提供目标岗位",
                ),
            )
        ),
    )


def _read_tool(handler: ReadHandler) -> RegisteredTool:
    return _tool(
        handler,
        risk_level=RiskLevel.R0,
        side_effect_kind=SideEffectKind.NONE,
        idempotency=IdempotencyStrategy.NONE,
        concurrency=ToolConcurrency.PARALLEL_READ,
        decision_sources=(),
    )


def _write_tool(handler: ReadHandler) -> RegisteredTool:
    return _tool(
        handler,
        risk_level=RiskLevel.R2,
        side_effect_kind=SideEffectKind.LOCAL_TRANSACTION,
        idempotency=IdempotencyStrategy.BUSINESS_KEY,
        concurrency=ToolConcurrency.SERIAL,
        decision_sources=(DecisionSource.HUMAN,),
    )


def _tool(
    handler: ReadHandler,
    *,
    risk_level: RiskLevel,
    side_effect_kind: SideEffectKind,
    idempotency: IdempotencyStrategy,
    concurrency: ToolConcurrency,
    decision_sources: tuple[DecisionSource, ...],
) -> RegisteredTool:
    return RegisteredTool(
        spec=build_tool_spec(
            name="analysis.read",
            version="1",
            description="Read a bounded analysis projection",
            input_model=ReadInput,
            output_model=ReadOutput,
            required_permissions=(Permission.ANALYSIS_RUN,),
            allowed_modes=(SupervisionMode.ASK_ME,),
            allowed_decision_sources=decision_sources,
            risk_level=risk_level,
            impact_class="analysis_projection",
            side_effect_kind=side_effect_kind,
            idempotency=idempotency,
            provider_idempotency_required=False,
            reconciliation=ReconciliationStrategy.NONE,
            concurrency=concurrency,
            timeout_seconds=2,
            max_calls_per_run=4,
            redaction_policy=RedactionPolicy.SAFE_PROJECTION_V1,
        ),
        handler=handler,
        risk_classifier=DeclaredRiskClassifier(),
    )
