"""Benchmark retrieval-only ARTIFEX RAG or an explicitly selected vendor query."""

from __future__ import annotations

import argparse
import asyncio
import json
import time
from pathlib import Path
from types import SimpleNamespace

from artifex.rag.graphrag.benchmark import (
    BenchmarkRecord,
    append_record,
    run_benchmark,
    write_artifacts,
)
from graphrag_query import run as run_query


async def main_async(args: argparse.Namespace) -> int:
    queries = [
        json.loads(line)
        for line in args.queries.read_text(encoding="utf-8").splitlines()
        if line.strip()
    ]
    backends = [item.strip() for item in args.backends.split(",") if item.strip()]
    total = len(queries) * len(backends) * args.runs
    output_dir = args.output_dir.resolve()
    output_dir.mkdir(parents=True, exist_ok=True)
    raw_path = output_dir / "benchmark_raw.jsonl"
    raw_path.write_text("", encoding="utf-8")
    started = time.perf_counter()
    completed = 0

    async def runner(backend: str, query: str) -> dict[str, object]:
        try:
            result = await asyncio.wait_for(
                run_query(
                    SimpleNamespace(
                        backend=backend,
                        workspace=args.workspace,
                        query=query,
                        version_id=args.version_id,
                        retrieval_only=args.retrieval_only,
                        summary=False,
                        call_timeout=args.call_timeout,
                    )
                ),
                timeout=args.call_timeout + 5,
            )
            metadata = result.get("metadata") or {}
            timing = metadata.get("timing") if isinstance(metadata, dict) else {}
            context = result.get("context")
            total_ms = (
                (
                    timing.get("request_total_ms")
                    or metadata.get("request_total_ms")
                    or metadata.get("duration_ms", 0)
                )
                if isinstance(timing, dict)
                else (
                    metadata.get("duration_ms", 0) if isinstance(metadata, dict) else 0
                )
            )
            return {
                "success": bool(result.get("answer") or context),
                "fallback_used": False,
                "fallback_reason": None,
                "total_latency_ms": total_ms or 0,
                "retrieval_latency_ms": (
                    timing.get("total_retrieval_ms") or total_ms or 0
                )
                if isinstance(timing, dict)
                else (total_ms or 0),
                "evidence_count": len(getattr(context, "direct_evidence", ())),
                "entity_count": len(getattr(context, "graph_entities", ())),
                "relationship_count": len(getattr(context, "graph_relationships", ())),
            }
        except Exception as error:
            return {"success": False, "error": f"{type(error).__name__}: {error}"}

    def on_record(record: BenchmarkRecord) -> None:
        nonlocal completed
        append_record(record, raw_path)
        completed += 1
        elapsed = time.perf_counter() - started
        average = elapsed / completed
        eta = average * max(0, total - completed)
        print(
            f"[benchmark] {completed}/{total} ({completed / total:.1%}) elapsed={elapsed / 60:.1f}m avg={average:.1f}s ETA={eta / 60:.1f}m backend={record.backend} query={record.query_id} status={'PASS' if record.success else 'FAIL'}",
            flush=True,
        )

    records = await run_benchmark(
        queries,
        backends,
        runner,
        warmup=args.warmup,
        runs=args.runs,
        on_record=on_record,
    )
    write_artifacts(records, output_dir)
    print(
        json.dumps(
            {"output_dir": str(output_dir), "records": len(records)}, ensure_ascii=False
        ),
        flush=True,
    )
    return 0


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--workspace", default="ws_default")
    parser.add_argument("--version-id")
    parser.add_argument("--queries", type=Path, required=True)
    parser.add_argument(
        "--backends",
        default="artifex",
        help="comma-separated backends; selecting microsoft explicitly invokes its completion model",
    )
    parser.add_argument("--warmup", type=int, default=1)
    parser.add_argument("--runs", type=int, default=4)
    parser.add_argument(
        "--output-dir", type=Path, default=Path("artifacts/graphrag_benchmark")
    )
    parser.add_argument(
        "--retrieval-only",
        action="store_true",
        help="reject any explicitly selected generative Microsoft backend",
    )
    parser.add_argument("--call-timeout", type=float, default=120.0)
    args = parser.parse_args()
    return asyncio.run(main_async(args))


if __name__ == "__main__":
    raise SystemExit(main())
