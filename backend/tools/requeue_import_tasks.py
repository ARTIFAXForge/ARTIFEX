"""Requeue every JD import task and release ImportWorker leases.

在 ``backend/`` 目录执行::

    uv run python tools/requeue_import_tasks.py --dry-run
    uv run python tools/requeue_import_tasks.py
    uv run python tools/requeue_import_tasks.py -y

脚本只处理 JD 导入队列的 ``import_tasks``、``import_task_items`` 和关联的
``raw_job_postings.processing_status``，不会重放 Outbox、简历解析或匹配任务。
父任务恢复为 ``pending``，非拒绝明细恢复为 ``accepted``，两级 lease 和运行时间
字段被清空。``attempt_count`` 会保留，用于阻止旧 claim 覆盖重新领取后的结果。

执行前应停止或暂停所有 ImportWorker。数据库重置不能取消已经发出的 LLM 请求，
旧 claim 即使无法保存结果，仍可能继续消耗模型额度。
"""

from __future__ import annotations

import argparse
import asyncio
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
import sys
from typing import Any

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncConnection

from artifex.core.settings import Settings
from artifex.models.import_task import ImportItemStatus
from artifex.storage.postgres import create_postgres_engine


REQUEUE_MESSAGE = "运维重置：任务已解锁，等待 Worker 领取"
SET_LOCK_TIMEOUT_SQL = text("SET LOCAL lock_timeout = '10s'")
LOCK_QUEUE_TABLES_SQL = text(
    "LOCK TABLE import_tasks, import_task_items, raw_job_postings "
    "IN EXCLUSIVE MODE"
)

SNAPSHOT_SQL = text(
    """
    WITH task_status_counts AS (
        SELECT status, count(*)::bigint AS total
        FROM import_tasks
        GROUP BY status
    ),
    item_status_counts AS (
        SELECT status, count(*)::bigint AS total
        FROM import_task_items
        GROUP BY status
    )
    SELECT
        COALESCE(
            (SELECT jsonb_object_agg(status, total) FROM task_status_counts),
            '{}'::jsonb
        ) AS task_statuses,
        COALESCE(
            (SELECT jsonb_object_agg(status, total) FROM item_status_counts),
            '{}'::jsonb
        ) AS item_statuses,
        (SELECT count(*) FROM import_tasks
         WHERE locked_by IS NOT NULL OR locked_until IS NOT NULL) AS task_leases,
        (SELECT count(*) FROM import_task_items
         WHERE locked_by IS NOT NULL OR locked_until IS NOT NULL) AS item_leases,
        (SELECT count(DISTINCT raw.raw_posting_id)
         FROM raw_job_postings AS raw
         JOIN import_task_items AS item
           ON item.raw_posting_id = raw.raw_posting_id) AS raw_postings,
        (SELECT count(DISTINCT raw.raw_posting_id)
         FROM raw_job_postings AS raw
         JOIN import_task_items AS item
           ON item.raw_posting_id = raw.raw_posting_id
         WHERE raw.processing_status <> 'pending') AS non_pending_raw_postings,
        (SELECT COALESCE(sum(attempt_count), 0) FROM import_tasks)
            AS task_attempt_sum,
        (SELECT COALESCE(sum(attempt_count), 0) FROM import_task_items)
            AS item_attempt_sum
    """
)

RESET_RAW_POSTINGS_SQL = text(
    """
    UPDATE raw_job_postings AS raw
    SET processing_status = 'pending', updated_at = now()
    WHERE EXISTS (
        SELECT 1
        FROM import_task_items AS item
        WHERE item.raw_posting_id = raw.raw_posting_id
    )
    """
)

RESET_ITEMS_SQL = text(
    """
    UPDATE import_task_items
    SET status = CASE WHEN status = 'rejected' THEN 'rejected' ELSE 'accepted' END,
        error_code = CASE WHEN status = 'rejected' THEN error_code ELSE NULL END,
        error_message = CASE WHEN status = 'rejected' THEN error_message ELSE NULL END,
        locked_by = NULL,
        locked_until = NULL,
        started_at = NULL,
        finished_at = NULL,
        updated_at = now()
    """
)

RESET_TASKS_SQL = text(
    """
    UPDATE import_tasks
    SET status = 'pending',
        processed_count = 0,
        failed_count = 0,
        progress = 0,
        message = :message,
        locked_by = NULL,
        locked_until = NULL,
        started_at = NULL,
        finished_at = NULL,
        updated_at = now()
    """
)

