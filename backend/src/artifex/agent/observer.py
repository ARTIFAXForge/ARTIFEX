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
from artifex.agent.tools.registry import ToolRegistry
from artifex.core.reasoning import ReasoningEffort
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
    tool_registry: ToolRegistry | None = None,
) -> AgentTurnPlanner:
    """Assemble one production-shaped planner for an explicit LLM scenario."""
    limiter = capacity_limiter or LLMCapacityLimiter(settings.llm_concurrency)
    profile = settings.llm_profile(workflow)
    profiles_by_model = {
        item.model: item for item in settings.llm_available_models(workflow)
    }
    if profile.model not in profiles_by_model:
        raise ValueError("Agent 默认模型必须存在于同 Provider 可用模型目录")

    def model_settings_for(
        model: str | None,
        effort: ReasoningEffort | None,
    ) -> dict[str, Any]:
        selected = profiles_by_model[model or profile.model]
        if effort is None:
            # ``build_llm_model_settings`` deliberately distinguishes an
            # omitted override from an explicit ``None``.  The Agent contract
            # uses ``None`` here to mean "use the selected model's default";
            # disabling reasoning is represented explicitly by ``OFF``.
            return build_llm_model_settings(selected)
        return build_llm_model_settings(
            selected,
            reasoning_effort=effort,
        )

    return StructuredAgentTurnPlanner(
        runtime,
        limiter,
        timeout_seconds=profile.timeout_seconds,
        retries=profile.max_retries,
        model_settings=build_llm_model_settings(profile),
        model_settings_factory=model_settings_for,
        tool_registry=tool_registry,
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
        planner if planner is not None else build_agent_planner(runtime, settings)
    )
    return LiveAgentEvalSubject(engine_runner(engine), **kwargs)


__all__ = [
    "build_agent_planner",
    "build_live_engine_subject",
    "build_observed_planner",
]
