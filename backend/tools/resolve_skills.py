"""规划或应用自动化的 Joint 开放世界技能修复。

从 ``backend/`` 目录运行：

    uv run python tools/resolve_skills.py --dry-run
    uv run python tools/resolve_skills.py --apply

默认会在每个集群的一次回滚事务中执行完整合并流程。``--apply`` 会在提交前重新验证
每个集群。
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
from artifex.llm import (
    LLMCapacityLimiter,
    StructuredLLMRuntime,
    create_llm_runtime,
)
from artifex.models.base import DEFAULT_WORKSPACE_ID
from artifex.ontology.skill_abstain_reviewer import SkillAbstainReviewer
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
from artifex.storage.postgres.skill_resolution import SkillResolutionRunLock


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
    parser.add_argument(
        "--workspace-id",
        default=DEFAULT_WORKSPACE_ID,
        help=f"只解析指定 Workspace 的技能，默认 {DEFAULT_WORKSPACE_ID}",
    )
    parser.add_argument(
        "--no-llm-review",
        action="store_true",
        help="仅运行确定性解析，不调用 env 中配置的 LLM 复核 ABSTAIN",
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
        f"llm_calls={metrics.llm_calls}, "
        f"llm_eligible={metrics.llm_eligible_pair_count}, "
        f"llm_cached={metrics.llm_cached_pair_count}, "
        f"llm_selected={metrics.llm_selected_pair_count}, "
        f"llm_reviewed={metrics.llm_reviewed_pair_count}, "
        f"llm_budget_skipped={metrics.llm_budget_skipped_pair_count}, "
        f"llm_failed_batches={metrics.llm_failed_batch_count}"
    )
    for cluster in plan.clusters:
        print(
            f"- {cluster.target_name} <- {', '.join(cluster.source_names)} "
            f"(confidence={cluster.confidence:.4f}; "
            f"rules={','.join(cluster.rules) or 'context'})"
        )


def _llm_plan_incomplete(plan: SkillResolutionPlan) -> bool:
    return bool(
        plan.metrics.llm_failed_batch_count
        or plan.metrics.llm_budget_skipped_pair_count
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
        "reviews": [asdict(review) for review in plan.reviews],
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
    session_factory = create_postgres_session_factory(
        engine,
        workspace_id=args.workspace_id,
    )
    resolver = JointOpenWorldSkillResolver(policy)
    llm_runtime: StructuredLLMRuntime | None = None
    try:
        reviewer = None
        if settings.skill_resolution_llm_enabled and not args.no_llm_review:
            llm_runtime = create_llm_runtime(
                settings,
                scenario="skill_pair_review",
            )
            reviewer = SkillAbstainReviewer(
                llm_runtime,
                settings,
                LLMCapacityLimiter(settings.llm_concurrency),
            )
        database_name = await get_database_name(engine)
        print(f"目标 Workspace：{args.workspace_id}")
        run_lock = SkillResolutionRunLock(engine)
        interactive_apply = args.apply and not args.yes
        if interactive_apply:
            # Do not make the automatic worker wait while a human reads the
            # preview.  The second lease plus per-cluster fingerprints still
            # revalidate the exact plan that was confirmed.
            async with run_lock.try_acquire() as lease:
                if lease is None:
                    print(
                        "另一个技能解析任务正在运行，"
                        "本次未生成或执行计划。",
                        file=sys.stderr,
                    )
                    return 2
                plan = await build_plan(session_factory, resolver, reviewer)
            print_plan(plan)
            if _llm_plan_incomplete(plan):
                outcomes = ()
                mode = "apply_deferred"
            elif not confirm_apply(database_name, len(plan.clusters)):
                print("确认内容不匹配，操作已取消。")
                return 1
            else:
                async with run_lock.try_acquire() as lease:
                    if lease is None:
                        print(
                            "确认后另一个技能解析任务已开始，"
                            "本次未执行过期计划。",
                            file=sys.stderr,
                        )
                        return 2
                    outcomes = await execute_plan(
                        session_factory,
                        resolver,
                        plan.clusters,
                        apply=True,
                        reviews=plan.reviews,
                        run_lease=lease,
                    )
                mode = "apply"
        else:
            async with run_lock.try_acquire() as lease:
                if lease is None:
                    print(
                        "另一个技能解析任务正在运行，"
                        "本次未生成或执行计划。",
                        file=sys.stderr,
                    )
                    return 2
                plan = await build_plan(session_factory, resolver, reviewer)
                print_plan(plan)
                if args.apply and _llm_plan_incomplete(plan):
                    outcomes = ()
                    mode = "apply_deferred"
                elif args.apply:
                    outcomes = await execute_plan(
                        session_factory,
                        resolver,
                        plan.clusters,
                        apply=True,
                        reviews=plan.reviews,
                        run_lease=lease,
                    )
                    mode = "apply"
                else:
                    outcomes = await execute_plan(
                        session_factory,
                        resolver,
                        plan.clusters,
                        apply=False,
                        reviews=plan.reviews,
                        run_lease=lease,
                    )
                    mode = "dry_run"

        succeeded_status = "applied" if args.apply else "validated"
        succeeded = sum(
            outcome.status == succeeded_status for outcome in outcomes
        )
        failed = sum(outcome.status == "failed" for outcome in outcomes)
        if args.apply:
            if mode == "apply_deferred":
                print("LLM 计划尚未完整，本次未写入任何技能合并。")
            else:
                print(f"已原子提交 {succeeded} 个技能合并簇；失败 {failed} 个。")
        else:
            print(
                f"dry-run 已验证 {succeeded} 个技能合并簇、失败 {failed} 个，"
                "整轮事务已回滚且未提交技能业务行或 Outbox；"
                "如启用 LLM，合法复核结果会幂等提交到指纹缓存；"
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

        llm_failed_batches = plan.metrics.llm_failed_batch_count
        llm_budget_skipped = plan.metrics.llm_budget_skipped_pair_count
        if llm_failed_batches:
            print(
                "LLM 复核存在失败批次，本次只保留成功缓存，"
                "未写入任何技能合并；请在服务恢复后重试。",
                file=sys.stderr,
            )
        if llm_budget_skipped:
            print(
                "仍有未缓存候选超出单轮 LLM 预算；"
                "手工 CLI 需要再次运行以处理下一页。",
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
        return 2 if failed or llm_failed_batches or llm_budget_skipped else 0
    except Exception as error:
        print(
            f"技能自动解析失败：{type(error).__name__}: {error}",
            file=sys.stderr,
        )
        return 2
    finally:
        try:
            if llm_runtime is not None:
                await llm_runtime.close()
        finally:
            await engine.dispose()


def main(argv: Sequence[str] | None = None) -> int:
    return asyncio.run(async_main(argv))


if __name__ == "__main__":
    raise SystemExit(main())
