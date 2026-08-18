"""Manage per-workspace Agent rollout and run compliance gates.

使用（在 ``backend/`` 目录执行）::

    uv run python tools/agent_rollout.py --list
    uv run python tools/agent_rollout.py --workspace ws_default --set ask_me --actor admin --reason "试点"
    uv run python tools/agent_rollout.py --workspace ws_default --promote --actor admin --reason "观察期达标"
    uv run python tools/agent_rollout.py --workspace ws_default --demote --actor admin --reason "成本超限"
    uv run python tools/agent_rollout.py --decide --metrics summary.json \
        --compliance-config ../configs/agent_compliance.yaml --cost-budget 5 --min-success 0.7

灰度顺序：``shadow -> ask_me -> review_for_me -> full_access``；晋升到需要合规
门禁的阶段（review_for_me 需要 hitl/r3_disabled，full_access 需要更多）时，
门禁未通过会拒绝晋升（exit 2）。
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path
import sys

import yaml

from artifex.agent.observability import ObservationSummary
from artifex.agent.rollout import (
    ComplianceConfig,
    ComplianceReporter,
    RolloutAutopilot,
    RolloutDecider,
    RolloutPolicy,
    RolloutStage,
    RolloutStateStore,
    WorkspaceRolloutState,
)


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Agent 按 Workspace 灰度放量管理")
    parser.add_argument(
        "--store",
        type=Path,
        default=Path("../runtime/agent-rollout/state.jsonl"),
        help="放量状态存储路径",
    )
    parser.add_argument(
        "--compliance-config",
        type=Path,
        default=Path("../configs/agent_compliance.yaml"),
        help="合规配置 YAML",
    )
    parser.add_argument("--list", action="store_true", help="列出所有 Workspace 放量状态")
    parser.add_argument("--workspace", help="目标 Workspace ID")
    parser.add_argument("--set", choices=[stage.value for stage in RolloutStage], help="直接设置阶段")
    parser.add_argument("--promote", action="store_true", help="晋升到下一阶段")
    parser.add_argument("--demote", action="store_true", help="回退到上一阶段")
    parser.add_argument("--decide", action="store_true", help="按观测指标给出放量决策")
    parser.add_argument(
        "--autopilot",
        action="store_true",
        help="与 --decide 配合，自动持久化 promote/rollback 得到的阶段（dry-run 默认仅打印）",
    )
    parser.add_argument("--metrics", type=Path, help="观测摘要 JSON（agent_observe 输出）")
    parser.add_argument("--cost-budget", type=float, default=5.0, help="每采纳结果成本预算(USD)")
    parser.add_argument("--min-success", type=float, default=0.7, help="成功率下限")
    parser.add_argument("--actor", help="操作人")
    parser.add_argument("--reason", help="操作原因")
    return parser.parse_args(argv)


def _load_compliance(path: Path) -> ComplianceReporter:
    """加载合规配置（仅门禁相关子命令需要）。"""
    return ComplianceReporter(
        ComplianceConfig.model_validate(
            yaml.safe_load(path.read_text(encoding="utf-8"))
        )
    )


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    store = RolloutStateStore(args.store)
    policy = RolloutPolicy()

    if args.list:
        _print_states(store.load_all())
        return 0

    if not args.workspace:
        print("需要 --workspace", file=sys.stderr)
        return 2

    state = store.get(args.workspace)
    action_taken = False

    if args.set:
        target = RolloutStage(args.set)
        if not policy.allowed_transition(state.stage, target):
            print(
                f"不允许从 {state.stage.value} 设置到 {target.value}（只能前进）",
                file=sys.stderr,
            )
            return 2
        required = policy.require_gates(target)
        if required:
            compliance = _load_compliance(args.compliance_config)
            if not compliance.passed_for(target, required):
                _print_gate_failures(compliance, required)
                return 2
        state = WorkspaceRolloutState(
            workspace_id=state.workspace_id,
            stage=target,
            updated_at=state.updated_at,
            updated_by=args.actor or state.updated_by,
            reason=args.reason or state.reason,
            gate_evidence=state.gate_evidence,
        )
        action_taken = True

    if args.promote:
        from datetime import UTC, datetime

        state = WorkspaceRolloutState(
            workspace_id=state.workspace_id,
            stage=state.stage,
            updated_at=datetime.now(UTC),
            updated_by=state.updated_by,
            reason=state.reason,
            gate_evidence=state.gate_evidence,
        )
        try:
            decider = RolloutDecider(
                policy=policy,
                compliance=_load_compliance(args.compliance_config),
            )
            state = decider.promote(
                state,
                actor=args.actor or "cli",
                reason=args.reason or "晋升",
            )
            action_taken = True
        except Exception as error:
            print(f"晋升被拒绝: {error}", file=sys.stderr)
            return 2

    if args.demote:
        decider = RolloutDecider(policy=policy)
        state = decider.rollback(
            state,
            actor=args.actor or "cli",
            reason=args.reason or "回退",
        )
        action_taken = True

    if args.decide:
        if not args.metrics:
            print("--decide 需要 --metrics", file=sys.stderr)
            return 2
        summary = _load_summary(args.metrics)
        decider = RolloutDecider(
            policy=policy,
            compliance=_load_compliance(args.compliance_config),
            max_cost_per_accepted_usd=float_to_decimal(args.cost_budget),
            min_success_rate=args.min_success,
        )
        if args.autopilot:
            # 连接观测摘要 -> 决策 -> 状态持久化，形成发布自动收口闭环。
            autopilot = RolloutAutopilot(
                decider,
                store,
                actor=args.actor or "autopilot",
                mutating=True,
            )
            run = autopilot.run(args.workspace, summary)
            decision = run.decision
            persisted_note = (
                f"，已持久化到阶段 {run.stage}" if run.persisted else "（无阶段变化，未写库）"
            )
            print(
                f"autopilot: {decision.action}{persisted_note}"
            )
        else:
            decision = decider.decide(state, summary)
        print(json.dumps(_decision_dict(decision), ensure_ascii=False, indent=2))
        return 0

    if action_taken:
        store.upsert(state)
        print(
            f"{state.workspace_id}: {state.stage.value} "
            f"(by {state.updated_by}, {state.reason or '-'})"
        )
    return 0


def _print_states(states: dict[str, WorkspaceRolloutState]) -> None:
    header = "| Workspace | 阶段 | 更新时间 | 操作人 | 原因 |\n|---|---|---|---|---|"
    rows = [
        "| {w} | {s.stage.value} | {s.updated_at:%Y-%m-%d %H:%M} | "
        "{s.updated_by or '-'} | {s.reason or '-'} |".format(w=key, s=state)
        for key, state in sorted(states.items())
    ]
    print(header)
    print("\n".join(rows) if rows else "（无记录，默认 shadow）")


def _print_gate_failures(compliance: ComplianceReporter, required: tuple[str, ...]) -> None:
    print("合规门禁未通过，拒绝操作：", file=sys.stderr)
    for gate_id in required:
        result = compliance.check(gate_id)
        print(f"  - [{gate_id}] {'通过' if result.passed else '失败'}: {result.detail}", file=sys.stderr)


def _load_summary(path: Path) -> ObservationSummary:
    raw = json.loads(path.read_text(encoding="utf-8"))
    latency = raw.get("latency_ms") or {}
    raw["latency_ms"] = (
        latency.get("p50"),
        latency.get("p95"),
        latency.get("p99"),
    )
    return ObservationSummary.model_validate(raw)


def _decision_dict(decision) -> dict[str, object]:
    return {
        "workspace_id": decision.workspace_id,
        "stage": decision.stage.value,
        "compliance_passed": decision.compliance_passed,
        "rollback": decision.rollback,
        "rollback_reasons": list(decision.rollback_reasons),
        "gate_failures": list(decision.gate_failures),
        "action": decision.action,
    }


def float_to_decimal(value: float):
    from decimal import Decimal

    return Decimal(str(value))


if __name__ == "__main__":
    raise SystemExit(main())
