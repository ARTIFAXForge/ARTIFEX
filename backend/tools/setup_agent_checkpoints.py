"""Explicitly install or upgrade the LangGraph PostgreSQL checkpoint schema.

Run from ``backend/``::

    uv run python tools/setup_agent_checkpoints.py

The API/Worker runtime never invokes ``AsyncPostgresSaver.setup()``. This
operator command owns that mutation and verifies the resulting schema before
closing its dedicated single-connection pool.
"""

from __future__ import annotations

import argparse
import asyncio
from collections.abc import Awaitable, Callable, Mapping, Sequence
import sys
from typing import Any

from artifex.agent.checkpoint_postgres import (
    AgentCheckpointReadiness,
    AgentCheckpointSchemaNotReadyError,
    PoolFactory,
    ReadinessProbe,
    SaverFactory,
    create_agent_checkpoint_pool,
    create_agent_checkpoint_saver,
    probe_agent_checkpoint_schema,
)
from artifex.core.settings import Settings
from artifex.storage.postgres import create_postgres_conninfo


SetupRunner = Callable[..., Awaitable[AgentCheckpointReadiness]]
ConninfoLoader = Callable[[], str]
_AGENT_CHECKPOINT_SETUP_LOCK_ID = 0x415254494658
_TRY_SETUP_LOCK_SQL = "SELECT pg_try_advisory_lock(%s) AS lock_acquired"
_RELEASE_SETUP_LOCK_SQL = "SELECT pg_advisory_unlock(%s)"


class AgentCheckpointSetupLockUnavailableError(RuntimeError):
    """Another operator is already changing the checkpoint schema."""


def parse_args(argv: Sequence[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description=("显式安装或升级 ARTIFEX Agent LangGraph checkpoint 数据表")
    )
    parser.add_argument(
        "--connect-timeout-seconds",
        type=_positive_float,
        default=30.0,
        help="等待 PostgreSQL checkpoint pool 就绪的秒数（默认 30）",
    )
    parser.add_argument(
        "--probe-timeout-seconds",
        type=_positive_float,
        default=5.0,
        help="复核 checkpoint schema 的秒数（默认 5）",
    )
    parser.add_argument(
        "--close-timeout-seconds",
        type=_positive_float,
        default=5.0,
        help="关闭 checkpoint pool 的秒数（默认 5）",
    )
    return parser.parse_args(argv)


def load_conninfo() -> str:
    """Load the same PostgreSQL target as the ARTIFEX backend."""

    return create_postgres_conninfo(Settings())


async def setup_agent_checkpoint_schema(
    conninfo: str,
    *,
    connect_timeout: float = 30.0,
    probe_timeout: float = 5.0,
    close_timeout: float = 5.0,
    pool_factory: PoolFactory = create_agent_checkpoint_pool,
    saver_factory: SaverFactory = create_agent_checkpoint_saver,
    readiness_probe: ReadinessProbe = probe_agent_checkpoint_schema,
) -> AgentCheckpointReadiness:
    """Run official Saver migrations once, then verify and close every resource."""

    if connect_timeout <= 0 or probe_timeout <= 0 or close_timeout <= 0:
        raise ValueError("Agent checkpoint setup timeouts must be positive")
    if conninfo.startswith("mysql"):
        from artifex.agent.checkpoint_postgres import mysql_checkpoint_pool, probe_mysql_checkpoints, AIOMySQLSaver
        pool = await mysql_checkpoint_pool(conninfo,min_size=1,max_size=1,timeout=connect_timeout)
        try:
            async with pool.acquire() as conn, conn.cursor() as cursor:
                await cursor.execute("SELECT GET_LOCK('artifex-checkpoint-setup',0)")
                if (await cursor.fetchone())[0] != 1:
                    raise AgentCheckpointSetupLockUnavailableError("MySQL checkpoint setup is busy")
                await AIOMySQLSaver(conn).setup()
            result = await probe_mysql_checkpoints(pool,timeout=probe_timeout)
            if not result.ready:
                raise RuntimeError("MySQL checkpoint migration incomplete")
            return result
        finally:
            pool.close()
            await asyncio.wait_for(pool.wait_closed(),timeout=close_timeout)
    pool = pool_factory(
        conninfo,
        min_size=1,
        max_size=1,
        timeout=connect_timeout,
    )
    try:
        await pool.open(wait=True, timeout=connect_timeout)
        async with pool.connection() as connection:
            await _acquire_setup_lock(connection)
            try:
                saver = saver_factory(connection, allowed_modules=())
                await _run_official_setup(saver)
                async with asyncio.timeout(probe_timeout):
                    readiness = await readiness_probe(
                        connection,
                        timeout=probe_timeout,
                    )
                if not isinstance(readiness, AgentCheckpointReadiness):
                    raise TypeError(
                        "Agent checkpoint readiness probe returned an invalid result"
                    )
                if not readiness.ready:
                    raise AgentCheckpointSchemaNotReadyError(readiness)
                return readiness
            finally:
                await connection.execute(
                    _RELEASE_SETUP_LOCK_SQL,
                    (_AGENT_CHECKPOINT_SETUP_LOCK_ID,),
                )
    finally:
        await pool.close(timeout=close_timeout)


async def _acquire_setup_lock(connection: Any) -> None:
    cursor = await connection.execute(
        _TRY_SETUP_LOCK_SQL,
        (_AGENT_CHECKPOINT_SETUP_LOCK_ID,),
    )
    row = await cursor.fetchone()
    if not isinstance(row, Mapping) or row.get("lock_acquired") is not True:
        raise AgentCheckpointSetupLockUnavailableError(
            "Another Agent checkpoint setup process holds the advisory lock"
        )


async def _run_official_setup(saver: Any) -> None:
    setup = getattr(saver, "setup", None)
    if not callable(setup):
        raise TypeError("Agent checkpoint saver does not support setup()")
    await setup()


def main(
    argv: Sequence[str] | None = None,
    *,
    conninfo_loader: ConninfoLoader = load_conninfo,
    setup_runner: SetupRunner = setup_agent_checkpoint_schema,
) -> int:
    args = parse_args(argv)
    try:
        operation = setup_runner(
            conninfo_loader(),
            connect_timeout=args.connect_timeout_seconds,
            probe_timeout=args.probe_timeout_seconds,
            close_timeout=args.close_timeout_seconds,
        )
        if sys.platform == "win32":
            # psycopg's async implementation requires a selector-based loop on
            # Windows. Scope it to this CLI invocation so importing this module
            # cannot change the test runner's process-wide loop policy.
            with asyncio.Runner(loop_factory=asyncio.SelectorEventLoop) as runner:
                readiness = runner.run(operation)
        else:
            readiness = asyncio.run(operation)
    except Exception as error:
        print(f"Agent checkpoint setup failed: {type(error).__name__}", file=sys.stderr)
        return 1
    print(f"Agent checkpoint schema ready: version={readiness.current_schema_version}")
    return 0


def _positive_float(value: str) -> float:
    parsed = float(value)
    if parsed <= 0:
        raise argparse.ArgumentTypeError("value must be positive")
    return parsed


if __name__ == "__main__":
    raise SystemExit(main())
