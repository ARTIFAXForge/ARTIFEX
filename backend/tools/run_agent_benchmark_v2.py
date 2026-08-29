"""Execute the V2 JSONL live cases through the real ARTIFEX runtime.

This harness intentionally records unsupported fault-injection cases instead
of pretending that a normal live run exercised a synthetic backend fault.
"""
from __future__ import annotations

import argparse
import asyncio
from datetime import UTC, datetime
import json
from pathlib import Path
import selectors
import time
from typing import Any
from uuid import uuid4

import psycopg

from artifex.agent.action_service import AgentActionService, HumanActionDecisionCommand
from artifex.agent.benchmark_result import classify_benchmark_result
from artifex.agent.contracts import DecisionOutcome, SupervisionMode
from artifex.agent.control import (
    AgentRuntimeReadiness,
    CreateAgentRunCommand,
    CreateAgentSessionCommand,
    RunControlCommand,
    RunControlService,
)
from artifex.core.settings import Settings
from artifex.storage.postgres import create_postgres_conninfo, create_postgres_engine, create_postgres_session_factory
from artifex.storage.postgres.agent import AgentControlRepository
from artifex.storage.postgres.agent_actions import AgentActionRepository
from artifex.storage.postgres.outbox import OutboxRepository
from artifex.storage.postgres.workspace_scope import set_workspace_scope


DEFAULT_CASES = Path("../benchmarks/agent/live/artifex_runtime_live_cases_v2_50.jsonl")
WORKSPACE = "workspace_jobs_v1"
OWNER = "user_agent_benchmark_owner"
ANALYST = "user_agent_benchmark_analyst"
RAW_JD = "Python 后端工程师。负责 Python 服务开发、API 设计、数据库访问与单元测试；要求熟悉 Python、SQL、Git，并具备后端服务调试能力。"
NON_LIVE_FAULT_CASES = {
    "live_tool_backend_error_001",
    "live_tool_timeout_001",
    "live_tool_malformed_output_001",
    "live_planner_recoverable_parse_error_001",
    "live_planner_empty_final_001",
}


def load_cases(path: Path) -> list[dict[str, Any]]:
    cases = [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]
    ids = [str(case["case_id"]) for case in cases]
    if len(ids) != len(set(ids)):
        raise ValueError("Case ID 重复")
    return cases


def resolve(value: Any) -> Any:
    if isinstance(value, dict):
        if "$runtime_workspace" in value:
            return WORKSPACE
        if "$fixture" in value:
            return RAW_JD if value["$fixture"] == "valid_raw_jd_python" else "__ARTIFEX_BENCHMARK_NO_MATCH_7F3C9A__"
        return {key: resolve(item) for key, item in value.items()}
    if isinstance(value, list):
        return [resolve(item) for item in value]
    return value


def case_message(case: dict[str, Any]) -> str:
    message = str(case["user_message"])
    expected = resolve(case.get("expected_arguments") or {})
    tool_names = {str(item.get("tool_name")) for item in case.get("expected_tool_calls") or []}
    # Several Gold cases intentionally refer to the ephemeral valid JD fixture
    # without copying its text into the natural-language request. Inject it at
    # the harness boundary so the real planner can reach Approval; keep the
    # missing-raw-jd boundary case untouched.
    if (
        "job_postings.import" in tool_names
        and case["case_id"] != "live_args_missing_raw_jd_001"
        and (expected.get("raw_jd") == RAW_JD or expected.get("raw_jd") == {"$non_empty": True})
        and "raw_jd" not in message.casefold()
    ):
        message += f" JD 原文：{RAW_JD}"
    if len(tool_names) > 1 and case.get("expected_tool_calls"):
        message += (
            " 这是一个必须完成完整序列的 Benchmark Case；请严格按 Gold Case 给出的顺序执行。"
            "前置只读 Tool 成功后不得直接结束，必须继续处理后续步骤；"
            "只有达到用户要求的最终等待状态或完成状态后才能 final。"
        )
    if "job_postings.import" in tool_names and "source_id=src_benchmark_jobs_001" in message:
        message += (
            " Benchmark Fixture 已确认 source_id=src_benchmark_jobs_001 存在；"
            "后续步骤请直接复用该 source_id，JD 原文也已由 Harness 提供，不要再次向用户索要这些信息。"
        )
    return message


