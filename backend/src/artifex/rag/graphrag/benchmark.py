"""Auditable, incremental A/B benchmark primitives."""

from __future__ import annotations

import json
import asyncio
import statistics
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any, Awaitable, Callable


@dataclass(frozen=True, slots=True)
class BenchmarkRecord:
    query_id: str
    query: str
    backend: str
    run: int
    success: bool
    fallback_used: bool
    fallback_reason: str | None
    total_latency_ms: float
    retrieval_latency_ms: float
    evidence_count: int = 0
    entity_count: int = 0
    relationship_count: int = 0
    context_tokens: int = 0
    error: str | None = None


def append_record(record: BenchmarkRecord, path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a", encoding="utf-8") as handle:
        handle.write(json.dumps(asdict(record), ensure_ascii=False) + "\n")


async def run_benchmark(queries: list[dict[str, str]], backends: list[str], runner: Callable[[str, str], Awaitable[dict[str, Any]]], *, warmup: int = 1, runs: int = 4, on_record: Callable[[BenchmarkRecord], None] | None = None) -> list[BenchmarkRecord]:
    records: list[BenchmarkRecord] = []
    for query in queries:
        for run in range(-warmup, runs):
            results = await asyncio.gather(
                *(runner(backend, query["query"]) for backend in backends)
            )
            for backend, result in zip(backends, results, strict=True):
                if run < 0:
                    continue
                record = BenchmarkRecord(query["query_id"], query["query"], backend, run, bool(result.get("success", False)), bool(result.get("fallback_used", False)), result.get("fallback_reason"), float(result.get("total_latency_ms") or 0), float(result.get("retrieval_latency_ms") or result.get("total_latency_ms") or 0), int(result.get("evidence_count") or 0), int(result.get("entity_count") or 0), int(result.get("relationship_count") or 0), int(result.get("context_tokens") or 0), result.get("error"))
                records.append(record)
                if on_record:
                    on_record(record)
    return records


def summarize(records: list[BenchmarkRecord]) -> dict[str, Any]:
    result: dict[str, Any] = {"records": len(records), "backends": {}}
    for backend in sorted({item.backend for item in records}):
        items = [item for item in records if item.backend == backend]
        latencies = sorted(item.total_latency_ms for item in items if item.success)
        def percentile(p: float) -> float | None:
            return latencies[min(len(latencies) - 1, round((len(latencies) - 1) * p))] if latencies else None
        result["backends"][backend] = {"count": len(items), "success_rate": sum(item.success for item in items) / len(items) if items else 0.0, "fallback_rate": sum(item.fallback_used for item in items) / len(items) if items else 0.0, "latency_ms": {"mean": statistics.fmean(latencies) if latencies else None, "p50": percentile(0.5), "p95": percentile(0.95)}, "context": {"evidence_count": statistics.fmean(item.evidence_count for item in items) if items else 0.0, "entity_count": statistics.fmean(item.entity_count for item in items) if items else 0.0, "relationship_count": statistics.fmean(item.relationship_count for item in items) if items else 0.0}}
    return result


def write_artifacts(records: list[BenchmarkRecord], output_dir: Path) -> None:
    output_dir.mkdir(parents=True, exist_ok=True)
    summary = summarize(records)
    (output_dir / "benchmark_summary.json").write_text(json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8")
    rows = ["# GraphRAG Backend A/B Benchmark", "", "| Backend | Count | Success | P50 ms | P95 ms |", "|---|---:|---:|---:|---:|"]
    for backend, item in summary["backends"].items():
        rows.append(f"| {backend} | {item['count']} | {item['success_rate']:.1%} | {item['latency_ms']['p50'] or '-'} | {item['latency_ms']['p95'] or '-'} |")
    (output_dir / "benchmark_report.md").write_text("\n".join(rows) + "\n", encoding="utf-8")


__all__ = ["BenchmarkRecord", "append_record", "run_benchmark", "summarize", "write_artifacts"]
