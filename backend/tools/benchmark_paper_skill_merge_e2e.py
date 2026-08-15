"""对真实的、基于论文的 ARTIFEX E2E 运行器进行基准测试。

本包装脚本以子进程方式执行 ``run_paper_skill_merge_e2e.py``，因此测量路径
包含应用启动、ImportWorker、论文检索/LLM 分类、PostgreSQL 合并、Outbox、
GraphSyncWorker 以及导出步骤。

子进程 E2E 会清理已配置的 PostgreSQL/Neo4j 业务数据。因此，除非显式指定
``--allow-destructive-e2e``，本基准测试不会运行。

在 ``backend/`` 目录下运行：

    uv run python tools/benchmark_paper_skill_merge_e2e.py \
        --allow-destructive-e2e \
        --input input_jobs.jsonl \
        --esco-csv ..\\参考项目\\ESCO\\skills_en.csv \
        --model-path D:\\888\\embeddingModel\\e5-large-v2 \
        --llm-rerank
"""

from __future__ import annotations

import argparse
from datetime import datetime
import json
import os
from pathlib import Path
import subprocess
import sys
import time
from typing import Any


ROOT = Path(__file__).resolve().parents[1]
E2E_SCRIPT = Path(__file__).with_name("run_paper_skill_merge_e2e.py")
DEFAULT_OUTPUT = ROOT / "evaluation" / "paper_merge_e2e_performance.json"


def _read_env() -> dict[str, str]:
    path = ROOT / ".env"
    values: dict[str, str] = {}
    if not path.is_file():
        return values
    for raw in path.read_text(encoding="utf-8-sig").splitlines():
        line = raw.strip()
        if line and not line.startswith("#") and "=" in line:
            key, value = line.split("=", 1)
            values[key.strip()] = value.strip().strip('"').strip("'")
    return values


def _env_value(values: dict[str, str], key: str, default: str = "") -> str:
    return str(os.environ.get(key) or values.get(key) or default)


def _rss_bytes(pid: int) -> int | None:
    try:
        import psutil

        return int(psutil.Process(pid).memory_info().rss)
    except Exception:
        return None


def _parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Benchmark the real paper-based ARTIFEX E2E runner."
    )
    parser.add_argument("--allow-destructive-e2e", action="store_true")
    parser.add_argument("--input", type=Path, required=True)
    parser.add_argument("--esco-csv", type=Path, required=True)
    parser.add_argument("--model-path", type=Path, required=True)
    parser.add_argument("--esco-cache", type=Path, default=ROOT / "evaluation" / "esco_e5_passages.npz")
    parser.add_argument("--batch-size", type=int, default=8)
    parser.add_argument("--top-k", type=int, default=40)
    parser.add_argument("--llm-rerank", action=argparse.BooleanOptionalAction, default=True)
    parser.add_argument("--translate", action="store_true")
    parser.add_argument("--llm-concurrency", type=int, default=2)
    parser.add_argument("--llm-retries", type=int, default=2)
    parser.add_argument("--max-skills", type=int, default=200)
    parser.add_argument("--runs", type=int, default=1)
    parser.add_argument("--timeout-seconds", type=float, default=3600.0)
    parser.add_argument("--poll-interval", type=float, default=1.0)
    parser.add_argument("--max-import-attempts", type=int, default=3)
    parser.add_argument("--output", type=Path, default=DEFAULT_OUTPUT)
    parser.add_argument(
        "--continue-on-error",
        action="store_true",
        help="continue later repetitions after one E2E failure",
    )
    args = parser.parse_args()
    if not args.allow_destructive_e2e:
        parser.error(
            "this benchmark runs the destructive E2E; pass --allow-destructive-e2e explicitly"
        )
    if args.runs < 1 or args.batch_size < 1 or args.top_k < 1:
        parser.error("runs, batch-size, and top-k must be positive")
    if args.llm_concurrency < 1 or args.llm_retries < 0:
        parser.error("llm-concurrency must be positive and llm-retries non-negative")
    if not args.llm_rerank:
        parser.error(
            "the paper E2E refuses retrieval-only merges; --llm-rerank is required"
        )
    if args.timeout_seconds <= 0 or args.poll_interval <= 0:
        parser.error("timeout-seconds and poll-interval must be positive")
    return args


def _command(args: argparse.Namespace, *, paper_output: Path, output_root: Path) -> list[str]:
    command = [
        sys.executable,
        str(E2E_SCRIPT),
        "pipeline",
        "-y",
        "--input",
        str(args.input.resolve()),
        "--esco-csv",
        str(args.esco_csv.resolve()),
        "--esco-cache",
        str(args.esco_cache.resolve()),
        "--model-path",
        str(args.model_path.resolve()),
        "--batch-size",
        str(args.batch_size),
        "--top-k",
        str(args.top_k),
        "--llm-concurrency",
        str(args.llm_concurrency),
        "--llm-retries",
        str(args.llm_retries),
        "--max-skills",
        str(args.max_skills),
        "--paper-output",
        str(paper_output),
        "--output-root",
        str(output_root),
        "--timeout-seconds",
        str(args.timeout_seconds),
        "--poll-interval",
        str(args.poll_interval),
        "--max-import-attempts",
        str(args.max_import_attempts),
    ]
    if args.llm_rerank:
        command.append("--llm-rerank")
    else:
        command.append("--no-llm-rerank")
    if args.translate:
        command.append("--translate")
    return command


