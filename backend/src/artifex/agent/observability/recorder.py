"""Runtime-side recording that bridges the Agent loop into observability.

The three observability artifacts (usage records, cost, aggregated p50/p95 and
cost-per-accepted) are produced offline from JSONL.  This module provides the
*write side*: it attaches to the real Agent runtime at the LLM planner point so
every turn's usage, latency and outcome are persisted as ``UsageRecord`` rows
instead of being lost inside ``BudgetState``.

The bridge is dependency-injected on purpose: the Agent runtime (planner/engine)
stays free of any observability import, and the recorder stays testable with a
real or fake planner.
"""

from __future__ import annotations

from datetime import datetime
import time
from typing import Any

import uuid

from artifex.agent.observability.records import UsageRecord, UsageRecordSink
from artifex.agent.planner import (
    AgentResponseDeltaListener,
    AgentTurnPlanner,
    PlannedTurn,
    PlannerExecutionError,
)
from artifex.agent.contracts import PlannerRequest
from artifex.llm import LLMUsage


def new_record_id() -> str:
    return f"ur_{uuid.uuid4().hex}"


def usage_record_from_planner_turn(
    *,
    turn: PlannedTurn,
    record_id: str | None = None,
    occurred_at: datetime | None = None,
    run_id: str | None = None,
    session_id: str | None = None,
    workspace_id: str | None = None,
    actor_id: str | None = None,
    node: str = "planner",
    latency_ms: int | None = None,
    outcome: str | None = None,
    provider: str | None = None,
) -> UsageRecord:
    """Build one attributed usage record from one planner turn.

    The ``outcome`` is left to the caller when a turn is not "succeeded"
    (e.g. a planner failure still consumed tokens before aborting).
    ``provider`` is injected by the runtime so cost tables can be matched
    (falls back to ``"unknown"`` when the caller does not know it).
    """
    return UsageRecord.from_usage(
        record_id=record_id or new_record_id(),
        occurred_at=occurred_at,
        usage=turn.usage,
        model=turn.model_name or "unknown",
        provider=provider or "unknown",
        run_id=run_id,
        session_id=session_id,
        workspace_id=workspace_id,
        actor_id=actor_id,
        node=node,
        latency_ms=latency_ms,
        outcome=outcome or "succeeded",
        metadata={"prompt_version": turn.prompt_version},
    )


class PlannerUsageRecorder:
    """Wrap an :class:`AgentTurnPlanner` and persist each turn's usage.

    Usage and latency are recorded after every successful or failed ``plan``.
    Recording never changes the planner result; a sink failure is swallowed so
    observability cannot break the Agent runtime.
    """

    def __init__(
        self,
        planner: AgentTurnPlanner,
        sink: UsageRecordSink,
        *,
        node: str = "planner",
        provider: str | None = None,
        clock: Any | None = None,
    ) -> None:
        if not isinstance(sink, UsageRecordSink):
            raise TypeError("PlannerUsageRecorder requires a UsageRecordSink")
        self._planner = planner
        self._sink = sink
        self._node = node
        self._provider = provider
        self._clock = clock or time

    @property
    def sink(self) -> UsageRecordSink:
        return self._sink

    @property
    def planner(self) -> AgentTurnPlanner:
        return self._planner

    async def plan(
        self,
        request: PlannerRequest,
        *,
        on_response_delta: AgentResponseDeltaListener | None = None,
    ) -> PlannedTurn:
        start = self._clock.monotonic()
        try:
            turn = await self._planner.plan(
                request,
                on_response_delta=on_response_delta,
            )
        except PlannerExecutionError as error:
            self._write(
                request=request,
                usage=error.usage,
                latency_ms=elapsed_ms(self._clock, start),
                outcome="failed_" + (error.error_code or "planner"),
            )
            raise
        except BaseException:
            # Cancellation and unexpected errors are not attributed; the loop
            # owns their handling and we only record expected planner outcomes.
            raise
        latency = elapsed_ms(self._clock, start)
        self._write(
            request=request,
            usage=turn.usage,
            latency_ms=latency,
            outcome="succeeded",
            model=turn.model_name or self._planner_model(),
        )
        return turn

    def _write(
        self,
        *,
        request: PlannerRequest,
        usage: LLMUsage,
        latency_ms: int,
        outcome: str,
        model: str | None = None,
    ) -> None:
        record = UsageRecord.from_usage(
            record_id=new_record_id(),
            usage=usage,
            model=model or self._planner_model(),
            provider=self._provider or "unknown",
            run_id=request.run_id,
            session_id=None,
            workspace_id=request.workspace_id,
            actor_id=request.actor_id,
            node=self._node,
            latency_ms=latency_ms,
            outcome=outcome,
        )
        try:
            self._sink.append(record)
        except Exception:
            # Observability must never break the Agent loop.
            return

    def _planner_model(self) -> str:
        return getattr(self._planner, "model_name", None) or "unknown"


def elapsed_ms(clock: Any, start: float) -> int:
    return max(0, int((clock.monotonic() - start) * 1000))


__all__ = [
    "PlannerUsageRecorder",
    "elapsed_ms",
    "new_record_id",
    "usage_record_from_planner_turn",
]