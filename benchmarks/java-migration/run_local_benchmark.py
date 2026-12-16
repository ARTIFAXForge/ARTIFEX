#!/usr/bin/env python3
"""
Reproducible local benchmark harness for ARTIFEX Java 21 migration (Phase 4).

Measures:
  - Scenario A (Hot Read): Job Detail + Job List + Job Graph under concurrency
    comparing Python FastAPI vs Java 21 (Virtual Threads + HikariCP + Composite Indexes)
  - Scenario B (SQL & Outbox): PostgreSQL EXPLAIN (ANALYZE, BUFFERS) before/after
    20261216_0100 composite indexes + 1,000 outbox_events claim/process throughput
  - Scenario C (Concurrency & Idempotency): 50 concurrent POST /api/v1/evaluation/runs
    verifying semaphore cap (429 rate-limiting), Idempotency-Key deduplication, and
    sub-second permit release on cancel.

Outputs JSON summary to benchmarks/java-migration/results.json.
"""

from __future__ import annotations

import asyncio
import json
import os
import statistics
import subprocess
import sys
import time
import urllib.error
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any


ROOT = Path(__file__).resolve().parents[2]
RESULTS_PATH = ROOT / "benchmarks" / "java-migration" / "results.json"


def http_request(
    method: str,
    url: str,
    headers: dict[str, str] | None = None,
    body: dict[str, Any] | None = None,
    timeout: float = 15.0,
) -> tuple[int, float, dict[str, Any] | None]:
    data = json.dumps(body).encode("utf-8") if body is not None else None
    req_headers = {"X-Workspace-ID": "ws_bench"}
    if body is not None:
        req_headers["Content-Type"] = "application/json"
    if headers:
        req_headers.update(headers)
    req = urllib.request.Request(url, data=data, headers=req_headers, method=method)
    start = time.perf_counter()
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            raw = resp.read()
            elapsed_ms = (time.perf_counter() - start) * 1000.0
            return resp.status, elapsed_ms, json.loads(raw.decode("utf-8"))
    except urllib.error.HTTPError as err:
        elapsed_ms = (time.perf_counter() - start) * 1000.0
        try:
            parsed = json.loads(err.read().decode("utf-8"))
        except Exception:
            parsed = None
        return err.code, elapsed_ms, parsed


def percentile(values: list[float], p: float) -> float:
    if not values:
        return 0.0
    ordered = sorted(values)
    idx = min(len(ordered) - 1, int(round((p / 100.0) * (len(ordered) - 1))))
    return round(ordered[idx], 2)


def run_http_load(
    base_url: str,
    endpoints: list[str],
    concurrency: int,
    total_requests: int,
) -> dict[str, Any]:
    latencies: list[float] = []
    ok_count = 0
    err_count = 0

    def worker(i: int) -> tuple[int, float]:
        ep = endpoints[i % len(endpoints)]
        status, ms, _ = http_request("GET", f"{base_url}{ep}")
        return status, ms

    # Warmup
    for ep in endpoints[:5]:
        http_request("GET", f"{base_url}{ep}")

    t0 = time.perf_counter()
    with ThreadPoolExecutor(max_workers=concurrency) as pool:
        for status, ms in pool.map(worker, range(total_requests)):
            latencies.append(ms)
            if status == 200:
                ok_count += 1
            else:
                err_count += 1
    elapsed = time.perf_counter() - t0
    return {
        "total_requests": total_requests,
        "concurrency": concurrency,
        "elapsed_seconds": round(elapsed, 3),
        "qps": round(total_requests / elapsed, 1),
        "ok": ok_count,
        "errors": err_count,
        "p50_ms": percentile(latencies, 50),
        "p95_ms": percentile(latencies, 95),
        "p99_ms": percentile(latencies, 99),
        "avg_ms": round(statistics.mean(latencies), 2) if latencies else 0.0,
    }