VERIFY_SQL = text(
    """
    SELECT
        (SELECT count(*) FROM import_tasks) AS task_total,
        (SELECT count(*) FROM import_task_items) AS item_total,
        (SELECT count(*) FROM import_task_items WHERE status = 'rejected')
            AS rejected_items,
        (SELECT count(DISTINCT raw.raw_posting_id)
         FROM raw_job_postings AS raw
         JOIN import_task_items AS item
           ON item.raw_posting_id = raw.raw_posting_id) AS raw_postings,
        (SELECT COALESCE(sum(attempt_count), 0) FROM import_tasks)
            AS task_attempt_sum,
        (SELECT COALESCE(sum(attempt_count), 0) FROM import_task_items)
            AS item_attempt_sum,
        (SELECT count(*)
         FROM import_tasks
         WHERE status <> 'pending'
            OR processed_count <> 0
            OR failed_count <> 0
            OR progress <> 0
            OR locked_by IS NOT NULL
            OR locked_until IS NOT NULL
            OR started_at IS NOT NULL
            OR finished_at IS NOT NULL) AS invalid_tasks,
        (SELECT count(*)
         FROM import_task_items
         WHERE status NOT IN ('accepted', 'rejected')
            OR locked_by IS NOT NULL
            OR locked_until IS NOT NULL
            OR started_at IS NOT NULL
            OR finished_at IS NOT NULL
            OR (status <> 'rejected'
                AND (error_code IS NOT NULL OR error_message IS NOT NULL)))
            AS invalid_items,
        (SELECT count(DISTINCT raw.raw_posting_id)
         FROM raw_job_postings AS raw
         JOIN import_task_items AS item
           ON item.raw_posting_id = raw.raw_posting_id
         WHERE raw.processing_status <> 'pending') AS invalid_raw_postings
    """
)


@dataclass(frozen=True, slots=True)
class QueueSnapshot:
    task_statuses: dict[str, int]
    item_statuses: dict[str, int]
    task_leases: int
    item_leases: int
    raw_postings: int
    non_pending_raw_postings: int
    task_attempt_sum: int
    item_attempt_sum: int

    @property
    def task_total(self) -> int:
        return sum(self.task_statuses.values())

    @property
    def item_total(self) -> int:
        return sum(self.item_statuses.values())

    @property
    def rejected_items(self) -> int:
        return self.item_statuses.get(ImportItemStatus.REJECTED.value, 0)


@dataclass(frozen=True, slots=True)
class RequeueResult:
    tasks_updated: int
    items_updated: int
    raw_postings_updated: int


