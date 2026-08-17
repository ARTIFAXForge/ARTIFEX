"""Requeue terminally failed Neo4j desired-state projections.

在 ``backend/`` 目录执行::

    uv run python tools/requeue_failed_graph_projections.py \
        --job-id job_123 --dry-run
    uv run python tools/requeue_failed_graph_projections.py \
        --job-id job_123
    uv run python tools/requeue_failed_graph_projections.py \
        --all-failed -y

该工具只把当前 Workspace 中 ``failed`` 且尚未追上 Desired Revision 的岗位投影
恢复为 ``pending``。它不会修改岗位、抽取 Revision、关系投影或 Neo4j；Worker 会在
下一轮按正常 lease 和 fencing 规则重新领取状态。
"""

from __future__ import annotations

import argparse
import asyncio
from collections.abc import Sequence
from datetime import UTC, datetime
import sys

from sqlalchemy import func, select, text
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession

from artifex.core.settings import Settings
from artifex.models.base import DEFAULT_WORKSPACE_ID
from artifex.models.graph_projection import (
    GraphProjectionState,
    GraphProjectionStatus,
)
from artifex.storage.postgres import (
    create_postgres_engine,
    create_postgres_session_factory,
)
from artifex.storage.postgres.extractions import ExtractionRepository


def parse_args(argv: Sequence[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="将达到重试上限的 Neo4j 岗位投影重新入队",
    )
    selector = parser.add_mutually_exclusive_group(required=True)
    selector.add_argument(
        "--job-id",
        action="append",
        dest="job_ids",
        help="指定一个岗位 ID；可重复传入多个 --job-id",
    )
    selector.add_argument(
        "--all-failed",
        action="store_true",
        help="处理当前 Workspace 的全部可恢复失败投影",
    )
    parser.add_argument(
        "--workspace-id",
        default=DEFAULT_WORKSPACE_ID,
        help=f"目标 Workspace，默认 {DEFAULT_WORKSPACE_ID}",
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="只预览受影响记录，不修改数据库",
    )
    parser.add_argument(
        "-y",
        "--yes",
        action="store_true",
        help="跳过数据库和 Workspace 名称确认",
    )
    args = parser.parse_args(argv)
    if args.job_ids is not None:
        args.job_ids = tuple(
            dict.fromkeys(job_id.strip() for job_id in args.job_ids if job_id.strip())
        )
        if not args.job_ids:
            parser.error("--job-id 不能为空")
    return args


async def get_database_name(engine: AsyncEngine) -> str:
    async with engine.connect() as connection:
        database_name = await connection.scalar(text("SELECT current_database()"))
    if not isinstance(database_name, str) or not database_name:
        raise RuntimeError("无法获取当前 PostgreSQL 数据库名称")
    return database_name


def _requeue_filters(job_ids: tuple[str, ...] | None) -> list[object]:
    filters: list[object] = [
        GraphProjectionState.resource_type == "job",
        GraphProjectionState.status == GraphProjectionStatus.FAILED.value,
        GraphProjectionState.desired_revision_no
        > GraphProjectionState.synced_revision_no,
    ]
    if job_ids is not None:
        filters.append(GraphProjectionState.resource_id.in_(job_ids))
    return filters


async def count_requeueable_states(
    session: AsyncSession,
    *,
    job_ids: tuple[str, ...] | None,
) -> int:
    count = await session.scalar(
        select(func.count()).select_from(GraphProjectionState).where(
            *_requeue_filters(job_ids)
        )
    )
    return int(count or 0)


def confirm_requeue(
    *,
    database_name: str,
    workspace_id: str,
    count: int,
) -> bool:
    expected = f"{database_name}:{workspace_id} REQUEUE {count}"
    print("即将重新入队失败的 Neo4j 岗位投影。")
    print("岗位和抽取 Revision 不会被修改；仅清除该投影状态的失败标记与退避。")
    print(f"请输入以下内容确认：{expected}")
    try:
        return input("> ").strip() == expected
    except EOFError:
        return False


async def async_main(argv: Sequence[str] | None = None) -> int:
    args = parse_args(argv)
    settings = Settings()
    engine = create_postgres_engine(settings)
    session_factory = create_postgres_session_factory(
        engine,
        workspace_id=args.workspace_id,
    )
    job_ids: tuple[str, ...] | None = args.job_ids
    try:
        database_name = await get_database_name(engine)
        async with session_factory() as session:
            count = await count_requeueable_states(session, job_ids=job_ids)
            await session.rollback()
        selector = "全部失败投影" if job_ids is None else ", ".join(job_ids)
        print(f"目标数据库：{database_name}")
        print(f"目标 Workspace：{args.workspace_id}")
        print(f"选择范围：{selector}")
        print(f"可重新入队投影：{count}")
        if not count:
            print("没有达到重试上限且尚未同步的投影。")
            return 0
        if args.dry_run:
            print("dry-run 完成；数据库未修改。")
            return 0
        if not args.yes and not confirm_requeue(
            database_name=database_name,
            workspace_id=args.workspace_id,
            count=count,
        ):
            print("确认内容不匹配，操作已取消。")
            return 1

        async with session_factory() as session:
            result = await ExtractionRepository(
                session
            ).requeue_failed_graph_projection_states(
                job_ids=job_ids,
                now=datetime.now(UTC),
            )
            await session.commit()
        print(f"已重新入队 {result} 个 Neo4j 岗位投影。")
        return 0
    except Exception as error:
        print(
            f"图投影重新入队失败：{type(error).__name__}: {error}",
            file=sys.stderr,
        )
        return 1
    finally:
        await engine.dispose()


def main() -> None:
    raise SystemExit(asyncio.run(async_main()))


if __name__ == "__main__":
    main()
