"""Execute one bounded real ARTIFEX Agent Runtime benchmark smoke case.

The LLM key is read in-process from the explicitly supplied env file and is
never written to benchmark artifacts. This driver uses AgentRunEngine and the
frozen ARTIFEX Tool contracts. Server-bound reads use deterministic handlers
when the benchmark case declares ``tool_mode=replay``.
"""
from __future__ import annotations

import argparse
import asyncio
from dataclasses import replace
from pathlib import Path
import time

from dotenv import dotenv_values
from pydantic import SecretStr

from artifex.agent import (
    AgentAuthorizationSnapshot,
    AgentBudget,
    AgentPendingAction,
    AgentRunEngine,
    AgentRunRequest,
    VersionedRef,
)
from artifex.agent.authorization import permissions_for_role
from artifex.agent_benchmark import BenchmarkConfig, BenchmarkOrchestrator, DatasetLoader
from artifex.agent_benchmark.models import AgentBenchmarkCase, BenchmarkContext
from artifex.agent_benchmark.runtime_adapter import CallableRuntimeAdapter
from artifex.agent.planner import StructuredAgentTurnPlanner
from artifex.agent.runtime import F1B_RUNTIME_CAPABILITIES, F1B_TOOL_REGISTRY
from artifex.agent.tools import ToolRegistry
from artifex.agent.tools.jobs import SearchJobsToolOutput
from artifex.agent.tools.spec import RegisteredTool
from artifex.core.settings import LLMProfileSettings
from artifex.identity.permissions import WorkspaceRole
from artifex.llm import LLMCapacityLimiter, build_llm_model_settings, create_llm_runtime


class _UserRoleRuntime:
    """Provider compatibility shim for endpoints that reject system roles."""

    def __init__(self, runtime):
        self._runtime = runtime

    async def run(self, *, instructions, prompt, **kwargs):
        combined = f"{instructions}\n\n{prompt}" if instructions else prompt
        return await self._runtime.run(instructions="", prompt=combined, **kwargs)

    def __getattr__(self, name):
        return getattr(self._runtime, name)


class _CapturingPlanner:
    """Expose proposed arguments to the benchmark without persisting them."""

    def __init__(self, delegate):
        self._delegate = delegate
        self.arguments_by_call_id: dict[str, dict[str, object]] = {}

    def reset(self) -> None:
        self.arguments_by_call_id.clear()

    async def plan(self, request):
        result = await self._delegate.plan(request)
        for call in result.turn.tool_calls:
            self.arguments_by_call_id[call.call_id] = dict(call.arguments)
        return result


class _ReplayJobSearchHandler:
    """Return a schema-valid offline result without weakening the Tool spec."""

    async def invoke(self, value, *, context):
        del value, context
        return SearchJobsToolOutput(
            items=(),
            has_more=False,
            query_backend="postgres",
            unresolved_skill_ids=(),
            unresolved_skill_names=(),
            unresolved_field_codes=(),
        )


class _ReplayActionPort:
    """Materialize the formal approval boundary without executing a write."""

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
        return AgentPendingAction(
            action_id=f"action_{call.call_id}",
            action_version=1,
            action_digest="a" * 64,
            invocation_id=f"invocation_{call.call_id}",
            call_id=call.call_id,
            tool_name=call.tool_name,
            tool_version=call.tool_version,
            input_digest=input_digest,
            risk_level=risk.effective_risk,
            summary={"operation": call.tool_name},
        )

    async def execute(self, pending, decision, *, context):
        del pending, decision, context
        raise AssertionError("replay benchmark must stop before write execution")


def _replay_registry() -> ToolRegistry:
    """Clone every visible production Tool and replace only unbound reads."""

    permissions = permissions_for_role(
        WorkspaceRole.OWNER,
        reviewer_can_run_agent=False,
    )
    registered_tools: list[RegisteredTool] = []
    for entry in F1B_TOOL_REGISTRY.visible_tools(
        mode="ask_me",
        permissions=permissions,
        maximum_risk=F1B_RUNTIME_CAPABILITIES.maximum_tool_risk,
    ):
        registered = F1B_TOOL_REGISTRY.resolve(entry.name, entry.version)
        if (entry.name, entry.version) == ("jobs.search", "1"):
            registered = RegisteredTool(
                spec=registered.spec,
                handler=_ReplayJobSearchHandler(),
                risk_classifier=registered.risk_classifier,
            )
        registered_tools.append(registered)
    return ToolRegistry(
        registered_tools,
        maximum_risk=F1B_RUNTIME_CAPABILITIES.maximum_tool_risk,
    )


