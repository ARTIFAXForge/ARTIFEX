from __future__ import annotations
from collections.abc import Awaitable, Callable
from typing import Any, Protocol
from .models import AgentBenchmarkCase, AgentBenchmarkResult, BenchmarkContext

class AgentRuntimeAdapter(Protocol):
    async def run_task(self, case: AgentBenchmarkCase, context: BenchmarkContext) -> AgentBenchmarkResult: ...

RuntimeCallable = Callable[[AgentBenchmarkCase, BenchmarkContext], Awaitable[dict[str, Any]]]

class CallableRuntimeAdapter:
    """Adapter seam: the supplied callable owns the real ARTIFEX runtime invocation."""
    def __init__(self, runner: RuntimeCallable, *, agent_version: str = "agent_v1", variant: str = "candidate"):
        self.runner, self.agent_version, self.variant = runner, agent_version, variant
    async def run_task(self, case: AgentBenchmarkCase, context: BenchmarkContext) -> AgentBenchmarkResult:
        raw = await self.runner(case, context)
        if isinstance(raw, AgentBenchmarkResult):
            return raw
        return AgentBenchmarkResult.model_validate({"benchmark_run_id": "runtime", "task_id": case.task_id, "agent_version": self.agent_version, "variant": self.variant, **raw})
