from __future__ import annotations
import time
import uuid
from .assertions import AssertionEngine
from .metrics import default_metric_registry
from .models import AgentBenchmarkCase, AgentBenchmarkResult, BenchmarkConfig
from .result_collector import ResultCollector
from .runtime_adapter import AgentRuntimeAdapter
from .artifacts import ArtifactWriter
from .report import write_report

class BenchmarkOrchestrator:
    def __init__(self, adapter: AgentRuntimeAdapter, *, config: BenchmarkConfig | None = None):
        self.adapter, self.config = adapter, config or BenchmarkConfig()
        self.collector = ResultCollector(AssertionEngine())
    async def run(self, cases: list[AgentBenchmarkCase]) -> tuple[list[AgentBenchmarkResult], dict]:
        selected = cases[: self.config.max_cases] if self.config.max_cases else cases
        run_id = f"bench_{uuid.uuid4().hex[:12]}"
        results: list[AgentBenchmarkResult] = []
        for case in selected:
            started = time.perf_counter()
            try:
                result = await self.adapter.run_task(case, case.environment)
                result = result.model_copy(update={"benchmark_run_id": run_id, "latency_ms": result.latency_ms or round((time.perf_counter()-started)*1000)})
                results.append(self.collector.collect(case, result))
            except Exception as exc:
                results.append(AgentBenchmarkResult(benchmark_run_id=run_id, task_id=case.task_id, agent_version=self.config.agent_version, variant=self.config.variant, status="failed", success=False, error=type(exc).__name__ + ": " + str(exc)))
        metrics = default_metric_registry().compute(results)
        ArtifactWriter(self.config.output_dir).write(results, metrics, run_id=run_id, config=self.config.model_dump())
        write_report(str(self.config.output_dir) + "/report.md", results, metrics)
        return results, metrics