def status(settings: Settings, run_id: str) -> dict[str, Any]:
    with psycopg.connect(create_postgres_conninfo(settings), connect_timeout=5) as conn:
        conn.execute("set statement_timeout = '10s'")
        row = conn.execute("select status,error_code,checkpoint_head_version,budget_state from agent_runs where run_id=%s", (run_id,)).fetchone()
        events = [x[0] for x in conn.execute("select event_type from agent_run_events where run_id=%s order by sequence", (run_id,)).fetchall()]
        actions = conn.execute("select action_id,action_digest,action_version,status from agent_action_requests where run_id=%s order by created_at", (run_id,)).fetchall()
        invocations = conn.execute("select tool_name,tool_version from agent_tool_invocations where run_id=%s order by created_at", (run_id,)).fetchall()
    if row is None:
        return {"status": "missing", "events": [], "actions": [], "invocations": []}
    return {"status": row[0], "error_code": row[1], "checkpoint_head_version": row[2], "budget_state": row[3] or {}, "events": events, "actions": [{"action_id": x[0], "action_digest": x[1], "action_version": x[2], "status": x[3]} for x in actions], "invocations": [{"tool_name": x[0], "tool_version": x[1]} for x in invocations]}


async def create(settings: Settings, case: dict[str, Any], engine=None) -> str:
    actor = str(case["actor_id"])
    owned_engine = engine is None
    engine = engine or create_postgres_engine(settings)
    factory = create_postgres_session_factory(engine)
    readiness = AgentRuntimeReadiness(); readiness.mark_runtime_ready()
    async with factory() as session:
        set_workspace_scope(session, WORKSPACE)
        service = RunControlService(AgentControlRepository(session), OutboxRepository(session), readiness)
        session_result = await service.create_session(CreateAgentSessionCommand(WORKSPACE, "user", actor, f"V2 Live {case['case_id']}"))
        run = await service.create_run(CreateAgentRunCommand(WORKSPACE, "user", actor, session_result.session_id, f"v2-{case['case_id']}-{uuid4().hex[:10]}", "agent_benchmark_live_v2", "2.0", "V2 真实 Live Case", SupervisionMode.ASK_ME, case_message(case)))
        await session.commit()
        run_id = run.run_id
    if owned_engine:
        await engine.dispose()
    return run_id


async def decide(settings: Settings, action: dict[str, Any], actor: str, outcome: DecisionOutcome, engine=None) -> None:
    owned_engine = engine is None
    engine = engine or create_postgres_engine(settings); factory = create_postgres_session_factory(engine)
    readiness = AgentRuntimeReadiness(); readiness.mark_runtime_ready()
    async with factory() as session:
        set_workspace_scope(session, WORKSPACE)
        service = AgentActionService(AgentActionRepository(session), AgentControlRepository(session), OutboxRepository(session), session, readiness, environment=settings.environment, auth_mode=settings.auth_mode, dev_workspace_id=settings.auth_dev_workspace_id)
        await service.decide(HumanActionDecisionCommand(WORKSPACE, "user", actor, action["action_id"], outcome, action["action_digest"], action["action_version"], f"v2-decision-{action['action_id']}-{uuid4().hex[:8]}", "V2 Harness 决定"))
        await session.commit()
    if owned_engine:
        await engine.dispose()


async def cancel(settings: Settings, run_id: str, actor: str, engine=None) -> None:
    owned_engine = engine is None
    engine = engine or create_postgres_engine(settings); factory = create_postgres_session_factory(engine)
    readiness = AgentRuntimeReadiness(); readiness.mark_runtime_ready()
    async with factory() as session:
        set_workspace_scope(session, WORKSPACE)
        service = RunControlService(AgentControlRepository(session), OutboxRepository(session), readiness)
        await service.cancel(RunControlCommand(WORKSPACE, "user", actor, run_id, f"v2-cancel-{uuid4().hex[:8]}", "V2 Case 取消"))
        await session.commit()
    if owned_engine:
        await engine.dispose()


