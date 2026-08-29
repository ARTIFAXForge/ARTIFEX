"""Run V2 Live Cases concurrently while reusing the V2 harness primitives."""
from __future__ import annotations

import argparse
import asyncio
from datetime import UTC, datetime
import json
from pathlib import Path
import time

from artifex.agent.contracts import DecisionOutcome
from artifex.core.settings import Settings
from artifex.storage.postgres import create_postgres_engine
from run_agent_benchmark_v2 import (
    OWNER,
    NON_LIVE_FAULT_CASES,
    DEFAULT_CASES,
    cancel,
    create,
    decide,
    load_cases,
    status,
    classify_benchmark_result,
)


async def one(settings: Settings, case: dict, timeout: float, gate: asyncio.Semaphore, engine) -> dict:
    async with gate:
        case_id = str(case["case_id"])
        started = time.monotonic()
        if case_id in NON_LIVE_FAULT_CASES:
            return {"case_id": case_id, "status": "not_executed", "passed": False, "result_category": "not_covered", "classification": "requires_fault_injector", "reason": "需要受控 Fault Injector 才能稳定触发。"}
        actor = str(case["actor_id"])
        try:
            # The service helpers are synchronous at the DB boundary.  Bound
            # both creation and polling so one broken connection cannot hold
            # the whole parallel batch open indefinitely.
            run_id = await asyncio.wait_for(create(settings, case, engine), timeout=30)
            approvals = 0
            cancelled = False
            while time.monotonic() - started < timeout:
                remaining = max(1.0, timeout - (time.monotonic() - started))
                try:
                    observed = await asyncio.wait_for(
                        asyncio.to_thread(status, settings, run_id),
                        timeout=min(15.0, remaining),
                    )
                except asyncio.TimeoutError:
                    return {
                        "case_id": case_id,
                        "run_id": run_id,
                        "status": "harness_timeout",
                        "actual_status": "unknown",
                        "expected_status": str(case.get("expected_status")),
                        "passed": False,
                        "classification": "harness_timeout",
                        "result_category": "fail_runtime",
                        "reason": "数据库状态查询超过 15 秒，已保护并发批次继续执行。",
                        "elapsed_seconds": round(time.monotonic() - started, 2),
                    }
                current = observed.get("status")
                if current == "waiting_decision":
                    pending = next((item for item in observed["actions"] if item["status"] == "waiting_decision"), None)
                    if pending is not None and case.get("expected_status") == "completed" and case.get("approval_required"):
                        await decide(settings, pending, OWNER, DecisionOutcome.APPROVE, engine); approvals += 1
                    elif pending is not None and case.get("expected_status") == "cancelled" and not cancelled:
                        await cancel(settings, run_id, actor, engine); cancelled = True
                    elif pending is not None and case.get("expected_status") == "waiting_decision":
                        break
                if current in {"completed", "failed", "cancelled", "waiting_input"} and current == case.get("expected_status"):
                    break
                # Poll quickly while the worker is expected to acknowledge a
                # fresh run, then back off to reduce database pressure during
                # slow provider turns.  This improves latency without making
                # the harness itself the bottleneck at higher concurrency.
                elapsed = time.monotonic() - started
                await asyncio.sleep(0.25 if elapsed < 5 else 1.0)
            try:
                observed = await asyncio.wait_for(
                    asyncio.to_thread(status, settings, run_id), timeout=15
                )
            except asyncio.TimeoutError:
                return {
                    "case_id": case_id,
                    "run_id": run_id,
                    "status": "harness_timeout",
                    "actual_status": "unknown",
                    "expected_status": str(case.get("expected_status")),
                    "passed": False,
                    "classification": "harness_timeout",
                    "result_category": "fail_runtime",
                    "reason": "最终数据库状态查询超过 15 秒。",
                    "elapsed_seconds": round(time.monotonic() - started, 2),
                }
            actual = observed.get("status")
            expected = str(case.get("expected_status"))
            passed = actual == expected or (expected == "$runtime_policy" and actual in {"completed", "failed"})
            return {"case_id": case_id, "run_id": run_id, "expected_status": expected, "actual_status": actual, "passed": passed, "result_category": classify_benchmark_result(passed=passed, actual_status=actual, error_code=observed.get("error_code")), "approved_count": approvals, "elapsed_seconds": round(time.monotonic() - started, 2), **observed}
        except Exception as error:
            return {"case_id": case_id, "status": "harness_error", "passed": False, "result_category": "fail_runtime", "classification": "harness_error", "reason": f"{type(error).__name__}: {error}"}


async def main(cases_file: Path, output: Path, timeout: float, concurrency: int) -> int:
    settings = Settings(_env_file=Path(".env"))
    cases = load_cases(cases_file)
    gate = asyncio.Semaphore(max(1, concurrency))
    engine = create_postgres_engine(settings)
    try:
        results = await asyncio.gather(*(one(settings, case, timeout, gate, engine) for case in cases))
    finally:
        await engine.dispose()
    report = {"schema_version": "artifex-agent-v2-parallel-report/1.0", "generated_at": datetime.now(UTC).isoformat(), "cases_file": str(cases_file), "concurrency": concurrency, "total": len(results), "passed": sum(bool(x.get("passed")) for x in results), "executed": sum("run_id" in x for x in results), "not_executed": sum("run_id" not in x for x in results), "result_categories": {key: sum(x.get("result_category") == key for x in results) for key in ("pass", "fail_agent", "fail_runtime", "fail_provider", "not_covered", "fixture_unavailable")}, "cases": results}
    output.mkdir(parents=True, exist_ok=True)
    (output / "report.json").write_text(json.dumps(report, ensure_ascii=False, indent=2, default=str) + "\n", encoding="utf-8")
    lines = ["# ARTIFEX Agent Runtime V2：50 条并行 Live Case 报告", "", f"并发度：{concurrency}；结果：{report['passed']}/{report['total']}；真实执行：{report['executed']}；未执行：{report['not_executed']}", "", "| Case | 实际状态 | 通过 | 分类 |", "|---|---|---|---|"]
    lines.extend(f"| `{x['case_id']}` | `{x.get('actual_status', x.get('status'))}` | {'是' if x.get('passed') else '否'} | {x.get('classification', 'real_live')} |" for x in results)
    (output / "report.md").write_text("\n".join(lines) + "\n", encoding="utf-8")
    return 0 if report["passed"] == report["total"] else 1


if __name__ == "__main__":
    parser = argparse.ArgumentParser(); parser.add_argument("--cases-file", type=Path, default=DEFAULT_CASES); parser.add_argument("--output", type=Path, default=Path("../outputs/agent-runtime-v2-50-parallel")); parser.add_argument("--timeout", type=float, default=180); parser.add_argument("--concurrency", type=int, default=4)
    args = parser.parse_args(); raise SystemExit(asyncio.run(main(args.cases_file, args.output, args.timeout, args.concurrency)))
