"""Run the Phase 2 ARTIFEX Agent Runtime regression benchmark."""

from __future__ import annotations

import argparse
import asyncio
from pathlib import Path

from artifex.agent_benchmark.models import BenchmarkConfig
from artifex.agent_benchmark.orchestrator import BenchmarkOrchestrator
from artifex.agent_benchmark.phase2 import Phase2PytestAdapter, phase2_cases


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--output", default="../outputs/agent-runtime-phase2")
    parser.add_argument("--max-cases", type=int, default=None)
    parser.add_argument("--timeout-seconds", type=float, default=120.0)
    args = parser.parse_args()
    backend = Path(__file__).resolve().parents[1]
    output = (backend / args.output).resolve() if not Path(args.output).is_absolute() else Path(args.output)
    config = BenchmarkConfig(
        name="artifex-agent-runtime-benchmark-phase2",
        max_cases=args.max_cases,
        output_dir=str(output),
        strict_replay=False,
    )
    results, metrics = asyncio.run(
        BenchmarkOrchestrator(
            Phase2PytestAdapter(cwd=str(backend), timeout_seconds=args.timeout_seconds),
            config=config,
        ).run(phase2_cases())
    )
    print(f"output_dir={output}")
    print(f"passed={sum(result.success for result in results)}/{len(results)}")
    print(f"task_success_rate={metrics.get('task_success_rate', 0):.4f}")
    return 0 if all(result.success for result in results) else 1


if __name__ == "__main__":
    raise SystemExit(main())
