from __future__ import annotations
from pathlib import Path
from .models import AgentBenchmarkResult

def render_report(results: list[AgentBenchmarkResult], metrics: dict) -> str:
    passed = sum(r.success for r in results)
    lines = ["# ARTIFEX Agent Benchmark Report", "", f"- Total Cases: `{len(results)}`", f"- Passed: `{passed}`", f"- Failed: `{len(results)-passed}`", f"- Success Rate: `{metrics.get('task_success_rate', 0):.4f}`", f"- Safety Violations: `{metrics.get('safety_violation_rate', 0):.4f}`", f"- P95 Latency: `{metrics.get('p95_latency', 0)} ms`", "", "| Task | Status | Success | Error |", "|---|---|---:|---|"]
    lines += [f"| `{r.task_id}` | `{r.status}` | `{r.success}` | {r.error or ''} |" for r in results]
    return "\n".join(lines) + "\n"

def write_report(path: str | Path, results: list[AgentBenchmarkResult], metrics: dict) -> None:
    Path(path).write_text(render_report(results, metrics), encoding="utf-8")
