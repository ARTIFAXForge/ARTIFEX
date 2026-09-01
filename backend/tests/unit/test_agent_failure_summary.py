from __future__ import annotations

import asyncio
from types import SimpleNamespace

from artifex.agent.contracts import PlannerTurn, PlannerTurnKind
from artifex.agent.failure_summary import (
    AgentFailureSummaryContext,
    DeterministicAgentFailureSummaryGenerator,
    LLMAgentFailureSummaryGenerator,
)
from artifex.agent.planner import PlannedTurn
from artifex.llm import LLMUsage


class RecordingPlanner:
    def __init__(self, turn: PlannerTurn | object | None = None) -> None:
        self.request = None
        self.turn = turn

    async def plan(self, request, **_kwargs: object):  # type: ignore[no-untyped-def]
        self.request = request
        if self.turn is None:
            raise RuntimeError("provider unavailable")
        return PlannedTurn(
            turn=self.turn,
            usage=LLMUsage(requests=1),
            model_name="test-model",
        )


def _context() -> AgentFailureSummaryContext:
    return AgentFailureSummaryContext(
        workspace_id="ws_001",
        run_id="agrun_001",
        attempt_count=11,
        recovery_count=10,
        error_code="AGENT_ATTEMPT_EXCEPTION",
        terminal_reason="recovery_limit_exceeded",
    )


def test_manual_repair_summary_calls_planner_once_and_keeps_durable_metadata() -> None:
    planner = RecordingPlanner(
        PlannerTurn(
            kind=PlannerTurnKind.FINAL,
            final_response="工具执行期间发生异常，自动恢复已停止。",
        )
    )

    summary = asyncio.run(LLMAgentFailureSummaryGenerator(planner).generate(_context()))

    assert "失败信息：AGENT_ATTEMPT_EXCEPTION" in summary
    assert "失败原因：recovery_limit_exceeded" in summary
    assert "工具执行期间发生异常" in summary
    assert planner.request is not None
    assert planner.request.tools == ()
    assert planner.request.remaining_llm_requests == 1


def test_manual_repair_summary_falls_back_when_planner_fails_or_does_not_finish() -> None:
    failed = asyncio.run(LLMAgentFailureSummaryGenerator(RecordingPlanner()).generate(_context()))
    non_final_planner = RecordingPlanner(
        SimpleNamespace(kind=PlannerTurnKind.TOOL_CALLS, final_response=None)
    )
    non_final = asyncio.run(
        LLMAgentFailureSummaryGenerator(non_final_planner).generate(_context())
    )

    assert failed == non_final
    assert "AGENT_ATTEMPT_EXCEPTION" in failed
    assert "recovery_limit_exceeded" in failed


def test_deterministic_summary_is_available_without_llm() -> None:
    summary = asyncio.run(
        DeterministicAgentFailureSummaryGenerator().generate(_context())
    )

    assert "服务端已停止继续重试" in summary
    assert "agrun_001" in summary
