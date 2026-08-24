from __future__ import annotations

import asyncio
from pathlib import Path

import pytest

from artifex.agent.evaluation import (
    AgentEvalRunner,
    AgentEvalSet,
    AgentJudge,
    EvalResponse,
    LiveAgentEvalSubject,
    OfflineEvalSubject,
    RegressionGate,
    build_run_request,
    engine_runner,
)
from artifex.agent.evaluation.schema import AgentEvalCase, utc_now
from tests.fakes import FakeStructuredLLMRuntime


def _case(case_id: str = "case_1") -> AgentEvalCase:
    return AgentEvalCase(
        case_id=case_id,
        task="分析岗位与简历匹配",
        expected_behavior="给出技能差距",
        golden="应列出至少 3 项差距",
        created_at=utc_now(),
    )


class TestEvalSet:
    def test_create_add_load_bumps_version(self, tmp_path: Path) -> None:
        eval_set = AgentEvalSet.create("matching", version="1.0")
        assert eval_set.version == "1.0"
        eval_set.add_case(_case())
        assert eval_set.version == "1.0.1"  # 失败样本回流仅 bump patch
        eval_set.save(tmp_path)
        loaded = AgentEvalSet.load(tmp_path)
        assert loaded.case_count == 1
        assert loaded.get("case_1") is not None

    def test_duplicate_case_rejected(self) -> None:
        eval_set = AgentEvalSet.create("matching")
        eval_set.add_case(_case())
        with pytest.raises(Exception):
            eval_set.add_case(_case())

    def test_load_missing_manifest_raises(self, tmp_path: Path) -> None:
        with pytest.raises(Exception):
            AgentEvalSet.load(tmp_path)


class TestAgentJudge:
    def test_pointwise_score(self) -> None:
        runtime = FakeStructuredLLMRuntime(
            responses=[{"reason": "满足期望行为且事实正确", "score": 4}]
        )
        judge = AgentJudge(runtime, threshold=4)
        result = asyncio.run(judge.score(_case(), EvalResponse(output="答案")))
        assert result.score == 4
        assert result.passed is True
        assert result.reason

    def test_pairwise_inconsistent_becomes_tie(self) -> None:
        # 两次判定相反（顺序交换后仍选同一方），按协议记为 TIE 且 inconsistent
        runtime = FakeStructuredLLMRuntime(
            responses=[
                {"reason": "A 更好", "verdict": "A"},
                {"reason": "A 更好", "verdict": "A"},
            ]
        )
        judge = AgentJudge(runtime)
        result = asyncio.run(
            judge.compare(
                _case(),
                EvalResponse(output="answer A"),
                EvalResponse(output="answer B"),
            )
        )
        assert result.verdict == "TIE"
        assert result.consistent is False

    def test_pairwise_consistent_wins(self) -> None:
        runtime = FakeStructuredLLMRuntime(
            responses=[
                {"reason": "A 更好", "verdict": "A"},
                {"reason": "B 更好", "verdict": "B"},  # 交换顺序后仍选 A 对应方
            ]
        )
        judge = AgentJudge(runtime)
        result = asyncio.run(
            judge.compare(
                _case(),
                EvalResponse(output="answer A"),
                EvalResponse(output="answer B"),
            )
        )
        assert result.verdict == "A"
        assert result.consistent is True

    def test_threshold_validated(self) -> None:
        runtime = FakeStructuredLLMRuntime()
        with pytest.raises(ValueError):
            AgentJudge(runtime, threshold=6)


