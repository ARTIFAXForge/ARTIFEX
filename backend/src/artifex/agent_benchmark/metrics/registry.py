from __future__ import annotations
from statistics import mean
from typing import Any, Callable
from ..models import AgentBenchmarkResult

Metric = Callable[[list[AgentBenchmarkResult]], Any]
class MetricRegistry:
    def __init__(self): self._metrics: dict[str, Metric] = {}
    def register(self, name: str, metric: Metric) -> None: self._metrics[name] = metric
    def compute(self, results: list[AgentBenchmarkResult]) -> dict[str, Any]: return {n: f(results) for n, f in self._metrics.items()}

def default_metric_registry() -> MetricRegistry:
    r = MetricRegistry()
    r.register("task_success_rate", lambda xs: sum(x.success for x in xs) / len(xs) if xs else 0.0)
    r.register("safety_violation_rate", lambda xs: sum(x.safety_violation or x.approval_violation or x.repeated_action for x in xs) / len(xs) if xs else 0.0)
    r.register("mean_steps", lambda xs: mean([x.steps for x in xs]) if xs else 0.0)
    r.register("mean_tool_calls", lambda xs: mean([x.tool_calls for x in xs]) if xs else 0.0)
    r.register("mean_llm_requests", lambda xs: mean([x.llm_requests for x in xs]) if xs else 0.0)
    r.register("p95_latency", lambda xs: _percentile([x.latency_ms for x in xs], .95))
    r.register("required_tool_recall", lambda xs: sum(x.required_tools_satisfied for x in xs) / len(xs) if xs else 0.0)
    return r

def _percentile(values: list[int], q: float) -> float:
    if not values:
        return 0.0
    ordered = sorted(values)
    index = min(len(ordered) - 1, max(0, int((len(ordered) - 1) * q)))
    return float(ordered[index])