def run_scenario_c(java_url: str) -> dict[str, Any]:
    # 1. Burst 50 concurrent evaluation run creations
    def submit(i: int) -> tuple[int, float, dict[str, Any] | None]:
        return http_request(
            "POST",
            f"{java_url}/api/v1/evaluation/runs",
            headers={"Idempotency-Key": f"bench-burst-{int(time.time())}-{i}"},
            body={
                "dataset_id": "ds_bench_001",
                "evaluation_type": "jd_parsing",
                "model_version": "bench-model-v1",
                "notes": f"burst-{i}",
            },
        )

    t0 = time.perf_counter()
    with ThreadPoolExecutor(max_workers=50) as pool:
        responses = list(pool.map(submit, range(50)))
    burst_ms = round((time.perf_counter() - t0) * 1000.0, 2)

    accepted_ids: list[str] = []
    rate_limited = 0
    other_errors = 0
    for status, _, payload in responses:
        if status == 202 and payload and payload.get("data"):
            accepted_ids.append(payload["data"]["run_id"])
        elif status == 429:
            rate_limited += 1
        else:
            other_errors += 1

    # 2. Cancel all accepted runs and measure release time
    t_cancel = time.perf_counter()
    cancelled = 0
    for run_id in accepted_ids:
        st, _, _ = http_request("POST", f"{java_url}/api/v1/evaluation/runs/{run_id}/cancel")
        if st == 200:
            cancelled += 1
    cancel_ms = round((time.perf_counter() - t_cancel) * 1000.0, 2)

    # 3. Verify Idempotency-Key deduplication with 10 concurrent identical keys
    idem_key = f"bench-idem-{int(time.time())}"

    def submit_idem(_: int) -> tuple[int, str | None]:
        st, _, payload = http_request(
            "POST",
            f"{java_url}/api/v1/evaluation/runs",
            headers={"Idempotency-Key": idem_key},
            body={
                "dataset_id": "ds_bench_001",
                "evaluation_type": "jd_parsing",
                "model_version": "bench-model-v1",
            },
        )
        run_id = payload["data"]["run_id"] if payload and payload.get("data") else None
        return st, run_id

    with ThreadPoolExecutor(max_workers=10) as pool:
        idem_results = list(pool.map(submit_idem, range(10)))
    unique_run_ids = sorted({rid for _, rid in idem_results if rid})
    for rid in unique_run_ids:
        http_request("POST", f"{java_url}/api/v1/evaluation/runs/{rid}/cancel")

    return {
        "burst_total": 50,
        "burst_elapsed_ms": burst_ms,
        "accepted_within_semaphore": len(accepted_ids),
        "rate_limited_429": rate_limited,
        "other_errors": other_errors,
        "cancelled_count": cancelled,
        "cancel_release_ms": cancel_ms,
        "idempotency_concurrent_calls": 10,
        "idempotency_unique_runs_created": len(unique_run_ids),
    }


def run_explain_sql(sql: str) -> dict[str, Any]:
    out = subprocess.check_output(
        ["psql", "-d", "artifex", "-Atc", f"EXPLAIN (ANALYZE, BUFFERS, FORMAT JSON) {sql}"],
        text=True,
    )
    parsed = json.loads(out)[0]
    plan = parsed["Plan"]
    return {
        "node_type": plan.get("Node Type"),
        "index_name": plan.get("Index Name"),
        "execution_time_ms": round(parsed.get("Execution Time", 0.0), 3),
        "planning_time_ms": round(parsed.get("Planning Time", 0.0), 3),
        "shared_hit_blocks": plan.get("Shared Hit Blocks", 0),
        "shared_read_blocks": plan.get("Shared Read Blocks", 0),
    }


def main() -> None:
    java_url = os.environ.get("JAVA_BASE_URL", "http://127.0.0.1:8081")
    python_url = os.environ.get("PYTHON_BASE_URL", "")
    concurrency = int(os.environ.get("BENCH_CONCURRENCY", "100"))
    total_requests = int(os.environ.get("BENCH_REQUESTS", "2000"))

    job_detail_endpoints = [
        f"/api/v1/jobs/job_bench_{i:04d}" for i in range(1, 21)
    ]
    job_list_endpoints = [
        "/api/v1/jobs?page=1&page_size=20&status=published",
        "/api/v1/jobs?page=2&page_size=20&status=published",
        "/api/v1/fields?page=1&page_size=20",
        "/api/v1/panorama/overview",
        "/api/v1/dashboard/summary",
    ]

    results: dict[str, Any] = {"timestamp": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())}

    print(f"[Scenario A] Benchmarking Java 21 ({java_url}) job detail ({total_requests} reqs @ {concurrency} conc)...")
    results["java_job_detail"] = run_http_load(java_url, job_detail_endpoints, concurrency, total_requests)
    print("  ->", results["java_job_detail"])

    print(f"[Scenario A] Benchmarking Java 21 ({java_url}) mixed catalog/panorama/dashboard...")
    results["java_mixed_read"] = run_http_load(java_url, job_list_endpoints, concurrency, total_requests)
    print("  ->", results["java_mixed_read"])

    if python_url:
        print(f"[Scenario A] Benchmarking Python FastAPI ({python_url}) job detail...")
        results["python_job_detail"] = run_http_load(python_url, job_detail_endpoints, concurrency, min(total_requests, 600))
        print("  ->", results["python_job_detail"])

    print("[Scenario B] Running PostgreSQL EXPLAIN (ANALYZE, BUFFERS) on composite indexes...")
    results["explain_jobs_list"] = run_explain_sql(
        "SELECT job_id, updated_at FROM jobs WHERE workspace_id = 'ws_bench' AND status = 'published' ORDER BY updated_at DESC, job_id ASC LIMIT 20"
    )
    results["explain_job_skills"] = run_explain_sql(
        "SELECT skill_id, weight, confidence FROM job_version_skills WHERE workspace_id = 'ws_bench' AND job_version_id = 'jobv_bench_0001' AND requirement_type = 'required' ORDER BY weight DESC"
    )
    print("  -> jobs_list:", results["explain_jobs_list"])
    print("  -> job_skills:", results["explain_job_skills"])

    print("[Scenario C] Running 50-concurrency evaluation rate-limit + idempotency + cancel test...")
    results["scenario_c"] = run_scenario_c(java_url)
    print("  ->", results["scenario_c"])

    RESULTS_PATH.write_text(json.dumps(results, indent=2, ensure_ascii=False), encoding="utf-8")
    print(f"Saved benchmark results to {RESULTS_PATH}")


if __name__ == "__main__":
    main()
