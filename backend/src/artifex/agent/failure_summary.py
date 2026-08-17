"""Automatic user-facing explanation for a Run that reached manual repair."""

from __future__ import annotations

import asyncio
from dataclasses import dataclass
from typing import Protocol

from loguru import logger

from artifex.agent.contracts import PlannerRequest, PlannerTurnKind, SupervisionMode
from artifex.agent.planner import AgentTurnPlanner
from artifex.llm.prompts.agent import (
    AGENT_FAILURE_SUMMARY_INSTRUCTIONS,
    render_agent_failure_summary_prompt,
)


@dataclass(frozen=True, slots=True)
class AgentFailureSummaryContext:
    """Safe, server-owned metadata supplied to the terminal explanation call."""

    workspace_id: str
    run_id: str
    attempt_count: int
    recovery_count: int
    error_code: str
    terminal_reason: str


class AgentFailureSummaryGenerator(Protocol):
    async def generate(self, context: AgentFailureSummaryContext) -> str: ...


class DeterministicAgentFailureSummaryGenerator:
    """Fallback that always exposes the durable failure metadata."""

    async def generate(self, context: AgentFailureSummaryContext) -> str:
        return deterministic_failure_summary(context)


class LLMAgentFailureSummaryGenerator:
    """Make one bounded Planner call, falling back without reopening the Run."""

    def __init__(self, planner: AgentTurnPlanner) -> None:
        self._planner = planner
        self._fallback = DeterministicAgentFailureSummaryGenerator()

    async def generate(self, context: AgentFailureSummaryContext) -> str:
        payload = {
            "run_id": context.run_id,
            "attempt_count": context.attempt_count,
            "recovery_count": context.recovery_count,
            "error_code": context.error_code,
            "terminal_reason": context.terminal_reason,
        }
        request = PlannerRequest(
            run_id=context.run_id,
            workspace_id=context.workspace_id,
            actor_id="agent-runtime",
            workflow_name="manual-repair-summary",
            workflow_version="1",
            purpose="解释 Agent Run 为什么进入人工修复终态",
            mode=SupervisionMode.ASK_ME,
            user_message=(
                AGENT_FAILURE_SUMMARY_INSTRUCTIONS
                + "\n\n"
                + render_agent_failure_summary_prompt(payload)
            ),
            observations=(),
            tools=(),
            turn_number=1,
            remaining_llm_requests=1,
        )
        try:
            planned = await self._planner.plan(request)
        except asyncio.CancelledError:
            raise
        except Exception as error:
            logger.warning(
                "Manual-repair LLM summary failed; using deterministic fallback: "
                "run_id={}, error={}",
                context.run_id,
                type(error).__name__,
            )
            return await self._fallback.generate(context)

        response = planned.turn.final_response
        if planned.turn.kind is not PlannerTurnKind.FINAL or not response:
            logger.warning(
                "Manual-repair LLM summary returned a non-final turn; "
                "using deterministic fallback: run_id={}",
                context.run_id,
            )
            return await self._fallback.generate(context)
        return _with_durable_failure_metadata(context, response)


def deterministic_failure_summary(context: AgentFailureSummaryContext) -> str:
    reason = {
        "recovery_limit_exceeded": "自动恢复尝试已达到上限，服务端已停止继续重试。",
        "lease_lost": "运行失去了有效的服务端租约，服务端已停止继续执行。",
    }.get(
        context.terminal_reason,
        "服务端无法在当前运行上下文中安全继续执行，因此已停止自动恢复。",
    )
    return (
        f"失败信息：{context.error_code}\n"
        f"失败原因：{context.terminal_reason}。{reason}\n"
        f"运行 {context.run_id} 已进入人工修复终态；已完成的工具副作用请以工具回执为准。"
    )


def _with_durable_failure_metadata(
    context: AgentFailureSummaryContext,
    response: str,
) -> str:
    explanation = response.strip()
    if not explanation:
        return deterministic_failure_summary(context)
    return (
        f"失败信息：{context.error_code}\n"
        f"失败原因：{context.terminal_reason}\n\n"
        f"{explanation}"
    )


__all__ = [
    "AgentFailureSummaryContext",
    "AgentFailureSummaryGenerator",
    "DeterministicAgentFailureSummaryGenerator",
    "LLMAgentFailureSummaryGenerator",
    "deterministic_failure_summary",
]
