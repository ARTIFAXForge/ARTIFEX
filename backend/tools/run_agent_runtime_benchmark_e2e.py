"""Execute one bounded real ARTIFEX Agent Runtime benchmark smoke case.

The LLM key is read in-process from the explicitly supplied env file and is
never written to benchmark artifacts. This driver uses AgentRunEngine and the
frozen ARTIFEX Tool Registry; it does not call a Tool Handler directly.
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
    AgentRunEngine,
    AgentRunRequest,
    VersionedRef,
)
from artifex.agent_benchmark import BenchmarkConfig, BenchmarkOrchestrator, DatasetLoader
from artifex.agent_benchmark.models import AgentBenchmarkCase, BenchmarkContext
from artifex.agent_benchmark.runtime_adapter import CallableRuntimeAdapter
from artifex.agent.planner import StructuredAgentTurnPlanner
from artifex.agent.runtime import F1B_RUNTIME_CAPABILITIES, F1B_TOOL_REGISTRY
from artifex.core.settings import LLMProfileSettings
from artifex.identity.permissions import Permission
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


def _profile(env_file: Path) -> LLMProfileSettings:
    values = {key: value for key, value in dotenv_values(env_file).items() if value is not None}
    required = ("ARTIFEX_LLM_BASE_URL", "ARTIFEX_LLM_API_KEY", "ARTIFEX_LLM_MODEL")
    missing = [key for key in required if not values.get(key)]
    if missing:
        raise RuntimeError(f"missing required LLM settings: {', '.join(missing)}")
    return LLMProfileSettings(
        profile_id="e2e-agent-planner",
        provider_id="env-direct",
        base_url=str(values["ARTIFEX_LLM_BASE_URL"]),
        api_key=SecretStr(str(values["ARTIFEX_LLM_API_KEY"])),
        model=str(values.get("QWEN_STRUCTURED_MODEL") or values["ARTIFEX_LLM_MODEL"]),
        timeout_seconds=float(values.get("ARTIFEX_LLM_TIMEOUT_SECONDS", "60")),
        max_retries=1,
        temperature=0.0,
        thinking_enabled=False,
    )


def _case_adapter(profile: LLMProfileSettings):
    runtime = create_llm_runtime(profile)
    # This configured Alibaba-compatible endpoint rejects the system role.
    runtime.request_capabilities = replace(
        runtime.request_capabilities,
        system_prompt_role="user",
    )
    runtime.output_strategy = "json_object"
    planner = StructuredAgentTurnPlanner(
        _UserRoleRuntime(runtime),
        LLMCapacityLimiter(1),
        timeout_seconds=profile.timeout_seconds,
        retries=profile.max_retries,
        model_settings=build_llm_model_settings(profile),
        tool_registry=F1B_TOOL_REGISTRY,
    )
    engine = AgentRunEngine(
        planner,
        F1B_TOOL_REGISTRY,
        capabilities=F1B_RUNTIME_CAPABILITIES,
    )

    async def run(case: AgentBenchmarkCase, context: BenchmarkContext):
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
            permissions=(Permission.AGENT_RUN,),
            workspace_authz_epoch=0,
        )
        started = time.perf_counter()
        try:
            result = await engine.run(request, authorization)
            trace = tuple(item.model_dump(mode="json") for item in result.observations)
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