class TestRegression:
    def test_runner_summary(self) -> None:
        runtime = FakeStructuredLLMRuntime(
            responses=[
                {"reason": "好", "score": 5},
                {"reason": "差", "score": 2},
            ]
        )
        judge = AgentJudge(runtime, threshold=4)
        eval_set = AgentEvalSet.create("matching")
        eval_set.add_case(_case("a"))
        eval_set.add_case(_case("b"))
        subject = OfflineEvalSubject(
            {
                "a": EvalResponse(output="ok"),
                "b": EvalResponse(output="poor"),
            }
        )
        runner = AgentEvalRunner(judge)
        summary = asyncio.run(runner.run(eval_set, subject))
        assert summary.total_cases == 2
        assert summary.passed_count == 1
        assert summary.pass_rate == 0.5
        assert summary.average_score == 3.5

    def test_gate_blocks_regression(self) -> None:
        gate = RegressionGate(max_regressions=0, max_average_drop=0.5)
        decision = gate.evaluate({"a": 4.0}, {"a": 3.0})
        assert decision.passed is False
        assert len(decision.regressed_cases) == 1

    def test_gate_passes_on_improvement(self) -> None:
        gate = RegressionGate(max_regressions=0, max_average_drop=0.5)
        decision = gate.evaluate({"a": 3.0}, {"a": 5.0})
        assert decision.passed is True

    def test_unpriced_model_does_not_crash_with_cost(self) -> None:
        from artifex.agent.observability import CostCalculator, PriceTable

        runtime = FakeStructuredLLMRuntime(responses=[{"reason": "好", "score": 5}])
        judge = AgentJudge(runtime, threshold=4)
        eval_set = AgentEvalSet.create("matching")
        eval_set.add_case(_case("a"))
        subject = OfflineEvalSubject(
            {"a": EvalResponse(output="ok", model="live-agent", provider="engine")}
        )
        # 空价格表：任何 provider/model 均未定价（allow_unknown 默认 False）。
        runner = AgentEvalRunner(
            judge,
            cost_calculator=CostCalculator(PriceTable.empty()),
        )
        summary = asyncio.run(runner.run(eval_set, subject))
        assert summary.total_cases == 1
        assert summary.total_cost_rmb == 0.0  # 未定价则记零，不崩溃

    def test_empty_eval_set_summary_is_valid(self) -> None:
        # 空评测集 average_score=0.0 是无数据哨兵，不应违反模型约束
        judge = AgentJudge(FakeStructuredLLMRuntime(), threshold=4)
        eval_set = AgentEvalSet.create("empty")
        runner = AgentEvalRunner(judge)
        summary = asyncio.run(runner.run(eval_set, OfflineEvalSubject({})))
        assert summary.total_cases == 0
        assert summary.average_score == 0.0
        assert summary.pass_rate == 0.0

    def test_load_rejects_case_count_mismatch(self, tmp_path: Path) -> None:
        from artifex.agent.evaluation import AgentEvalSet
        from artifex.agent.evaluation.dataset import EvalSetError

        eval_set = AgentEvalSet.create("matching")
        eval_set.add_case(_case("a"))
        eval_set.save(tmp_path)
        # 人为破坏 manifest，使 case_count 与实际行数不一致
        manifest = tmp_path / "manifest.json"
        raw = manifest.read_text(encoding="utf-8").replace('"case_count": 1', '"case_count": 2')
        manifest.write_text(raw, encoding="utf-8")
        with pytest.raises(EvalSetError):
            AgentEvalSet.load(tmp_path)


class TestLiveAgentEvalSubject:
    def _case(self) -> AgentEvalCase:
        return _case("live_1")

    def test_produces_response_from_engine_result(self) -> None:
        async def runner(request, authorization):
            from artifex.agent.contracts import (
                AgentRunResult,
                BudgetState,
                TerminalReason,
            )

            return AgentRunResult(
                run_id=request.run_id,
                terminal_reason=TerminalReason.COMPLETED,
                final_response="匹配结果摘要",
                budget_state=BudgetState(input_tokens=10, output_tokens=4),
            )

        subject = LiveAgentEvalSubject(runner)
        response = asyncio.run(subject.produce(self._case()))
        assert response.output == "匹配结果摘要"
        assert response.input_tokens == 10
        assert response.output_tokens == 4

    def test_raises_when_engine_fails(self) -> None:
        async def runner(request, authorization):
            from artifex.agent.contracts import (
                AgentRunResult,
                BudgetState,
                TerminalReason,
            )

            return AgentRunResult(
                run_id=request.run_id,
                terminal_reason=TerminalReason.FAILED,
                error_code="AGENT_MODE_DISABLED",
                budget_state=BudgetState(),
            )

        subject = LiveAgentEvalSubject(runner)
        with pytest.raises(Exception):
            asyncio.run(subject.produce(self._case()))

    def test_build_run_request_carries_purpose(self) -> None:
        request = build_run_request(
            _case(),
            run_id="run_ev",
            session_id="session_ev",
            purpose="验证匹配能力",
        )
        assert request.run_id == "run_ev"
        assert request.session_id == "session_ev"
        assert "验证匹配能力" in request.purpose

    def test_engine_runner_returns_bound_method(self) -> None:
        class _Engine:
            async def run(self, request=None, authorization=None) -> None:
                return None

        assert callable(engine_runner(_Engine()))
