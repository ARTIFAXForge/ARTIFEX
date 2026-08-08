"""Set every selected review aggregate to one ReviewStatus value.

使用方法（在 ``backend/`` 目录执行）::

    uv run python tools/set_review_status.py STATUS [OPTIONS]

``STATUS`` 可为 ``draft``、``needs_review``、``published``、``archived``、
``approved`` 或 ``rejected``。常用示例::

    uv run python tools/set_review_status.py published --dry-run
    uv run python tools/set_review_status.py published
    uv run python tools/set_review_status.py needs_review \
      --entity jobs --entity skills --actor-id maintainer --review-note "reason"

``--entity`` 可重复传入 ``jobs``、``skills`` 或 ``fields``；
默认处理全部资源。``--dry-run`` 只预演，``--skip-graph-rebuild`` 跳过
Neo4j 重建，``-y`` 跳过确认。
"""

from __future__ import annotations

import argparse
import asyncio
from collections.abc import Sequence
import sys

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine

from artifex.core.settings import Settings
from artifex.graph.rebuild import GraphRebuilder
from artifex.models.base import DEFAULT_WORKSPACE_ID
from artifex.models.enums import ReviewStatus
from artifex.ontology.bulk_review_status import (
    ALL_REVIEW_RESOURCES,
    BulkReviewStatusResult,
    BulkReviewStatusService,
    ReviewResource,
    SetBulkReviewStatusCommand,
)
from artifex.storage.neo4j import (
    create_neo4j_driver,
    create_neo4j_session_factory,
)
from artifex.storage.neo4j.migrations import Neo4jMigrationManager
from artifex.storage.postgres import (
    AsyncSessionFactory,
    create_postgres_engine,
    create_postgres_session_factory,
)
from artifex.storage.postgres.audit import AuditLogRepository
from artifex.storage.postgres.bulk_review_status import (
    BulkReviewStatusRepository,
)


