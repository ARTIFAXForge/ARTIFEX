"""Plan or apply automatic Joint open-world skill repair.

Run from ``backend/``::

    uv run python tools/resolve_skills.py --dry-run
    uv run python tools/resolve_skills.py --apply

The default exercises the full merge path in one rolled-back transaction per
cluster. ``--apply`` revalidates every cluster before committing it.
"""

from __future__ import annotations

import argparse
import asyncio
from collections.abc import Sequence
from dataclasses import asdict
import json
from pathlib import Path
import sys

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine

from artifex.core.settings import Settings
from artifex.ontology.skill_resolution_runner import (
    ClusterExecutionOutcome,
    build_plan,
    execute_plan,
)
from artifex.ontology.skill_resolver import (
    JointOpenWorldSkillResolver,
    ResolutionPolicy,
    SkillResolutionPlan,
)
from artifex.storage.postgres import (
    create_postgres_engine,
    create_postgres_session_factory,
)
from artifex.storage.postgres.skill_resolution import SkillResolutionRepository


def parse_args(argv: Sequence[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description=(
            "用稀疏候选、开放世界判定和 complete-link 修复自动合并技能；"
            "默认执行完整事务预演后回滚"
        )
    )
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument(
        "--dry-run",
        action="store_true",
        help="执行合并事务验证后回滚（默认）",
    )
    mode.add_argument(
        "--apply",
        action="store_true",
        help="逐簇重新校验并提交 PostgreSQL 合并事务",
    )
    parser.add_argument(
        "--yes",
        action="store_true",
        help="应用时跳过数据库名称确认，供受控自动任务使用",
    )
    parser.add_argument(
        "--report",
        type=Path,
        help="可选 JSON 报告路径；包含候选判定、簇和复杂度指标",
    )
    parser.add_argument("--candidate-window", type=int, default=48)
    parser.add_argument("--top-k", type=int, default=24)
    parser.add_argument("--bucket-window", type=int, default=64)
    parser.add_argument("--max-senses", type=int, default=6)
    parser.add_argument("--max-cluster-size", type=int, default=12)
    return parser.parse_args(argv)


def build_policy(args: argparse.Namespace) -> ResolutionPolicy:
    return ResolutionPolicy(
        candidate_window=args.candidate_window,
        top_k=args.top_k,
        bucket_window=args.bucket_window,
        max_senses=args.max_senses,
        max_cluster_size=args.max_cluster_size,
    )


async def get_database_name(engine: AsyncEngine) -> str:
    async with engine.connect() as connection:
        database_name = await connection.scalar(text("SELECT current_database()"))
    if not isinstance(database_name, str) or not database_name:
        raise RuntimeError("无法获取当前 PostgreSQL 数据库名称")
    return database_name


def confirm_apply(database_name: str, cluster_count: int) -> bool:
    expected = f"{database_name} APPLY {cluster_count}"
    print("即将执行自动技能合并。")
    print(f"请输入以下内容确认：{expected}")
    try:
        return input("> ").strip() == expected
    except EOFError:
        return False


def print_plan(plan: SkillResolutionPlan) -> None:
    metrics = plan.metrics
    print(
        "技能自动解析计划："
        f"skills={metrics.skill_count}, "
        f"candidates={metrics.candidate_pair_count}/{metrics.full_pair_count}, "
        f"exact_pairs={metrics.exact_pair_count}, "
        f"clusters={metrics.merged_cluster_count}, "
        f"merged_skills={metrics.merged_skill_count}, "
        "llm_calls=0"
    )
    for cluster in plan.clusters:
        print(
            f"- {cluster.target_name} <- {', '.join(cluster.source_names)} "
            f"(confidence={cluster.confidence:.4f}; "
            f"rules={','.join(cluster.rules) or 'context'})"
        )


def write_report(
    path: Path,
    plan: SkillResolutionPlan,
    *,
    mode: str,
    outcomes: Sequence[ClusterExecutionOutcome],
) -> None:
    status_counts = {
        status: sum(outcome.status == status for outcome in outcomes)
        for status in ("validated", "applied", "failed")
    }
    payload = {
        "format": "artifex-skill-resolution-v1",
        "method": "joint_open_world_repair",
        "mode": mode,
        "execution": status_counts,
        "outcomes": [asdict(outcome) for outcome in outcomes],
        "metrics": asdict(plan.metrics),
        "clusters": [asdict(cluster) for cluster in plan.clusters],
        "decisions": [asdict(decision) for decision in plan.decisions],
    }
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        json.dumps(payload, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )


async def async_main(argv: Sequence[str] | None = None) -> int:
    args = parse_args(argv)
    try:
        policy = build_policy(args)
    except ValueError as error:
        print(f"参数错误：{error}", file=sys.stderr)
        return 2

    settings = Settings()
    engine = create_postgres_engine(settings)
    session_factory = create_postgres_session_factory(engine)
    resolver = JointOpenWorldSkillResolver(policy)
    try:
        database_name = await get_database_name(engine)
        async with session_factory() as lock_session:
            lock_repository = SkillResolutionRepository(lock_session)
            if not await lock_repository.try_lock_run():
                await lock_session.rollback()
                print(
                    "另一个技能解析任务正在运行，本次未生成或执行计划。",
                    file=sys.stderr,
                )
                return 2
            try:
                plan = await build_plan(session_factory, resolver)
                print_plan(plan)

                if args.apply:
                    if not args.yes and not confirm_apply(
                        database_name,
                        len(plan.clusters),
                    ):
                        print("确认内容不匹配，操作已取消。")
                        return 1
                    outcomes = await execute_plan(
                        session_factory,
                        resolver,
                        plan.clusters,
                        apply=True,
                    )
                    mode = "apply"
                else:
                    outcomes = await execute_plan(
                        session_factory,
                        resolver,
                        plan.clusters,
                        apply=False,
                    )
                    mode = "dry_run"
            finally:
                await lock_session.rollback()

        succeeded_status = "applied" if args.apply else "validated"
        succeeded = sum(
            outcome.status == succeeded_status for outcome in outcomes
        )
        failed = sum(outcome.status == "failed" for outcome in outcomes)
        if args.apply:
            print(f"已提交 {succeeded} 个技能合并簇；失败 {failed} 个。")
        else:
            print(
                f"dry-run 已验证 {succeeded} 个技能合并簇、失败 {failed} 个，"
                "每簇均已回滚且未提交业务行或 Outbox；"
                "PostgreSQL 自增序列可能前移，Neo4j 未修改。"
            )
        for outcome in outcomes:
            if outcome.status == "failed":
                print(
                    f"- {'致命失败' if outcome.fatal else '失败'}："
                    f"{outcome.planned_cluster.target_name} <- "
                    f"{', '.join(outcome.planned_cluster.source_names)}: "
                    f"{outcome.error_type}: {outcome.error_message}",
                    file=sys.stderr,
                )

        if args.report is not None:
            try:
                write_report(
                    args.report,
                    plan,
                    mode=mode,
                    outcomes=outcomes,
                )
            except OSError as error:
                print(
                    "数据库执行结果已保留，但报告写入失败："
                    f"{type(error).__name__}: {error}",
                    file=sys.stderr,
                )
                return 3
            else:
                print(f"报告已写入：{args.report}")
        return 2 if failed else 0
    except Exception as error:
        print(
            f"技能自动解析失败：{type(error).__name__}: {error}",
            file=sys.stderr,
        )
        return 2
    finally:
        await engine.dispose()


def main(argv: Sequence[str] | None = None) -> int:
    return asyncio.run(async_main(argv))


if __name__ == "__main__":
    raise SystemExit(main())
