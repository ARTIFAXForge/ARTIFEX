"""Run an Agent evaluation set through a subject and an LLM-as-a-judge.

使用（在 ``backend/`` 目录执行）::

    uv run python tools/agent_eval.py --set ../outputs/agent-eval/matching --responses responses.jsonl
    uv run python tools/agent_eval.py --set ../outputs/agent-eval/matching --responses responses.jsonl \
        --baseline baseline.json --prices ../configs/agent_prices.yaml

``responses.jsonl`` 每行一个候选回答：``{"case_id": "...", "output": "...",
"model": "...", "provider": "..."}``；``--baseline`` 提供 ``{case_id: score}``
时输出回归门禁结果（默认任何回退都拦发布）。评测报告输出到
``../outputs/agent-eval/<run-id>/report.md``。
"""

from __future__ import annotations

import argparse
import asyncio
import json
from datetime import UTC, datetime
from pathlib import Path
import sys

from pydantic import BaseModel, ConfigDict

from artifex.agent.evaluation import (
    AgentEvalRunner,
    AgentEvalSet,
    AgentJudge,
    EvalResponse,
    OfflineEvalSubject,
    RegressionGate,
    render_eval_report,
)
from artifex.agent.observability import CostCalculator, PriceTable
from artifex.core.settings import Settings
from artifex.llm import create_llm_runtime


class _ResponseLine(BaseModel):
    """One candidate answer row in the responses JSONL file."""

    model_config = ConfigDict(extra="ignore")

    case_id: str
    output: str
    input_tokens: int = 0
    output_tokens: int = 0
    cache_read_tokens: int = 0
    cache_write_tokens: int = 0
    model: str | None = None
    provider: str | None = None
    latency_ms: int | None = None


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="运行 Agent 评测集并通过 LLM 评测官打分")
    parser.add_argument("--set", type=Path, required=True, help="评测集目录（manifest.json + cases.jsonl）")
    parser.add_argument(
        "--responses",
        type=Path,
        help="候选回答 JSONL（case_id -> output/usage）",
    )
    parser.add_argument(
        "--baseline",
        type=Path,
        help="基线得分 JSON（{case_id: score}），提供后输出回归门禁结果",
    )
    parser.add_argument(
        "--live",
        action="store_true",
        help="用当前 LLM 运行时直接回答问题作为候选（与 --responses 二选一）",
    )
    parser.add_argument("--threshold", type=int, default=4, help="通过阈值（1-5）")
    parser.add_argument(
        "--prices",
        type=Path,
        help="价格表 YAML；提供后报告包含成本列",
    )
    parser.add_argument(
        "--max-regressions",
        type=int,
        default=0,
        help="回归门禁允许的最大回退用例数（默认 0）",
    )
    parser.add_argument(
        "--max-average-drop",
        type=float,
        default=0.5,
        help="回归门禁允许的最大平均分回退（默认 0.5）",
    )
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    if not args.responses and not args.live:
        print("必须提供 --responses 或 --live", file=sys.stderr)
        return 2

    async def run() -> int:
        settings = Settings()
        runtime = create_llm_runtime(settings)
        try:
            eval_set = AgentEvalSet.load(args.set)
            judge = AgentJudge(runtime, threshold=args.threshold)
            cost = (
                CostCalculator(PriceTable.from_yaml(args.prices))
                if args.prices
                else None
            )
            runner = AgentEvalRunner(judge, threshold=args.threshold, cost_calculator=cost)

            if args.live:
                subject = _LiveSubject(runtime)
            else:
                subject = OfflineEvalSubject(_load_responses(args.responses))

            baseline = _load_baseline(args.baseline) if args.baseline else None
            summary = await runner.run(eval_set, subject, baseline=baseline)

            out_dir = (
                Path("../outputs/agent-eval")
                / f"{eval_set.name}-v{eval_set.version}-{_run_suffix()}"
            )
            out_dir.mkdir(parents=True, exist_ok=True)
            report = render_eval_report(summary, judge_model=runtime.model_name)
            (out_dir / "report.md").write_text(report, encoding="utf-8")
            (out_dir / "summary.json").write_text(
                json.dumps(summary.to_dict(), ensure_ascii=False, indent=2),
                encoding="utf-8",
            )
            print(f"报告已写入: {out_dir / 'report.md'}")

            if baseline:
                candidate = {item.case_id: float(item.score) for item in summary.results}
                gate = RegressionGate(
                    max_regressions=args.max_regressions,
                    max_average_drop=args.max_average_drop,
                )
                decision = gate.evaluate(baseline, candidate)
                print(
                    f"回归门禁: {'通过' if decision.passed else '拦截'} "
                    f"(平均差 {decision.average_delta:+.2f}, 回退 "
                    f"{len(decision.regressed_cases)} 个用例)"
                )
                for violation in decision.violations:
                    print(f"  - {violation}")
                if not decision.passed:
                    return 1
            return 0
        finally:
            await runtime.close()

    return asyncio.run(run())


class _LiveSubject:
    """Direct LLM answering each eval task (development/demo convenience)."""

    name = "live"

    def __init__(self, runtime) -> None:
        self._runtime = runtime

    async def produce(self, case) -> EvalResponse:
        result = await self._runtime.complete_text(_live_prompt(case))
        return EvalResponse(
            output=result.content,
            input_tokens=result.usage.input_tokens,
            output_tokens=result.usage.output_tokens,
            cache_read_tokens=result.usage.cache_read_tokens,
            cache_write_tokens=result.usage.cache_write_tokens,
            model=result.model_name,
            provider=self._runtime.provider,
        )


def _live_prompt(case) -> str:
    parts = [f"任务：{case.task}", f"期望行为：{case.expected_behavior}"]
    if case.context:
        parts.append(f"可用上下文：{case.context}")
    return "\n".join(parts)


def _load_responses(path: Path) -> dict[str, EvalResponse]:
    responses: dict[str, EvalResponse] = {}
    for line_no, raw in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
        if not raw.strip():
            continue
        try:
            record = _ResponseLine.model_validate_json(raw)
        except ValueError as error:
            raise SystemExit(f"{path} 第 {line_no} 行非法: {error}") from error
        responses[record.case_id] = EvalResponse(
            output=record.output,
            input_tokens=record.input_tokens,
            output_tokens=record.output_tokens,
            cache_read_tokens=record.cache_read_tokens,
            cache_write_tokens=record.cache_write_tokens,
            model=record.model,
            provider=record.provider,
            latency_ms=record.latency_ms,
        )
    return responses


def _load_baseline(path: Path) -> dict[str, float]:
    raw = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(raw, dict):
        raise SystemExit("--baseline 必须是 {case_id: score} 对象")
    return {str(key): float(value) for key, value in raw.items()}


def _run_suffix() -> str:
    return datetime.now(UTC).strftime("%Y%m%dT%H%M%S")


if __name__ == "__main__":
    raise SystemExit(main())
