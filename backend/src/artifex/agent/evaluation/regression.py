"""Run eval cases through a subject, score with the judge, and gate regressions.

A :class:`EvalSubject` is any producer that turns an :class:`AgentEvalCase` into
an :class:`EvalResponse` — a live Agent run, an offline transcript, or a canned
candidate file. The runner is subject-agnostic so baseline/candidate A/B
comparisons never need to re-run the model twice.
"""

from __future__ import annotations

from collections.abc import Mapping
from decimal import Decimal

from artifex.agent.evaluation.judge import AgentJudge
from artifex.agent.evaluation.schema import (
    AgentEvalCase,
    CaseDelta,
    EvalCaseResult,
    EvalResponse,
    EvalRunSummary,
    RegressionDecision,
)
from artifex.agent.observability.cost import CostCalculator, UnknownPriceError


class EvalSubjectError(RuntimeError):
    """A subject failed to produce a response for a case."""


class EvalSubject:
    """Protocol: produce a response for one eval case."""

    name: str

    async def produce(self, case: AgentEvalCase) -> EvalResponse:
        raise NotImplementedError


class OfflineEvalSubject(EvalSubject):
    """Serve canned responses from a JSONL file: ``{case_id, output, ...}``."""

    name = "offline"

    def __init__(self, responses: Mapping[str, EvalResponse]) -> None:
        self._responses = dict(responses)

    async def produce(self, case: AgentEvalCase) -> EvalResponse:
        response = self._responses.get(case.case_id)
        if response is None:
            raise EvalSubjectError(f"离线响应缺少 case_id: {case.case_id}")
        return response


class AgentEvalRunner:
    """Run a full eval set through subject + judge and summarize."""

    def __init__(
        self,
        judge: AgentJudge,
        *,
        threshold: int | None = None,
        cost_calculator: CostCalculator | None = None,
    ) -> None:
        self._judge = judge
        self._threshold = threshold if threshold is not None else judge.threshold
        self._cost = cost_calculator

    async def run(
        self,
        eval_set,
        subject: EvalSubject,
        *,
        baseline: Mapping[str, float] | None = None,
    ) -> EvalRunSummary:
        results: list[EvalCaseResult] = []
        total_input = 0
        total_output = 0
        total_cost = Decimal("0")
        for case in eval_set.cases():
            try:
                response = await subject.produce(case)
            except EvalSubjectError:
                results.append(
                    EvalCaseResult(
                        case_id=case.case_id,
                        score=1,
                        reason="subject 未产出响应",
                        passed=False,
                        response_length=0,
                        failure_tag=case.failure_tag,
                    )
                )
                continue
            scored = await self._judge.score(case, response)
            total_input += scored.input_tokens + response.input_tokens
            total_output += scored.output_tokens + response.output_tokens
            if self._cost is not None:
                # 成本按候选回答与评测官打分两段分别核算，避免 token 口径
                # 与成本口径不一致（判官 token 已计入总量，成本也应按同模型计）。
                total_cost += _safe_cost(
                    self._cost,
                    provider=response.provider,
                    model=response.model,
                    input_tokens=response.input_tokens,
                    output_tokens=response.output_tokens,
                    cache_read_tokens=response.cache_read_tokens,
                    cache_write_tokens=response.cache_write_tokens,
                )
                total_cost += _safe_cost(
                    self._cost,
                    provider=response.provider,
                    model=scored.model or response.model,
                    input_tokens=scored.input_tokens,
                    output_tokens=scored.output_tokens,
                )
            results.append(
                EvalCaseResult(
                    case_id=case.case_id,
                    score=scored.score,
                    reason=scored.reason,
                    passed=scored.passed,
                    response_length=scored.response_length,
                    failure_tag=case.failure_tag,
                    output_tokens=scored.output_tokens + response.output_tokens,
                    input_tokens=scored.input_tokens + response.input_tokens,
                    latency_ms=scored.latency_ms or response.latency_ms,
                    model=scored.model or response.model,
                )
            )

        passed = sum(1 for item in results if item.passed)
        total = len(results)
        average = (
            sum(item.score for item in results) / total if total else 0.0
        )
        deltas: tuple[CaseDelta, ...] = ()
        if baseline:
            deltas = tuple(
                CaseDelta(
                    case_id=item.case_id,
                    baseline_score=baseline[item.case_id],
                    candidate_score=float(item.score),
                    delta=float(item.score) - baseline[item.case_id],
                )
                for item in results
                if item.case_id in baseline
            )
        return EvalRunSummary(
            eval_set_name=eval_set.name,
            eval_set_version=eval_set.version,
            threshold=self._threshold,
            total_cases=total,
            passed_count=passed,
            pass_rate=passed / total if total else 0.0,
            average_score=average,
            total_input_tokens=total_input,
            total_output_tokens=total_output,
            total_cost_usd=float(total_cost) if self._cost is not None else None,
            results=tuple(results),
            deltas=deltas,
        )


def _safe_cost(
    calculator: CostCalculator,
    *,
    provider: str | None,
    model: str | None,
    input_tokens: int,
    output_tokens: int,
    cache_read_tokens: int = 0,
    cache_write_tokens: int = 0,
) -> Decimal:
    """Compute cost but never crash on an unpriced provider/model.

    评测跑步应因某个模型不在价格表（例如 live 的 `engine/live-agent`、
    或离线响应未填 model/provider）而整体失败；未知价格按零计费并继续。
    """
    try:
        return calculator.calculate(
            provider=provider or "unknown",
            model=model or "unknown",
            input_tokens=input_tokens,
            output_tokens=output_tokens,
            cache_read_tokens=cache_read_tokens,
            cache_write_tokens=cache_write_tokens,
        )
    except UnknownPriceError:
        return Decimal("0")


class RegressionGate:
    """Block a candidate when it regresses the pinned eval set."""

    def __init__(
        self,
        *,
        max_regressions: int = 0,
        max_average_drop: float = 0.5,
    ) -> None:
        self._max_regressions = max_regressions
        self._max_average_drop = max_average_drop

    def evaluate(
        self,
        baseline: Mapping[str, float],
        candidate: Mapping[str, float],
    ) -> RegressionDecision:
        regressed: list[CaseDelta] = []
        drops: list[float] = []
        for case_id, base in baseline.items():
            cand = candidate.get(case_id)
            if cand is None:
                continue
            delta = cand - base
            if delta < -0.001:
                regressed.append(
                    CaseDelta(
                        case_id=case_id,
                        baseline_score=base,
                        candidate_score=cand,
                        delta=delta,
                    )
                )
                drops.append(abs(delta))
        average_delta = (
            sum(
                cand - baseline[case_id]
                for case_id, cand in candidate.items()
                if case_id in baseline
            )
            / len(baseline)
            if baseline
            else 0.0
        )
        violations: list[str] = []
        if len(regressed) > self._max_regressions:
            violations.append(
                f"回退用例数 {len(regressed)} 超过上限 {self._max_regressions}"
            )
        # max_average_drop 语义为"回退用例的平均回退幅度"上限。
        avg_drop = sum(drops) / len(drops) if drops else 0.0
        if drops and avg_drop > self._max_average_drop:
            violations.append(
                f"平均回退幅度 {avg_drop:.2f} 超过 {self._max_average_drop}"
            )
        return RegressionDecision(
            passed=not violations,
            regressed_cases=tuple(regressed),
            average_delta=round(average_delta, 4),
            violations=tuple(violations),
        )


__all__ = [
    "AgentEvalRunner",
    "EvalSubject",
    "EvalSubjectError",
    "OfflineEvalSubject",
    "RegressionGate",
]
