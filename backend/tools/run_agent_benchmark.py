"""Run ARTIFEX Agent Benchmark V1 in strict replay mode.

The ``--adapter module:function`` callable is the only runtime seam. It must
invoke the existing ARTIFEX Agent public runtime and return a result mapping.
"""
from __future__ import annotations
import argparse
import asyncio
import importlib
import json
from pathlib import Path
from artifex.agent_benchmark import BenchmarkConfig, BenchmarkOrchestrator, DatasetLoader

def _load(path: str):
    module, _, name = path.partition(":")
    if not module or not name:
        raise ValueError("adapter must be module:function")
    return getattr(importlib.import_module(module), name)()

async def _run(args: argparse.Namespace) -> int:
    cases = DatasetLoader().load_directory(args.dataset, category=args.category)
    adapter = _load(args.adapter)
    config = BenchmarkConfig(agent_version=args.agent_version, variant=args.variant, output_dir=args.output, seed=args.seed, max_cases=args.max_cases)
    results, metrics = await BenchmarkOrchestrator(adapter, config=config).run(cases)
    print(json.dumps({"total_cases": len(results), "passed": sum(r.success for r in results), "failed": sum(not r.success for r in results), "metrics": metrics, "artifact_path": str(Path(args.output).resolve())}, ensure_ascii=False, indent=2))
    return 0 if all(r.success for r in results) else 1

def main() -> int:
    p = argparse.ArgumentParser(description="Run ARTIFEX Agent Benchmark V1")
    p.add_argument("--dataset", type=Path, required=True)
    p.add_argument("--adapter", required=True, help="module:function factory for the real ARTIFEX runtime adapter")
    p.add_argument("--category")
    p.add_argument("--output", default="outputs/agent-benchmark")
    p.add_argument("--agent-version", default="agent_v1")
    p.add_argument("--variant", choices=("baseline", "candidate"), default="candidate")
    p.add_argument("--seed", type=int, default=0)
    p.add_argument("--max-cases", type=int)
    return asyncio.run(_run(p.parse_args()))

if __name__ == "__main__":
    raise SystemExit(main())