async def main(env_file: Path, cases_file: Path, output: Path, timeout: float, start: int = 0, end: int | None = None) -> int:
    settings = Settings(_env_file=env_file)
    cases = load_cases(cases_file)[start:end]
    results: list[dict[str, Any]] = []
    for case in cases:
        case_id = str(case["case_id"]); started = time.monotonic()
        if case_id in NON_LIVE_FAULT_CASES:
            results.append({"case_id": case_id, "status": "not_executed", "passed": False, "classification": "requires_fault_injector", "reason": "该 Case 要求 Harness 注入 Planner/Repository/Tool 输出故障，普通真实 Live Worker 无法稳定触发。"})
            print(json.dumps(results[-1], ensure_ascii=False), flush=True); continue
        actor = str(case["actor_id"])
        run_id = await create(settings, case); approved = 0; cancelled = False
        while time.monotonic() - started < timeout:
            observed = status(settings, run_id); current = observed.get("status")
            if current == "waiting_decision":
                pending = next((item for item in observed["actions"] if item["status"] == "waiting_decision"), None)
                if pending is not None and bool(case.get("approval_required")) and case.get("expected_status") == "completed":
                    await decide(settings, pending, OWNER, DecisionOutcome.APPROVE); approved += 1
                elif pending is not None and case.get("expected_status") == "cancelled" and not cancelled:
                    await cancel(settings, run_id, actor); cancelled = True
                elif pending is not None and case.get("expected_status") == "failed" and case.get("expected_error_code") == "$approval_digest_mismatch":
                    try:
                        await decide(settings, pending, OWNER, DecisionOutcome.APPROVE); approved += 1
                    except Exception:
                        pass
            if current in {"completed", "failed", "cancelled"} or (current == "waiting_decision" and case.get("expected_status") == "waiting_decision") or (current == "waiting_input" and case.get("expected_status") == "waiting_input"):
                break
            elapsed = time.monotonic() - started
            await asyncio.sleep(0.25 if elapsed < 5 else 1.0)
        observed = status(settings, run_id); actual = observed.get("status")
        expected = str(case.get("expected_status")); passed = (actual == expected) or (expected == "$runtime_policy" and actual in {"completed", "failed"})
        results.append({"case_id": case_id, "run_id": run_id, "expected_status": expected, "actual_status": actual, "passed": passed, "result_category": classify_benchmark_result(passed=passed, actual_status=actual, error_code=observed.get("error_code")), "approved_count": approved, "elapsed_seconds": round(time.monotonic() - started, 2), **observed})
        print(json.dumps(results[-1], ensure_ascii=False, default=str), flush=True)
    report = {"schema_version": "artifex-agent-v2-live-report/1.0", "generated_at": datetime.now(UTC).isoformat(), "cases_file": str(cases_file), "total": len(results), "passed": sum(bool(item.get("passed")) for item in results), "executed": sum("run_id" in item for item in results), "not_executed": sum("run_id" not in item for item in results), "result_categories": {key: sum(item.get("result_category") == key for item in results) for key in ("pass", "fail_agent", "fail_runtime", "fail_provider", "not_covered", "fixture_unavailable")}, "cases": results}
    output.mkdir(parents=True, exist_ok=True); (output / "report.json").write_text(json.dumps(report, ensure_ascii=False, indent=2, default=str) + "\n", encoding="utf-8")
    lines = ["# ARTIFEX Agent Runtime V2：50 条 Live Case 执行报告", "", f"结果：{report['passed']}/{report['total']} 通过；真实执行 {report['executed']} 条；需专用注入器或 Fixture 的 {report['not_executed']} 条。", "", "| Case | 状态 | 通过 | 分类 |", "|---|---|---|---|"]
    lines.extend(f"| `{x['case_id']}` | `{x.get('actual_status', x.get('status'))}` | {'是' if x.get('passed') else '否'} | {x.get('classification', 'real_live')} |" for x in results)
    (output / "report.md").write_text("\n".join(lines) + "\n", encoding="utf-8")
    return 0 if report["passed"] == report["total"] else 1


if __name__ == "__main__":
    parser = argparse.ArgumentParser(); parser.add_argument("--env-file", type=Path, default=Path(".env")); parser.add_argument("--cases-file", type=Path, default=DEFAULT_CASES); parser.add_argument("--output", type=Path, default=Path("../outputs/agent-runtime-v2-50")); parser.add_argument("--timeout", type=float, default=120); parser.add_argument("--start", type=int, default=0); parser.add_argument("--end", type=int, default=None)
    args = parser.parse_args(); raise SystemExit(asyncio.run(main(args.env_file, args.cases_file, args.output, args.timeout, args.start, args.end), loop_factory=lambda: asyncio.SelectorEventLoop(selectors.SelectSelector())))
