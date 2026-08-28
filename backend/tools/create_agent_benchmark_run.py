"""Create one real durable Agent Run through the ARTIFEX control service."""
from __future__ import annotations

import argparse
import asyncio
from pathlib import Path
import selectors

from artifex.agent.contracts import SupervisionMode
from artifex.agent.control import AgentRuntimeReadiness, CreateAgentRunCommand, CreateAgentSessionCommand, RunControlService
from artifex.core.settings import Settings
from artifex.storage.postgres import create_postgres_engine, create_postgres_session_factory
from artifex.storage.postgres.agent import AgentControlRepository
from artifex.storage.postgres.outbox import OutboxRepository
from artifex.storage.postgres.workspace_scope import set_workspace_scope


async def main(env_file: Path, user_message: str, idempotency_key: str, actor_id: str) -> None:
    settings = Settings(_env_file=env_file)
    engine = create_postgres_engine(settings)
    factory = create_postgres_session_factory(engine)
    readiness = AgentRuntimeReadiness()
    readiness.mark_runtime_ready()
    async with factory() as session:
        set_workspace_scope(session, "workspace_jobs_v1")
        service = RunControlService(AgentControlRepository(session), OutboxRepository(session), readiness)
        session_result = await service.create_session(CreateAgentSessionCommand(
            workspace_id="workspace_jobs_v1", actor_type="user", actor_id=actor_id,
            title="ARTIFEX Agent Benchmark V1 真实 Durable Run",
        ))
        run = await service.create_run(CreateAgentRunCommand(
            workspace_id="workspace_jobs_v1", actor_type="user", actor_id=actor_id,
            session_id=session_result.session_id, idempotency_key=idempotency_key,
            workflow_name="agent_benchmark_live", workflow_version="1.0",
            purpose="验证真实 Tool Selection、Tool Trace、Receipt、Approval、Safety 与 Checkpoint",
            mode=SupervisionMode.ASK_ME, user_message=user_message,
        ))
        await session.commit()
        print({"session_id": session_result.session_id, "run_id": run.run_id, "status": run.status.value})
    await engine.dispose()


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--env-file", type=Path, default=Path(".env"))
    parser.add_argument("--message", default="请在职位 Fixture 中搜索 Python 后端职位，并说明你选择的工具和参数。")
    parser.add_argument("--idempotency-key", default="benchmark-real-run-001")
    parser.add_argument("--actor-id", default="user_agent_benchmark_owner")
    args = parser.parse_args()
    asyncio.run(main(args.env_file, args.message, args.idempotency_key, args.actor_id), loop_factory=lambda: asyncio.SelectorEventLoop(selectors.SelectSelector()))