def parse_args(argv: Sequence[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="将全部 JD 导入任务恢复为待领取状态并释放 ImportWorker lease",
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="只读预览受影响记录，不修改数据库",
    )
    parser.add_argument(
        "-y",
        "--yes",
        action="store_true",
        help="跳过数据库名称确认",
    )
    return parser.parse_args(argv)


async def get_database_name(connection: AsyncConnection) -> str:
    database_name = await connection.scalar(text("SELECT current_database()"))
    if not isinstance(database_name, str) or not database_name:
        raise RuntimeError("无法获取当前 PostgreSQL 数据库名称")
    return database_name


def _int_dict(value: Mapping[str, Any]) -> dict[str, int]:
    return {str(key): int(count) for key, count in value.items()}


async def snapshot_queue(connection: AsyncConnection) -> QueueSnapshot:
    row = (await connection.execute(SNAPSHOT_SQL)).mappings().one()
    return QueueSnapshot(
        task_statuses=_int_dict(row["task_statuses"]),
        item_statuses=_int_dict(row["item_statuses"]),
        task_leases=int(row["task_leases"]),
        item_leases=int(row["item_leases"]),
        raw_postings=int(row["raw_postings"]),
        non_pending_raw_postings=int(row["non_pending_raw_postings"]),
        task_attempt_sum=int(row["task_attempt_sum"]),
        item_attempt_sum=int(row["item_attempt_sum"]),
    )


def validate_requeue(
    before: QueueSnapshot,
    verification: Mapping[str, Any],
) -> list[str]:
    errors: list[str] = []
    expected = {
        "task_total": before.task_total,
        "item_total": before.item_total,
        "rejected_items": before.rejected_items,
        "raw_postings": before.raw_postings,
        "task_attempt_sum": before.task_attempt_sum,
        "item_attempt_sum": before.item_attempt_sum,
    }
    labels = {
        "task_total": "父任务总数",
        "item_total": "任务明细总数",
        "rejected_items": "拒绝明细总数",
        "raw_postings": "关联原始岗位总数",
        "task_attempt_sum": "父任务 attempt_count",
        "item_attempt_sum": "任务明细 attempt_count",
    }
    for field, expected_value in expected.items():
        if int(verification[field]) != expected_value:
            errors.append(f"{labels[field]}意外变化")
    if int(verification["invalid_tasks"]):
        errors.append("仍有父任务不符合待领取状态")
    if int(verification["invalid_items"]):
        errors.append("仍有任务明细不符合待领取状态")
    if int(verification["invalid_raw_postings"]):
        errors.append("仍有关联原始岗位不是 pending")
    return errors


async def requeue_all_import_tasks(
    connection: AsyncConnection,
) -> RequeueResult:
    await connection.execute(SET_LOCK_TIMEOUT_SQL)
    await connection.execute(LOCK_QUEUE_TABLES_SQL)
    before = await snapshot_queue(connection)
    raw_result = await connection.execute(RESET_RAW_POSTINGS_SQL)
    item_result = await connection.execute(RESET_ITEMS_SQL)
    task_result = await connection.execute(
        RESET_TASKS_SQL,
        {"message": REQUEUE_MESSAGE},
    )
    verification = (await connection.execute(VERIFY_SQL)).mappings().one()
    errors = validate_requeue(before, verification)
    if errors:
        raise RuntimeError("；".join(errors))
    return RequeueResult(
        tasks_updated=int(task_result.rowcount or 0),
        items_updated=int(item_result.rowcount or 0),
        raw_postings_updated=int(raw_result.rowcount or 0),
    )


def _format_statuses(statuses: Mapping[str, int]) -> str:
    return "，".join(
        f"{status}={count}" for status, count in sorted(statuses.items())
    ) or "无"


def print_snapshot(snapshot: QueueSnapshot) -> None:
    print(f"导入任务：{snapshot.task_total}（{_format_statuses(snapshot.task_statuses)}）")
    print(f"任务明细：{snapshot.item_total}（{_format_statuses(snapshot.item_statuses)}）")
    print(f"当前 lease：父任务 {snapshot.task_leases}，明细 {snapshot.item_leases}")
    print(
        f"关联原始岗位：{snapshot.raw_postings}，"
        f"其中非 pending {snapshot.non_pending_raw_postings}"
    )


def confirm_requeue(database_name: str) -> bool:
    print()
    print("该操作会重新入队全部 JD 导入任务；已拒绝明细保持 rejected。")
    print("请先停止或暂停所有 ImportWorker，避免在途 LLM 请求继续消耗额度。")
    return input(
        f"请输入 PostgreSQL 数据库名称“{database_name}”确认重置："
    ) == database_name


async def async_main(argv: Sequence[str] | None = None) -> int:
    args = parse_args(argv)
    settings = Settings()
    if settings.environment.strip().lower() in {"production", "prod"}:
        print(
            "拒绝执行：生产环境不能使用导入任务批量解锁工具。",
            file=sys.stderr,
        )
        return 1

    engine = create_postgres_engine(settings)
    try:
        async with engine.connect() as connection:
            database_name = await get_database_name(connection)
            preview = await snapshot_queue(connection)
        print(f"目标数据库：{database_name}")
        print_snapshot(preview)
        if not preview.task_total:
            print("没有 JD 导入任务需要重置。")
            return 0
        if args.dry_run:
            print("dry-run 完成；数据库未修改。")
            return 0
        if not args.yes and not confirm_requeue(database_name):
            print("数据库名称不匹配，操作已取消。")
            return 1

        async with engine.begin() as connection:
            if await get_database_name(connection) != database_name:
                raise RuntimeError("确认后数据库目标发生变化")
            result = await requeue_all_import_tasks(connection)
        print(
            "导入任务已全部恢复为待领取状态："
            f"父任务 {result.tasks_updated}，明细 {result.items_updated}，"
            f"原始岗位 {result.raw_postings_updated}。"
        )
        print("task/item lease 已清空，attempt_count 已保留。")
        return 0
    except Exception as error:
        print(
            f"导入任务重置失败：{type(error).__name__}: {error}",
            file=sys.stderr,
        )
        return 1
    finally:
        await engine.dispose()


def main() -> None:
    raise SystemExit(asyncio.run(async_main()))


if __name__ == "__main__":
    main()
