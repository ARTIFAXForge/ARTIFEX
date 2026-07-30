"""Clear Neo4j business graph data while preserving schema history.

使用方法（在 ``backend/`` 目录执行）::

    # 交互确认目标数据库后清空业务图
    uv run python tools/clear_graph.py

    # 受控自动化；跳过确认
    uv run python tools/clear_graph.py -y

``-y`` 跳过数据库名称确认；约束、索引和 migration 记录会保留。

``tools/run_pipeline_e2e.py`` 每次运行时会在目标确认后自动复用本脚本的
清理函数；不要对共享数据库或生产数据库执行。
"""

from __future__ import annotations

import argparse
import asyncio
import sys

from neo4j import AsyncDriver, RoutingControl

from artifex.core.settings import Settings
from artifex.storage.neo4j import create_neo4j_driver
from artifex.storage.neo4j.migrations import MIGRATION_LABEL


_COUNT_NODES_QUERY = """
MATCH (node)
WHERE NOT $migration_label IN labels(node)
RETURN count(node) AS count
"""

_COUNT_RELATIONSHIPS_QUERY = """
MATCH (source)-[relationship]->(target)
WHERE NOT $migration_label IN labels(source)
   OR NOT $migration_label IN labels(target)
RETURN count(relationship) AS count
"""

_CLEAR_GRAPH_QUERY = """
MATCH (node)
WHERE NOT $migration_label IN labels(node)
DETACH DELETE node
"""


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description=("清空 Neo4j 业务节点和关系，保留约束、索引及 migration 记录"),
    )
    parser.add_argument(
        "-y",
        "--yes",
        action="store_true",
        help="跳过交互式数据库名称确认",
    )
    return parser.parse_args()


async def get_graph_counts(
    driver: AsyncDriver,
    database: str,
) -> tuple[int, int]:
    node_result = await driver.execute_query(
        _COUNT_NODES_QUERY,
        parameters_={"migration_label": MIGRATION_LABEL},
        database_=database,
        routing_=RoutingControl.READ,
    )
    relationship_result = await driver.execute_query(
        _COUNT_RELATIONSHIPS_QUERY,
        parameters_={"migration_label": MIGRATION_LABEL},
        database_=database,
        routing_=RoutingControl.READ,
    )
    return (
        int(node_result.records[0]["count"]),
        int(relationship_result.records[0]["count"]),
    )


def confirm_clear(
    database: str,
    node_count: int,
    relationship_count: int,
) -> bool:
    print()
    print("即将清空以下 Neo4j 数据：")
    print(f"  数据库：{database}")
    print(f"  业务节点：{node_count}")
    print(f"  关系：{relationship_count}")
    print()
    print("约束、索引和 ArtifexMigration 记录将被保留。")
    confirmation = input(
        f"请输入数据库名称“{database}”确认清空：",
    )
    return confirmation == database


async def clear_graph(driver: AsyncDriver, database: str) -> None:
    await driver.execute_query(
        _CLEAR_GRAPH_QUERY,
        parameters_={"migration_label": MIGRATION_LABEL},
        database_=database,
        routing_=RoutingControl.WRITE,
    )


async def async_main() -> int:
    args = parse_args()
    settings = Settings()
    environment = settings.environment.strip().lower()
    if environment in {"production", "prod"}:
        print(
            "拒绝执行：当前 ARTIFEX_ENV 被设置为生产环境。",
            file=sys.stderr,
        )
        return 1

    driver = create_neo4j_driver(settings)
    try:
        node_count, relationship_count = await get_graph_counts(
            driver,
            settings.neo4j_db,
        )
        if node_count == 0 and relationship_count == 0:
            print("Neo4j 中没有需要清空的业务图数据。")
            return 0

        if not args.yes and not confirm_clear(
            settings.neo4j_db,
            node_count,
            relationship_count,
        ):
            print("数据库名称不匹配，操作已取消。")
            return 1

        await clear_graph(driver, settings.neo4j_db)
        remaining_nodes, remaining_relationships = await get_graph_counts(
            driver,
            settings.neo4j_db,
        )
        if remaining_nodes or remaining_relationships:
            raise RuntimeError(
                "清库校验失败："
                f"仍有 {remaining_nodes} 个业务节点和 "
                f"{remaining_relationships} 条业务关系"
            )
        print(
            f"已清空 Neo4j 数据库 {settings.neo4j_db!r} 中的 "
            f"{node_count} 个业务节点和 {relationship_count} 条关系。"
        )
        print("约束、索引和 migration 记录已保留。")
        return 0
    except Exception as exc:
        print(
            f"清空 Neo4j 失败：{type(exc).__name__}: {exc}",
            file=sys.stderr,
        )
        return 1
    finally:
        await driver.close()


def main() -> None:
    raise SystemExit(asyncio.run(async_main()))


if __name__ == "__main__":
    main()
