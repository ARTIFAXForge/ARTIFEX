"""Read-only probe for the configured Agent PostgreSQL Checkpoint schema."""

from __future__ import annotations

import argparse
import asyncio
from pathlib import Path
import selectors

from artifex.agent.checkpoint_postgres import (
    create_agent_checkpoint_pool,
    probe_agent_checkpoint_schema,
)
from artifex.core.settings import Settings
from artifex.storage.postgres import create_postgres_conninfo


async def main(env_file: Path) -> int:
    settings = Settings(_env_file=env_file)
    pool = create_agent_checkpoint_pool(
        create_postgres_conninfo(settings), min_size=1, max_size=1, timeout=10
    )
    await pool.open(wait=True, timeout=10)
    try:
        async with pool.connection() as connection:
            cursor = await connection.execute(
                "SELECT current_database() AS database_name, "
                "inet_server_addr()::text AS server_address, "
                "current_user AS database_user"
            )
            identity = await cursor.fetchone()
            print(f"database_identity={identity}")
            for table, column, value in (
                ("workspaces", "workspace_id", "workspace_jobs_v1"),
                ("users", "user_id", "user_agent_benchmark_owner"),
                ("data_sources", "source_id", "src_benchmark_jobs_001"),
                ("agent_runs", "run_id", "run_checkpoint_pending_import_001"),
            ):
                cursor = await connection.execute(
                    f"SELECT count(*) AS matching_rows FROM {table} WHERE {column} = %s",
                    (value,),
                )
                row = await cursor.fetchone()
                print(f"fixture_probe={table}.{column}={value} result={row}")
            cursor = await connection.execute(
                "SELECT workspace_id, name FROM workspaces ORDER BY workspace_id LIMIT 20"
            )
            print(f"workspaces={await cursor.fetchall()}")
            cursor = await connection.execute(
                "SELECT workspace_id, count(*) AS job_count FROM jobs "
                "GROUP BY workspace_id ORDER BY workspace_id LIMIT 20"
            )
            print(f"job_counts={await cursor.fetchall()}")
        readiness = await probe_agent_checkpoint_schema(pool, timeout=5)
        print(readiness)
        return 0 if readiness.ready else 1
    finally:
        await pool.close(timeout=5)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--env-file", type=Path, default=Path(".env"))
    args = parser.parse_args()
    raise SystemExit(
        asyncio.run(
            main(args.env_file),
            loop_factory=lambda: asyncio.SelectorEventLoop(selectors.SelectSelector()),
        )
    )
