"""Clear PostgreSQL business data while preserving the schema history.

使用方法（在 ``backend/`` 目录执行）::

    # 交互确认目标数据库后清空 public 业务表
    uv run python tools/clear_database.py

    # 受控自动化；跳过确认
    uv run python tools/clear_database.py -y

    # 清理指定 Schema；必要时连同跨 Schema 依赖一起清空
    uv run python tools/clear_database.py --schema SCHEMA [--cascade] [-y]

默认清空 ``public`` Schema 的业务表；``--cascade`` 同时清空依赖数据，
``-y`` 跳过确认。
表结构和 ``alembic_version`` 会保留。

``tools/run_pipeline_e2e.py`` 每次运行时会在目标确认后自动复用本脚本的
清理函数；不要对共享数据库或生产数据库执行。
"""

from __future__ import annotations

import argparse
import asyncio
from collections.abc import Sequence
import sys
from typing import Final

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine

from artifex.core.settings import Settings
from artifex.storage.postgres import create_postgres_engine


DEFAULT_SCHEMA: Final = "public"

GET_DATABASE_NAME_SQL = text(
    """
    SELECT current_database()
    """
)

GET_TABLE_NAMES_SQL = text(
    """
    SELECT tablename
    FROM pg_catalog.pg_tables
    WHERE schemaname = :schema
      AND tablename <> 'alembic_version'
    ORDER BY tablename
    """
)


def quote_identifier(identifier: str) -> str:
    """安全引用 PostgreSQL 标识符。"""
    return '"' + identifier.replace('"', '""') + '"'


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description=("清空 PostgreSQL 中的业务表数据，保留表结构和 alembic_version"),
    )

    parser.add_argument(
        "--schema",
        default=DEFAULT_SCHEMA,
        help="需要清空的数据库 schema，默认为 public",
    )

    parser.add_argument(
        "-y",
        "--yes",
        action="store_true",
        help="跳过交互式确认",
    )

    parser.add_argument(
        "--cascade",
        action="store_true",
        help="添加 CASCADE，连同其他 schema 中依赖这些表的数据一起清空",
    )

    return parser.parse_args()


async def get_database_information(
    engine: AsyncEngine,
    schema: str,
) -> tuple[str, list[str]]:
    async with engine.connect() as connection:
        database_name = await connection.scalar(
            GET_DATABASE_NAME_SQL,
        )

        result = await connection.execute(
            GET_TABLE_NAMES_SQL,
            {"schema": schema},
        )

        table_names = list(result.scalars().all())

    if database_name is None:
        raise RuntimeError("无法获取当前数据库名称")

    return database_name, table_names


def confirm_clear(
    database_name: str,
    schema: str,
    table_names: list[str],
) -> bool:
    print()
    print("即将清空以下数据库内容：")
    print(f"  数据库：{database_name}")
    print(f"  Schema：{schema}")
    print(f"  表数量：{len(table_names)}")
    print()

    for table_name in table_names:
        print(f"  - {schema}.{table_name}")

    print()
    print("表结构、索引、约束和 alembic_version 将被保留。")
    print("所有业务数据和自增序列将被清空。")
    print()

    confirmation = input(
        f"请输入数据库名称“{database_name}”确认清空：",
    )

    return confirmation == database_name


async def truncate_tables(
    engine: AsyncEngine,
    schema: str,
    table_names: list[str],
    *,
    cascade: bool,
) -> None:
    qualified_tables = ", ".join(
        (f"{quote_identifier(schema)}.{quote_identifier(table_name)}")
        for table_name in table_names
    )

    sql = f"TRUNCATE TABLE {qualified_tables} RESTART IDENTITY"

    if cascade:
        sql += " CASCADE"

    async with engine.begin() as connection:
        await connection.exec_driver_sql(sql)


async def count_table_rows(
    engine: AsyncEngine,
    schema: str,
    table_names: Sequence[str],
) -> dict[str, int]:
    """Return exact row counts for the selected business tables."""
    counts: dict[str, int] = {}
    async with engine.connect() as connection:
        for table_name in table_names:
            qualified_table = (
                f"{quote_identifier(schema)}.{quote_identifier(table_name)}"
            )
            result = await connection.exec_driver_sql(
                f"SELECT count(*) FROM {qualified_table}"
            )
            counts[table_name] = int(result.scalar_one())
    return counts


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

    engine = create_postgres_engine(settings)

    try:
        database_name, table_names = await get_database_information(
            engine,
            args.schema,
        )

        if not table_names:
            print(f"Schema {args.schema!r} 中没有需要清空的业务表。")
            return 0

        if not args.yes:
            confirmed = confirm_clear(
                database_name,
                args.schema,
                table_names,
            )

            if not confirmed:
                print("数据库名称不匹配，操作已取消。")
                return 1

        rows_before = await count_table_rows(
            engine,
            args.schema,
            table_names,
        )
        await truncate_tables(
            engine,
            args.schema,
            table_names,
            cascade=args.cascade,
        )
        rows_after = await count_table_rows(
            engine,
            args.schema,
            table_names,
        )
        remaining_rows = sum(rows_after.values())
        if remaining_rows:
            raise RuntimeError(f"清库校验失败，仍有 {remaining_rows} 行业务数据")

        print()
        print(
            f"已清空数据库 {database_name!r} "
            f"中的 {len(table_names)} 张业务表，"
            f"删除 {sum(rows_before.values())} 行业务数据。"
        )
        print("表结构和 alembic_version 已保留。")

        return 0

    except Exception as exc:
        print(
            f"清空数据库失败：{exc}",
            file=sys.stderr,
        )
        return 1

    finally:
        await engine.dispose()


def main() -> None:
    exit_code = asyncio.run(async_main())
    raise SystemExit(exit_code)


if __name__ == "__main__":
    main()
