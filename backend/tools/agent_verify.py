"""Deterministic self-check for the Agent 评测/观测/发布收口 planes.

Runs offline scenario checks（价格/成本、百分位聚合、cost per accepted、
放量迁移与门禁、评测集版本化与回归门禁、judge 双跑一致性）并输出
PASS/FAIL 报告，作为发布前的离线证明。不依赖数据库与真实 LLM。

使用（在 ``backend/`` 目录执行）::

    uv run python tools/agent_verify.py
"""

from __future__ import annotations

import asyncio
from datetime import UTC, datetime
from decimal import Decimal
from pathlib import Path
import tempfile
from typing import Any

from artifex.agent.evaluation import (
    AgentEvalSet,
    AgentJudge,
    EvalResponse,
    RegressionGate,
)
from artifex.agent.evaluation.schema import AgentEvalCase, utc_now
from artifex.agent.observability import (
    CostCalculator,
    ObservationAggregator,
    PriceTable,
    TokenPrice,
    UsageRecord,
    UsageRecordReader,
    UsageRecordSink,
)
from artifex.agent.rollout import (
    ComplianceConfig,
    ComplianceReporter,
    RolloutDecider,
    RolloutPolicy,
    RolloutStage,
    WorkspaceRolloutState,
)
from artifex.llm import LLMUsageAccumulator, StructuredLLMResult


def _write_usage_records(path: Path) -> None:
    """Write the canonical 5-record sample used by the aggregation checks."""
    sink = UsageRecordSink(path)
    occurred_at = datetime.now(UTC)
    for i, latency in enumerate((100, 200, 300, 400, 500), start=1):
        sink.append(
            UsageRecord(
                record_id=f"r{i}",
                occurred_at=occurred_at,
                workspace_id="ws_default",
                run_id="run_1",
                model="m1",
                provider="test",
                input_tokens=1000,
                output_tokens=100,
                cache_read_tokens=100,
                latency_ms=latency,
                outcome="succeeded" if i <= 4 else "failed",
                accepted=i <= 4,
            )
        )


