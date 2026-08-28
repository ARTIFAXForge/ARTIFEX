"""Exercise a real Durable Run pause/resume checkpoint recovery path."""
from __future__ import annotations

import argparse
import asyncio
from datetime import UTC, datetime
import json
from pathlib import Path
import selectors
import time
from uuid import uuid4

import psycopg

from artifex.agent.contracts import SupervisionMode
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
from artifex.storage.postgres.outbox import OutboxRepository
from artifex.storage.postgres.workspace_scope import set_workspace_scope


WORKSPACE = "workspace_jobs_v1"
ACTOR = "user_agent_benchmark_owner"
MESSAGE = "请调用 jobs.search@1 查询当前 Workspace Fixture 中名称包含 Python 的岗位，参数 name_query=Python、limit=3，只读并用中文总结。"


def status(settings: Settings, run_id: str) -> tuple[str, int | None, list[str]]:
    with psycopg.connect(create_postgres_conninfo(settings)) as conn:
        row = conn.execute("select status, checkpoint_head_version from agent_runs where run_id=%s", (run_id,)).fetchone()
        events = [item[0] for item in conn.execute("select event_type from agent_run_events where run_id=%s order by sequence", (run_id,)).fetchall()]
    return row[0], row[1], events


async def main(env_file: Path, output: Path, timeout: float) -> int:
    settings = Settings(_env_file=env_file)
    engine = create_postgres_engine(settings)
    factory = create_postgres_session_factory(engine)
    readiness = AgentRuntimeReadiness(); readiness.mark_runtime_ready()
    async with factory() as session:
        set_workspace_scope(session, WORKSPACE)
        service = RunControlService(AgentControlRepository(session), OutboxRepository(session), readiness)
        created = await service.create_session(CreateAgentSessionCommand(WORKSPACE, "user", ACTOR, "Checkpoint Recovery 验收"))
        run = await service.create_run(CreateAgentRunCommand(WORKSPACE, "user", ACTOR, created.session_id, f"checkpoint-recovery-{uuid4().hex}", "agent_benchmark_recovery", "1.0", "真实 Checkpoint 恢复验收", SupervisionMode.ASK_ME, MESSAGE))
        await session.commit()
        run_id = run.run_id
    started = time.monotonic()
    await asyncio.sleep(3)
    async with factory() as session:
        set_workspace_scope(session, WORKSPACE)
        service = RunControlService(AgentControlRepository(session), OutboxRepository(session), readiness)
        paused = await service.pause(RunControlCommand(WORKSPACE, "user", ACTOR, run_id, f"pause-{uuid4().hex}", "验证 Durable Checkpoint 暂停"))
        await session.commit()
    pause_status = status(settings, run_id)

    pause_deadline = time.monotonic() + 90
    while pause_status[0] not in {"paused", "failed", "cancelled"} and time.monotonic() < pause_deadline:
        await asyncio.sleep(2)
        pause_status = status(settings, run_id)
    if pause_status[0] != "paused":
        result = {"schema_version": "artifex-agent-checkpoint-recovery/1.0", "run_id": run_id, "pause_result": paused.status.value, "paused_status": pause_status[0], "paused_checkpoint": pause_status[1], "final_status": pause_status[0], "final_checkpoint": pause_status[1], "events": pause_status[2], "elapsed_seconds": round(time.monotonic() - started, 2), "passed": False, "reason": "pause request did not reach paused state"}
        output.mkdir(parents=True, exist_ok=True)
        (output / "report.json").write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        print(json.dumps(result, ensure_ascii=False))
        await engine.dispose()
        return 1

    async with factory() as session:
        set_workspace_scope(session, WORKSPACE)
        service = RunControlService(AgentControlRepository(session), OutboxRepository(session), readiness)
        await service.resume(RunControlCommand(WORKSPACE, "user", ACTOR, run_id, f"resume-{uuid4().hex}", "从 Durable Checkpoint 恢复"))
        await session.commit()
    resumed_at = time.monotonic()
    final = pause_status
    while time.monotonic() - resumed_at < timeout:
        final = status(settings, run_id)
        if final[0] in {"completed", "failed", "cancelled"}:
            break
        await asyncio.sleep(2)
    result = {"schema_version": "artifex-agent-checkpoint-recovery/1.0", "run_id": run_id, "pause_result": paused.status.value, "paused_status": pause_status[0], "paused_checkpoint": pause_status[1], "final_status": final[0], "final_checkpoint": final[1], "events": final[2], "elapsed_seconds": round(time.monotonic() - started, 2), "passed": pause_status[0] in {"paused", "running"} and final[0] == "completed" and "run.resumed" in final[2]}
    output.mkdir(parents=True, exist_ok=True)
    (output / "report.json").write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    (output / "report.md").write_text("# ARTIFEX 真实 Checkpoint 暂停/恢复报告\n\n" + f"- Run：`{run_id}`\n- 暂停状态：`{pause_status[0]}`，checkpoint：`{pause_status[1]}`\n- 恢复后状态：`{final[0]}`，checkpoint：`{final[1]}`\n- 事件：`{' → '.join(final[2])}`\n- 结论：{'通过' if result['passed'] else '未通过'}\n", encoding="utf-8")
    print(json.dumps(result, ensure_ascii=False))
    await engine.dispose()
    return 0 if result["passed"] else 1


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--env-file", type=Path, default=Path(".env"))
    parser.add_argument("--output", type=Path, default=Path("../outputs/agent-runtime-checkpoint-recovery"))
    parser.add_argument("--timeout", type=float, default=180)
    args = parser.parse_args()
    raise SystemExit(asyncio.run(main(args.env_file, args.output, args.timeout), loop_factory=lambda: asyncio.SelectorEventLoop(selectors.SelectSelector())))
