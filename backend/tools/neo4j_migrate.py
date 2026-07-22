"""Manage ARTIFEX Neo4j schema migrations.

使用方法（在 ``backend/`` 目录执行）::

    uv run python tools/neo4j_migrate.py [--migrations-path PATH] heads
    uv run python tools/neo4j_migrate.py [--migrations-path PATH] history
    uv run python tools/neo4j_migrate.py [--migrations-path PATH] current
    uv run python tools/neo4j_migrate.py [--migrations-path PATH] check
    uv run python tools/neo4j_migrate.py [--migrations-path PATH] upgrade [TARGET]
    uv run python tools/neo4j_migrate.py [--migrations-path PATH] downgrade [TARGET]

``upgrade`` 的默认目标是 ``head``，``downgrade`` 的默认目标是 ``-1``。
"""

from __future__ import annotations

import argparse
import asyncio
from pathlib import Path
import sys

from artifex.core.settings import Settings
from artifex.storage.neo4j import create_neo4j_driver
from artifex.storage.neo4j.migrations import (
    DEFAULT_MIGRATIONS_PATH,
    Neo4jMigrationError,
    Neo4jMigrationManager,
    load_neo4j_migrations,
)


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="管理 ARTIFEX Neo4j 结构迁移",
    )
    parser.add_argument(
        "--migrations-path",
        type=Path,
        default=DEFAULT_MIGRATIONS_PATH,
        help="Neo4j migration versions 目录",
    )
    subparsers = parser.add_subparsers(dest="command", required=True)

    subparsers.add_parser("heads", help="显示本地 migration head")
    subparsers.add_parser("history", help="显示本地 migration 历史")
    subparsers.add_parser("current", help="显示数据库当前 revision")
    subparsers.add_parser("check", help="检查数据库是否位于本地 head")

    upgrade_parser = subparsers.add_parser("upgrade", help="升级数据库")
    upgrade_parser.add_argument("target", nargs="?", default="head")

    downgrade_parser = subparsers.add_parser("downgrade", help="回退数据库")
    downgrade_parser.add_argument("target", nargs="?", default="-1")

    return parser.parse_args()


def show_local_state(args: argparse.Namespace) -> int | None:
    if args.command not in {"heads", "history"}:
        return None

    migrations = load_neo4j_migrations(args.migrations_path)
    if args.command == "heads":
        print(migrations[-1].version if migrations else "<base>")
    else:
        for migration in migrations:
            print(f"{migration.version} -> {migration.name}")
    return 0


async def run_online(args: argparse.Namespace) -> int:
    settings = Settings()
    driver = create_neo4j_driver(settings)
    try:
        manager = Neo4jMigrationManager(
            driver,
            settings.neo4j_db,
            args.migrations_path,
        )
        if args.command == "current":
            print(await manager.current() or "<base>")
        elif args.command == "check":
            await manager.check()
            print(f"Neo4j schema is at head: {manager.head or '<base>'}")
        elif args.command == "upgrade":
            revisions = await manager.upgrade(args.target)
            if revisions:
                for revision in revisions:
                    print(f"Upgraded Neo4j to {revision}")
            else:
                print(f"Neo4j schema already satisfies target {args.target}")
        elif args.command == "downgrade":
            revisions = await manager.downgrade(args.target)
            if revisions:
                for revision in revisions:
                    print(f"Downgraded Neo4j from {revision}")
            else:
                print(f"Neo4j schema already satisfies target {args.target}")
        else:
            raise Neo4jMigrationError(f"Unsupported command: {args.command}")
        return 0
    finally:
        await driver.close()


def main() -> None:
    args = parse_args()
    try:
        local_exit_code = show_local_state(args)
        exit_code = (
            local_exit_code
            if local_exit_code is not None
            else asyncio.run(run_online(args))
        )
    except Exception as exc:
        print(
            f"Neo4j migration failed: {type(exc).__name__}: {exc}",
            file=sys.stderr,
        )
        exit_code = 1
    raise SystemExit(exit_code)


if __name__ == "__main__":
    main()