def _checks() -> list[tuple[str, bool, str]]:
    results: list[tuple[str, bool, str]] = []
    now = datetime.now(UTC)

    def record(name: str, passed: bool, detail: str = "") -> None:
        results.append((name, passed, detail))

    # --- 1. 价格与成本 ---
    table = PriceTable(
        version="test/1.0",
        entries={
            "test/*": TokenPrice(
                input_per_million=Decimal("1"),
                output_per_million=Decimal("2"),
                cache_read_per_million=Decimal("0.5"),
            )
        },
        default=TokenPrice(input_per_million=Decimal("1"), output_per_million=Decimal("2")),
    )
    calculator = CostCalculator(table)
    cost = calculator.calculate(
        provider="test",
        model="m1",
        input_tokens=1_000_000,
        output_tokens=1_000_000,
    )
    record("成本计算", cost == Decimal("3.0"), f"cost={cost}")

    # --- 2. 观测聚合：p50/p95 与 cost per accepted ---
    with tempfile.TemporaryDirectory() as tmp:
        _write_usage_records(Path(tmp) / "usage.jsonl")
        reader = UsageRecordReader([Path(tmp) / "usage.jsonl"])
        summary = ObservationAggregator(reader.iter_records(), calculator).summarize()
        record("p50 延迟", summary.latency_ms[0] == 300, f"p50={summary.latency_ms[0]}")
        record("p95 延迟", summary.latency_ms[1] == 500, f"p95={summary.latency_ms[1]}")
        record(
            "cost per accepted",
            summary.accepted_count == 4 and summary.cost_per_accepted_rmb is not None,
            f"accepted={summary.accepted_count} cpa={summary.cost_per_accepted_rmb}",
        )

    # --- 3. 放量：迁移、门禁、回退 ---
    policy = RolloutPolicy()
    record("放量迁移", policy.allowed_transition(RolloutStage.SHADOW, RolloutStage.ASK_ME))
    record(
        "禁止回退",
        not policy.allowed_transition(RolloutStage.ASK_ME, RolloutStage.SHADOW),
    )
    compliance = ComplianceReporter(
        ComplianceConfig(hitl_enabled=False, r3_tool_registered=False)
    )
    record(
        "合规门禁拦截",
        not compliance.passed_for(RolloutStage.REVIEW_FOR_ME, ("hitl", "r3_disabled")),
    )
    decider = RolloutDecider(
        policy=policy,
        compliance=ComplianceReporter(
            ComplianceConfig(
                hitl_enabled=True,
                audit_retention_days=365 * 3,
                model_attributions=("glm-4",),
                r3_tool_registered=False,
            )
        ),
        max_cost_per_accepted_rmb=Decimal("1"),
        min_success_rate=0.85,  # 场景成功率 0.8 < 0.85，触发自动回退
    )
    state = WorkspaceRolloutState(
        workspace_id="ws_default",
        stage=RolloutStage.ASK_ME,
        updated_at=now,
    )
    decision = decider.decide(state, summary)
    record(
        "成本/成功率触发回退",
        decision.rollback and bool(decision.rollback_reasons),
        "; ".join(decision.rollback_reasons),
    )

    # --- 4. 评测：评测集版本化 + 回归门禁 ---
    with tempfile.TemporaryDirectory() as tmp:
        directory = Path(tmp)
        eval_set = AgentEvalSet.create("verify", version="1.0")
        eval_set.add_case(
            AgentEvalCase(
                case_id="case_1",
                task="分析岗位与简历匹配",
                expected_behavior="给出技能差距",
                created_at=utc_now(),
            )
        )
        eval_set.save(directory)
        reloaded = AgentEvalSet.load(directory)
        record(
            "评测集版本递增",
            eval_set.version == "1.0.1" and reloaded.case_count == 1,
            f"version={reloaded.version}",
        )
        gate = RegressionGate(max_regressions=0, max_average_drop=0.5)
        decision = gate.evaluate({"case_1": 4.0}, {"case_1": 3.0})
        record("回归门禁拦截", not decision.passed, "; ".join(decision.violations))

    # --- 5. judge 双跑一致性 ---
    async def judge_check() -> bool:
        # 位置偏差示例：两次都选 A 位置 → 归一化后结论相反 → TIE 且 inconsistent
        runtime = _ScriptedRuntime(
            outputs=[{"reason": "A 更准确", "verdict": "A"}, {"reason": "A 更准确", "verdict": "A"}]
        )
        judge = AgentJudge(runtime)
        case = AgentEvalCase(
            case_id="case_1",
            task="t",
            expected_behavior="e",
            created_at=utc_now(),
        )
        result = await judge.compare(
            case,
            EvalResponse(output="answer A"),
            EvalResponse(output="answer B"),
        )
        # 两次结论相反（A 与交换后的 A），按协议应为 TIE 且 inconsistent
        return result.verdict == "TIE" and not result.consistent

    record("judge 双跑一致协议", asyncio.run(judge_check()))

    return results


def main(argv: list[str] | None = None) -> int:
    checks = _checks()
    failed = [item for item in checks if not item[1]]
    width = max(len(name) for name, _, _ in checks)
    for name, passed, detail in checks:
        mark = "PASS" if passed else "FAIL"
        print(f"[{mark}] {name:<{width}} {detail}")
    print()
    print(f"总计 {len(checks)} 项，通过 {len(checks) - len(failed)} 项，失败 {len(failed)} 项")
    return 1 if failed else 0


class _ScriptedRuntime:
    """Minimal scripted runtime returning canned judge outputs."""

    provider = "test"
    endpoint_hostname = "test.local"
    output_strategy = "prompted_json"
    model_name = "verify-model"

    def __init__(self, outputs: list[dict[str, Any]]) -> None:
        self._outputs = list(outputs)

    async def run(self, **kwargs):
        raw = self._outputs.pop(0)
        output_type = kwargs["output_type"]
        accumulator = kwargs.get("usage") or LLMUsageAccumulator()
        accumulator.record_request()
        accumulator.record_response(
            {"prompt_tokens": 10, "completion_tokens": 5}
        )
        return StructuredLLMResult(
            output=output_type.model_validate(raw),
            raw_response={"kind": "response"},
            usage=accumulator.snapshot(),
            model_name=self.model_name,
            output_strategy=self.output_strategy,
        )

    async def complete_text(self, **kwargs):
        raise NotImplementedError

    async def close(self) -> None:
        return None


if __name__ == "__main__":
    raise SystemExit(main())
