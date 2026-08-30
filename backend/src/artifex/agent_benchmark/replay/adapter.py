from __future__ import annotations

from typing import Any
from ..models import AgentBenchmarkCase, AgentBenchmarkResult, BenchmarkContext

class ReplayResultAdapter:
    """Replay an already captured *runtime result* for offline report testing.

    This is intentionally not the production adapter: it is useful for checking
    artifact/report determinism. Production benchmark runs must inject a
    callable that invokes ``AgentRunEngine`` or ``DurableAgentGraphRunner``.
    """
    def __init__(self, records: dict[str, dict[str, Any]], *, agent_version: str = "agent_v1"):
        self.records, self.agent_version = records, agent_version
    async def run_task(self, case: AgentBenchmarkCase, context: BenchmarkContext) -> AgentBenchmarkResult:
        raw = self.records.get(case.task_id)
        if raw is None:
            raise KeyError(f"strict replay result missing: {case.task_id}")
        return AgentBenchmarkResult.model_validate({"benchmark_run_id": "replay", "task_id": case.task_id, "agent_version": self.agent_version, **raw})