def _run_once(args: argparse.Namespace, run_number: int, root: Path) -> dict[str, Any]:
    run_id = datetime.now().astimezone().strftime("%Y%m%dT%H%M%S") + f"-{run_number:03d}"
    output_root = root / "pipeline"
    paper_output = root / f"paper_merge_{run_id}.json"
    command = _command(args, paper_output=paper_output, output_root=output_root)
    print(f"[perf] run={run_number}/{args.runs} starting", flush=True)
    print(f"[perf] command={' '.join(command)}", flush=True)
    started = time.perf_counter()
    process = subprocess.Popen(
        command,
        cwd=ROOT,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
        encoding="utf-8",
        errors="replace",
        bufsize=1,
    )
    peak_rss = 0
    output_lines: list[str] = []
    assert process.stdout is not None
    for line in process.stdout:
        print(f"[child] {line.rstrip()}", flush=True)
        output_lines.append(line.rstrip())
        rss = _rss_bytes(process.pid)
        if rss is not None:
            peak_rss = max(peak_rss, rss)
    return_code = process.wait()
    elapsed = time.perf_counter() - started
    paper_result: dict[str, Any] = {}
    if paper_output.is_file():
        try:
            loaded = json.loads(paper_output.read_text(encoding="utf-8"))
            if isinstance(loaded, dict):
                paper_result = loaded
        except (OSError, json.JSONDecodeError):
            pass
    result = {
        "run_number": run_number,
        "status": "succeeded" if return_code == 0 else "failed",
        "return_code": return_code,
        "elapsed_seconds": round(elapsed, 4),
        "sampled_peak_rss_bytes": peak_rss or None,
        "paper_output": str(paper_output),
        "pipeline_output_root": str(output_root),
        "paper_result": {
            key: paper_result.get(key)
            for key in (
                "skill_count",
                "pair_count",
                "candidate_pair_count",
                "exact_pair_count",
                "merges",
                "llm",
            )
            if key in paper_result
        },
        "output_tail": output_lines[-40:],
    }
    print(
        f"[perf] run={run_number}/{args.runs} {result['status']} "
        f"elapsed={elapsed:.3f}s rss={peak_rss or 'n/a'}",
        flush=True,
    )
    return result


def main() -> int:
    args = _parse_args()
    started_at = datetime.now().astimezone()
    if not E2E_SCRIPT.is_file():
        raise SystemExit(f"E2E script not found: {E2E_SCRIPT}")
    env = _read_env()
    report_root = args.output.resolve().parent / f"paper_merge_e2e_perf_{int(time.time())}"
    report_root.mkdir(parents=True, exist_ok=False)
    results: list[dict[str, Any]] = []
    for run_number in range(1, args.runs + 1):
        result = _run_once(args, run_number, report_root)
        results.append(result)
        if result["status"] == "failed" and not args.continue_on_error:
            break

    successful = [item for item in results if item["status"] == "succeeded"]
    elapsed_values = [float(item["elapsed_seconds"]) for item in successful]
    report = {
        "format": "artifex-paper-skill-merge-e2e-performance-v1",
        "started_at": started_at,
        "finished_at": datetime.now().astimezone(),
        "command_script": str(E2E_SCRIPT),
        "runs_requested": args.runs,
        "runs_completed": len(results),
        "runs_succeeded": len(successful),
        "configuration": {
            "input": str(args.input.resolve()),
            "esco_csv": str(args.esco_csv.resolve()),
            "model_path": str(args.model_path.resolve()),
            "batch_size": args.batch_size,
            "top_k": args.top_k,
            "llm_rerank": args.llm_rerank,
            "translate": args.translate,
            "paper_llm_concurrency": args.llm_concurrency,
            "llm_retries": args.llm_retries,
            "max_skills": args.max_skills,
        },
        "project_concurrency_from_env": {
            key: _env_value(env, key)
            for key in (
                "ARTIFEX_EXTRACTION_TASK_CONCURRENCY",
                "ARTIFEX_LLM_CONCURRENCY",
                "ARTIFEX_DB_OPERATION_CONCURRENCY",
            )
        },
        "summary": {
            "min_seconds": min(elapsed_values) if elapsed_values else None,
            "max_seconds": max(elapsed_values) if elapsed_values else None,
            "mean_seconds": sum(elapsed_values) / len(elapsed_values) if elapsed_values else None,
        },
        "results": results,
        "safety_note": "Each repetition clears the configured PostgreSQL and Neo4j business data.",
    }
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(
        json.dumps(report, ensure_ascii=False, indent=2, default=str) + "\n",
        encoding="utf-8",
    )
    print(json.dumps(report["summary"], ensure_ascii=False, indent=2))
    print(f"[perf] report={args.output.resolve()}")
    return 0 if len(successful) == args.runs else 1


if __name__ == "__main__":
    raise SystemExit(main())