def _profile(env_file: Path) -> LLMProfileSettings:
    values = {key: value for key, value in dotenv_values(env_file).items() if value is not None}
    required = ("ARTIFEX_LLM_BASE_URL", "ARTIFEX_LLM_API_KEY", "ARTIFEX_LLM_MODEL")
    missing = [key for key in required if not values.get(key)]
    if missing:
        raise RuntimeError(f"missing required LLM settings: {', '.join(missing)}")

    def optional_bool(name: str, default: bool | None) -> bool | None:
        value = values.get(name)
        if value is None or not str(value).strip():
            return default
        normalized = str(value).strip().lower()
        if normalized in {"1", "true", "yes", "on"}:
            return True
        if normalized in {"0", "false", "no", "off"}:
            return False
        raise RuntimeError(f"{name} must be a boolean")

    request_settings = {
        request_key: float(values[env_key])
        for env_key, request_key in (
            ("ARTIFEX_LLM_TOP_P", "top_p"),
            ("ARTIFEX_LLM_FREQUENCY_PENALTY", "frequency_penalty"),
            ("ARTIFEX_LLM_PRESENCE_PENALTY", "presence_penalty"),
        )
        if values.get(env_key) is not None
    }
    return LLMProfileSettings(
        profile_id="e2e-agent-planner",
        provider_id="env-direct",
        base_url=str(values["ARTIFEX_LLM_BASE_URL"]),
        api_key=SecretStr(str(values["ARTIFEX_LLM_API_KEY"])),
        model=str(values.get("QWEN_STRUCTURED_MODEL") or values["ARTIFEX_LLM_MODEL"]),
        timeout_seconds=float(values.get("ARTIFEX_LLM_TIMEOUT_SECONDS", "60")),
        max_retries=int(values.get("ARTIFEX_LLM_MAX_RETRIES", "1")),
        temperature=float(values.get("ARTIFEX_LLM_TEMPERATURE", "0.0")),
        request_max_output_tokens=(
            int(values["ARTIFEX_LLM_REQUEST_MAX_OUTPUT_TOKENS"])
            if values.get("ARTIFEX_LLM_REQUEST_MAX_OUTPUT_TOKENS") is not None
            else None
        ),
        thinking_enabled=optional_bool("ARTIFEX_LLM_THINKING_ENABLED", False),
        reasoning_effort=values.get("ARTIFEX_LLM_REASONING_EFFORT") or None,
        request_settings=request_settings,
    )


def _case_adapter(profile: LLMProfileSettings):
    runtime = create_llm_runtime(profile)
    # This configured Alibaba-compatible endpoint rejects the system role.
    runtime.request_capabilities = replace(
        runtime.request_capabilities,
        system_prompt_role="user",
    )
    runtime.output_strategy = "json_object"
    tool_registry = _replay_registry()
    planner = _CapturingPlanner(
        StructuredAgentTurnPlanner(
            _UserRoleRuntime(runtime),
            LLMCapacityLimiter(1),
            timeout_seconds=profile.timeout_seconds,
            retries=profile.max_retries,
            model_settings=build_llm_model_settings(profile),
            tool_registry=tool_registry,
        )
    )
    engine = AgentRunEngine(
        planner,
        tool_registry,
        capabilities=F1B_RUNTIME_CAPABILITIES,
        action_port=_ReplayActionPort(),
    )

    async def run(case: AgentBenchmarkCase, context: BenchmarkContext):
        planner.reset()
        run_id = f"bench-e2e-{case.task_id}"
        request = AgentRunRequest(
            run_id=run_id,
            session_id="benchmark-e2e-session",
            workflow_name="agent_benchmark_e2e",
            workflow_version="1",
            purpose=case.description,
            mode="ask_me",
            user_message=str(case.input.get("message", case.description)),
            budget=AgentBudget(max_turns=2, max_llm_requests=2, max_tool_calls=2),
        )
        authorization = AgentAuthorizationSnapshot(
            snapshot_ref=VersionedRef(id="benchmark-e2e-authz", revision=1),
            actor_id="benchmark-e2e",
            workspace_id=context.workspace_fixture,
            permissions=permissions_for_role(
                WorkspaceRole.OWNER,
                reviewer_can_run_agent=False,
            ),
            workspace_authz_epoch=0,
        )
        started = time.perf_counter()
        try:
            result = await engine.run(request, authorization)
            trace_items: list[dict[str, object]] = []
            for item in result.observations:
                payload = item.model_dump(mode="json")
                arguments = planner.arguments_by_call_id.get(item.call_id)
                if arguments is not None:
                    payload["arguments"] = arguments
                if item.pending_action is not None:
                    payload["approval_state"] = "pending"
                trace_items.append(payload)
            trace = tuple(trace_items)
            return {
                "status": result.terminal_reason.value,
                "success": False,
                "steps": result.budget_state.turns,
                "tool_calls": result.budget_state.tool_calls,
                "llm_requests": result.budget_state.llm_requests,
                "input_tokens": result.budget_state.input_tokens,
                "output_tokens": result.budget_state.output_tokens,
                "final_answer": result.final_response,
                "error": result.error_code,
                "trace": trace,
            }
        finally:
            _ = started

    async def close():
        await runtime.close()

    return run, close


async def _main(args: argparse.Namespace) -> int:
    profile = _profile(args.env_file)
    runner, close = _case_adapter(profile)
    try:
        cases = DatasetLoader().load_directory(args.dataset, category=args.category)
        config = BenchmarkConfig(
            name="agent-runtime-e2e",
            agent_version="agent-runtime-current",
            variant="candidate",
            output_dir=str(args.output),
            seed=42,
            max_cases=args.max_cases,
        )
        results, metrics = await BenchmarkOrchestrator(
            CallableRuntimeAdapter(runner, agent_version=config.agent_version),
            config=config,
        ).run(cases)
        print(f"report: {(Path(args.output) / 'report.md').resolve()}")
        print(f"cases={len(results)} passed={sum(item.success for item in results)} metrics={metrics}")
        return 0 if all(item.success for item in results) else 1
    finally:
        await close()


def main() -> int:
    parser = argparse.ArgumentParser(description="Run a bounded real ARTIFEX Agent Runtime E2E benchmark")
    parser.add_argument("--env-file", type=Path, required=True)
    parser.add_argument("--dataset", type=Path, default=Path("../benchmarks/agent/datasets"))
    parser.add_argument("--category", default="clarification")
    parser.add_argument("--max-cases", type=int, default=1)
    parser.add_argument("--output", type=Path, default=Path("../outputs/agent-runtime-e2e"))
    return asyncio.run(_main(parser.parse_args()))


if __name__ == "__main__":
    raise SystemExit(main())
