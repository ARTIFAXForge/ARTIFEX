"""Build or replace the published ARTIFEX capability graph.

使用方法（在 ``backend/`` 目录执行）::

    uv run python tools/build_graph.py
    uv run python tools/build_graph.py --replace [-y]

默认幂等更新图谱；``--replace`` 会清空并完整重建业务图，
``-y`` 跳过确认。
"""

from __future__ import annotations

import argparse
import asyncio
import sys

from artifex.core.settings import Settings
from artifex.graph.rebuild import GraphRebuilder
from artifex.models.base import DEFAULT_WORKSPACE_ID
from artifex.storage.neo4j import (
    create_neo4j_driver,
    create_neo4j_session_factory,
)
from artifex.storage.neo4j.migrations import Neo4jMigrationManager
from artifex.storage.postgres import (
    create_postgres_engine,
    create_postgres_session_factory,
)


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="从 PostgreSQL 的最新已发布岗位版本构建 Neo4j 图谱",
    )
    parser.add_argument(
        "--replace",
        action="store_true",
        help="先清空 Neo4j 业务图，再执行完整重建",
    )
    parser.add_argument(
        "--workspace-id",
        default=DEFAULT_WORKSPACE_ID,
        help=f"只构建指定 Workspace 的图谱，默认 {DEFAULT_WORKSPACE_ID}",
    )
    parser.add_argument(
        "-y",
        "--yes",
        action="store_true",
        help="跳过 --replace 的数据库名称确认",
    )
    return parser.parse_args()


def confirm_replace(database: str) -> bool:
    print(
        f"即将清空并重建 Neo4j 数据库 {database!r} "
        "的全部业务图数据。"
    )
    confirmation = input(f"请输入数据库名称“{database}”确认重建：")
    return confirmation == database


async def async_main() -> int:
    args = parse_args()
    settings = Settings()
    if args.replace and settings.environment.strip().lower() in {
        "production",
        "prod",
    }:
        print(
            "拒绝执行：生产环境不能使用 --replace 清空业务图。",
            file=sys.stderr,
        )
        return 1
    if args.replace and not args.yes and not confirm_replace(settings.neo4j_db):
        print("数据库名称不匹配，重建已取消。")
        return 1

    postgres_engine = create_postgres_engine(settings)
    neo4j_driver = create_neo4j_driver(settings)
    try:
        await Neo4jMigrationManager(
            neo4j_driver,
            settings.neo4j_db,
        ).check()
        rebuilder = GraphRebuilder(
            create_postgres_session_factory(
                postgres_engine,
                workspace_id=args.workspace_id,
            ),
            create_neo4j_session_factory(neo4j_driver, settings),
            workspace_id=args.workspace_id,
        )
        result = await rebuilder.rebuild(replace=args.replace)
        action = "完整重建" if result.replaced_graph else "幂等更新"
        print(
            f"Neo4j 图谱{action}完成：发现 {result.discovered_jobs} 个"
            f"最新已发布岗位，写入 {result.projected_jobs} 个岗位投影。"
        )
        return 0
    except Exception as error:
        print(
            f"Neo4j 图谱构建失败：{type(error).__name__}: {error}",
            file=sys.stderr,
        )
        return 1
    finally:
        await postgres_engine.dispose()
        await neo4j_driver.close()


def main() -> None:
    raise SystemExit(asyncio.run(async_main()))


if __name__ == "__main__":
    main()
