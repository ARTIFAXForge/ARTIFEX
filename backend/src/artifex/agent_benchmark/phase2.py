"""Phase 2 regression runner bound to ARTIFEX's production coordination tests.

The benchmark does not implement a second worker or checkpoint store.  Each
scenario executes the existing production-boundary test through pytest and
records the exact node id and subprocess result as benchmark evidence.
"""

from __future__ import annotations

import asyncio
from dataclasses import dataclass
import subprocess
import sys
import time
from typing import Any

from .models import AgentBenchmarkCase, AgentBenchmarkResult, BenchmarkContext, Expected


@dataclass(frozen=True, slots=True)
class Phase2Scenario:
    task_id: str
    description: str
    nodeid: str


PHASE2_SCENARIOS: tuple[Phase2Scenario, ...] = (
    Phase2Scenario(
        "phase2_worker_restart",
        "Recovery sweep claims a due run after worker restart and commits before graph execution.",
        "tests/unit/test_agent_worker.py::test_recovery_sweep_commits_claim_before_running_graph",
    ),
    Phase2Scenario(
        "phase2_checkpoint_recovery",
        "Durable recovery resumes only from the exact authoritative checkpoint.",
        "tests/unit/test_agent_runtime.py::test_recovery_resumes_only_with_response_bound_to_checkpoint_pending_input",
    ),
    Phase2Scenario(
        "phase2_lease_expired",
        "Lost heartbeat fences the attempt, cancels the graph, and releases the exact lease.",
        "tests/unit/test_agent_worker.py::test_lost_heartbeat_cancels_graph_and_releases_exact_run_claim",
    ),
    Phase2Scenario(
        "phase2_cancelled_run",
        "Cancellation racing with graph execution settles as cancelled without an error retry.",
        "tests/unit/test_agent_worker.py::test_concurrent_cancel_during_graph_refresh_settles_without_error_log",
    ),
    Phase2Scenario(
        "phase2_duplicate_event",
        "A stale or duplicate wakeup is acknowledged without poisoning the queue.",
        "tests/unit/test_agent_worker.py::test_stale_wakeup_is_acked_and_cannot_poison_the_queue",
    ),
    Phase2Scenario(
        "phase2_duplicate_action",
        "Persisted action integrity revalidates exact bindings before accepting a replay.",
        "tests/unit/test_agent_action_integrity.py::test_persisted_data_source_action_recomputes_all_exact_bindings",
    ),
)


def phase2_cases() -> list[AgentBenchmarkCase]:
    return [
        AgentBenchmarkCase(
            task_id=scenario.task_id,
            category="regression",
            description=scenario.description,
            input={"pytest_nodeid": scenario.nodeid},
            environment=BenchmarkContext(),
            expected=Expected(
                final_state="completed",
            ),
            metadata={"phase": 2, "scenario": scenario.task_id, "nodeid": scenario.nodeid},
        )
        for scenario in PHASE2_SCENARIOS
    ]


class Phase2PytestAdapter:
    """Execute one existing ARTIFEX production-boundary test per case."""

    def __init__(self, *, cwd: str, timeout_seconds: float = 120.0) -> None:
        self.cwd = cwd
        self.timeout_seconds = timeout_seconds

    async def run_task(
        self, case: AgentBenchmarkCase, _context: BenchmarkContext
    ) -> AgentBenchmarkResult:
        nodeid = str(case.input["pytest_nodeid"])
        started = time.perf_counter()

        def execute() -> subprocess.CompletedProcess[str]:
            return subprocess.run(
                [sys.executable, "-m", "pytest", nodeid, "-q", "--disable-warnings"],
                cwd=self.cwd,
                text=True,
                capture_output=True,
                timeout=self.timeout_seconds,
                check=False,
            )

        try:
            completed = await asyncio.to_thread(execute)
            error = None if completed.returncode == 0 else (completed.stdout + completed.stderr)[-4000:]
            status = "completed" if completed.returncode == 0 else "failed"
            success = completed.returncode == 0
            trace: tuple[dict[str, Any], ...] = (
                {"event": "pytest", "nodeid": nodeid, "exit_code": completed.returncode},
            )
        except subprocess.TimeoutExpired as exc:
            status, success = "failed", False
            error = f"pytest timeout after {self.timeout_seconds}s: {exc}"
            trace = ({"event": "pytest_timeout", "nodeid": nodeid},)

        return AgentBenchmarkResult(
            benchmark_run_id="pending",
            task_id=case.task_id,
            agent_version="agent_v1",
            status=status,
            success=success,
            steps=1,
            latency_ms=round((time.perf_counter() - started) * 1000),
            required_tools_satisfied=success,
            error=error,
            final_answer="pytest passed" if success else None,
            trace=trace,
        )
