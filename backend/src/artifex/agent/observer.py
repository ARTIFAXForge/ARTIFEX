"""Runtime wiring between the Agent loop and the observability/eval planes.

The core planes (measurement, cost, aggregation, eval subsets, rollout) stay
pure and offline. This module is the thin *runtime bridge* shared by CLI tools,
tests and (optionally) the API: it builds the real planner, wraps it with the
usage recorder, and exposes a ``LiveAgentEvalSubject`` that drives the real
``AgentRunEngine`` for each eval case.

Keeping the bridge here means the CLI never needs to hand-roll a duplicate
live subject or planner; the production worker can reuse the same recorder
wrapper without importing CLI internals.
"""

from __future__ import annotations

from typing import Any

from artifex.agent.evaluation.live import LiveAgentEvalSubject, engine_runner
from artifex.agent.engine import AgentRunEngine
from artifex.agent.observability.recorder import PlannerUsageRecorder
from artifex.agent.observability.records import UsageRecordSink
from artifex.agent.planner import AgentTurnPlanner, StructuredAgentTurnPlanner
from artifex.core.settings import LLMScenarioName, Settings
from artifex.llm import (
    LLMCapacityLimiter,
    StructuredLLMRuntime,
    build_llm_model_settings,
)


def build_agent_planner(
    runtime: StructuredLLMRuntime,
    settings: Settings,
    *,
    capacity_limiter: LLMCapacityLimiter | None = None,
    workflow: LLMScenarioName = "agent_planner",
) -> AgentTurnPlanner:
    """Assemble one production-shaped planner for an explicit LLM scenario."""
    limiter = capacity_limiter or LLMCapacityLimiter(settings.llm_concurrency)
    profile = settings.llm_profile(workflow)
    return StructuredAgentTurnPlanner(
        runtime,
        limiter,
        timeout_seconds=profile.timeout_seconds,
        retries=profile.max_retries,
        model_settings=build_llm_model_settings(profile),
        reasoning_settings_factory=lambda effort: build_llm_model_settings(
            profile,
            reasoning_effort=effort,
        ),
    )


def build_observed_planner(
    planner: AgentTurnPlanner,
    sink: UsageRecordSink,
    *,
    node: str = "planner",
) -> PlannerUsageRecorder:
    """Wrap a planner so every turn's usage is persisted without failing it."""
    return PlannerUsageRecorder(planner, sink, node=node)


def build_live_engine_subject(
    runtime: StructuredLLMRuntime,
    settings: Settings,
    *,
    planner: AgentTurnPlanner | None = None,
    **kwargs: Any,
) -> LiveAgentEvalSubject:
    """Run eval cases through the real Agent loop (no fixtures).

    ``kwargs`` are forwarded to :class:`LiveAgentEvalSubject` (e.g. ``session_id``,
    ``workflow_name``, ``workflow_version``, ``workspace_id``, ``authorization``).
    """
    engine = AgentRunEngine(
        planner
        if planner is not None
        else build_agent_planner(runtime, settings)
    )
    return LiveAgentEvalSubject(engine_runner(engine), **kwargs)


__all__ = [
    "build_agent_planner",
    "build_live_engine_subject",
    "build_observed_planner",
]