def parse_args(argv: Sequence[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description=(
            "离线统一修改 Job、当前 JobVersion、Skill 和 OccupationField "
            "的审核状态，并默认重建 Neo4j 投影"
        ),
    )
    parser.add_argument(
        "status",
        choices=[status.value for status in ReviewStatus],
        help="目标审核状态",
    )
    parser.add_argument(
        "--entity",
        action="append",
        choices=[resource.value for resource in ReviewResource],
        help="只处理指定资源，可重复传入；默认处理全部资源",
    )
    parser.add_argument(
        "--actor-id",
        help="可选维护者标识；当前无用户系统时留空即可",
    )
    parser.add_argument(
        "--workspace-id",
        default=DEFAULT_WORKSPACE_ID,
        help=f"只处理指定 Workspace，默认 {DEFAULT_WORKSPACE_ID}",
    )
    parser.add_argument(
        "--review-note",
        help="可选审核备注；仅写入发生状态切换的当前 JobVersion",
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="执行完整事务预演后回滚，不修改 PostgreSQL 或 Neo4j",
    )
    parser.add_argument(
        "--skip-graph-rebuild",
        action="store_true",
        help="只修改 PostgreSQL，不清空并重建 Neo4j 业务图",
    )
    parser.add_argument(
        "-y",
        "--yes",
        action="store_true",
        help="跳过数据库名称确认",
    )
    return parser.parse_args(argv)


def selected_resources(values: Sequence[str] | None) -> frozenset[ReviewResource]:
    if not values:
        return ALL_REVIEW_RESOURCES
    return frozenset(ReviewResource(value) for value in values)


async def get_database_name(engine: AsyncEngine) -> str:
    async with engine.connect() as connection:
        database_name = await connection.scalar(text("SELECT current_database()"))
    if not isinstance(database_name, str) or not database_name:
        raise RuntimeError("无法获取当前 PostgreSQL 数据库名称")
    return database_name


async def run_transaction(
    session_factory: AsyncSessionFactory,
    command: SetBulkReviewStatusCommand,
    *,
    rollback: bool,
) -> BulkReviewStatusResult:
    async with session_factory() as session:
        service = BulkReviewStatusService(
            BulkReviewStatusRepository(session),
            AuditLogRepository(session),
        )
        try:
            result = await service.set_status(command)
            if rollback:
                await session.rollback()
            else:
                await session.commit()
            return result
        except Exception:
            await session.rollback()
            raise


def print_result(result: BulkReviewStatusResult, *, preview: bool) -> None:
    prefix = "预演" if preview else "已提交"
    print(f"{prefix}目标状态：{result.status.value}")
    print(f"处理资源：{', '.join(item.value for item in result.resources)}")
    if ReviewResource.JOBS in result.resources:
        print(
            "岗位："
            f"共 {result.jobs_total}，修改 {result.jobs_changed}；"
            f"当前版本修改 {result.current_job_versions_changed}；"
            "历史已发布版本归档 "
            f"{result.historical_job_versions_archived}"
        )
    if ReviewResource.SKILLS in result.resources:
        print(
            "技能："
            f"共 {result.skills_total}，修改 {result.skills_changed}；"
            f"保留已合并归档技能 {result.merged_skills_preserved}"
        )
    if ReviewResource.FIELDS in result.resources:
        print(
            f"领域：共 {result.fields_total}，修改 {result.fields_changed}"
        )
    if not preview:
        print(f"审计记录：{result.audit_id}")


def confirm_apply(
    *,
    postgres_database: str,
    neo4j_database: str,
    rebuild_graph: bool,
) -> bool:
    if rebuild_graph:
        expected = f"{postgres_database}:{neo4j_database}"
        print(
            "提交后将清空并重建 Neo4j 业务图；迁移记录、约束和索引会保留。"
        )
        prompt = f"请输入“{expected}”确认修改 PostgreSQL 并重建 Neo4j："
    else:
        expected = postgres_database
        print("Neo4j 将保持不变，可能与 PostgreSQL 状态暂时不一致。")
        prompt = f"请输入 PostgreSQL 数据库名称“{expected}”确认修改："
    return input(prompt) == expected


async def rebuild_graph(
    settings: Settings,
    postgres_engine: AsyncEngine,
    workspace_id: str,
) -> tuple[int, int]:
    neo4j_driver = create_neo4j_driver(settings)
    try:
        await Neo4jMigrationManager(neo4j_driver, settings.neo4j_db).check()
        result = await GraphRebuilder(
            create_postgres_session_factory(
                postgres_engine,
                workspace_id=workspace_id,
            ),
            create_neo4j_session_factory(neo4j_driver, settings),
            workspace_id=workspace_id,
        ).rebuild(replace=True)
        return result.discovered_jobs, result.projected_jobs
    finally:
        await neo4j_driver.close()


async def async_main(argv: Sequence[str] | None = None) -> int:
    args = parse_args(argv)
    settings = Settings()
    if settings.environment.strip().lower() in {"production", "prod"}:
        print(
            "拒绝执行：生产环境不能使用批量审核状态维护工具。",
            file=sys.stderr,
        )
        return 1

    command = SetBulkReviewStatusCommand(
        status=ReviewStatus(args.status),
        resources=selected_resources(args.entity),
        actor_id=args.actor_id,
        review_note=args.review_note,
    )
    postgres_engine = create_postgres_engine(settings)
    session_factory = create_postgres_session_factory(
        postgres_engine,
        workspace_id=args.workspace_id,
    )
    try:
        database_name = await get_database_name(postgres_engine)
        print(f"目标 Workspace：{args.workspace_id}")
        preview = await run_transaction(
            session_factory,
            command,
            rollback=True,
        )
        print_result(preview, preview=True)
        if args.dry_run:
            print("dry-run 已回滚；PostgreSQL 和 Neo4j 均未修改。")
            return 0

        rebuild_requested = not args.skip_graph_rebuild
        if not args.yes and not confirm_apply(
            postgres_database=database_name,
            neo4j_database=settings.neo4j_db,
            rebuild_graph=rebuild_requested,
        ):
            print("确认内容不匹配，操作已取消。")
            return 1

        result = await run_transaction(
            session_factory,
            command,
            rollback=False,
        )
        print_result(result, preview=False)

        if args.skip_graph_rebuild:
            print(
                "已按参数跳过 Neo4j 重建；需要一致图谱时请运行 "
                "tools/build_graph.py --replace。"
            )
            return 0

        try:
            discovered, projected = await rebuild_graph(
                settings,
                postgres_engine,
                args.workspace_id,
            )
        except Exception as error:
            print(
                "PostgreSQL 已提交，但 Neo4j 重建失败："
                f"{type(error).__name__}: {error}",
                file=sys.stderr,
            )
            print(
                "修复 Neo4j 后运行：uv run python tools/build_graph.py "
                "--replace",
                file=sys.stderr,
            )
            return 2

        print(
            "Neo4j 完整重建完成："
            f"发现 {discovered} 个最新已发布岗位，"
            f"写入 {projected} 个岗位投影。"
        )
        return 0
    except Exception as error:
        print(
            f"批量审核状态修改失败：{type(error).__name__}: {error}",
            file=sys.stderr,
        )
        return 1
    finally:
        await postgres_engine.dispose()


def main() -> None:
    raise SystemExit(asyncio.run(async_main()))


if __name__ == "__main__":
    main()
