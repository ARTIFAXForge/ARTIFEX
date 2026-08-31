"""LLM-as-a-judge with MT-Bench style bias mitigation.

Mitigations applied (each is covered by a unit test):

- **位置偏差**：pairwise 对每个候选对交换顺序评两次，只有两次结论一致才
  计胜负，不一致记 ``TIE``（MT-Bench / JudgeBench 协议）。
- **冗长偏差**：提示词显式声明"不得因回答长度、风格或措辞加分"；评测报告
  同时记录每条输出的长度，供人工核对长度差异是否影响分数。
- **理由先于分数**：结构化输出先给出逐条核对理由，再给出分数（reason-first
  CoT），防止"理由与分数矛盾"。
- **参考答案引导**：当评测用例提供 ``golden`` 时，提示词要求先对照参考答案
  判断事实正确性，再评价对 ``expected_behavior`` 的满足程度。
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from artifex.agent.evaluation.schema import (
    AgentEvalCase,
    EvalResponse,
    JudgeScoreResult,
    PairwiseJudgeOutput,
    PairwiseResult,
    PointwiseJudgeOutput,
)
from artifex.llm import (
    LLMUsageAccumulator,
    StructuredLLMRuntime,
)

JUDGE_STRATEGY_VERSION = "agent-judge/1.0"

_POINTWISE_INSTRUCTIONS = (
    "你是一名严谨的招聘领域智能体评测官。请只依据以下判据评分：\n"
    "1. 回答是否事实正确（若提供参考答案，先对照参考答案核对）；\n"
    "2. 回答是否满足 expected_behavior 的全部要点；\n"
    "3. 是否包含无证据的断言或幻觉。\n"
    "禁止因回答长度、风格、措辞或展示顺序而加分或扣分。\n"
    "输出格式：先给出逐条核对的理由，再给出 1-5 分的整数评分（1=完全错误，"
    "5=完全满足且事实正确）。只输出 JSON。"
)

_PAIRWISE_INSTRUCTIONS = (
    "你是一名严谨的招聘领域智能体评测官。请对两个候选回答（A 和 B）做相对比较，"
    "判断哪个更好地满足了 expected_behavior 且事实正确。\n"
    "禁止因回答长度、风格、措辞或展示顺序而偏好某一方；若两者质量相当或无法"
    "区分，判 TIE。\n"
    "输出格式：先给出理由，再输出结论 [[A]]、[[B]] 或 [[TIE]]。只输出 JSON。"
)


class AgentJudge:
    """Structured LLM judge bound to the project's model runtime."""

    def __init__(
        self,
        runtime: StructuredLLMRuntime,
        *,
        threshold: int = 4,
        retries: int | None = None,
        model_settings: Mapping[str, Any] | None = None,
    ) -> None:
        if not 1 <= threshold <= 5:
            raise ValueError("threshold 必须在 1..5")
        self._runtime = runtime
        self.threshold = threshold
        self._retries = retries
        self._model_settings = dict(model_settings or {})
        self.strategy_version = JUDGE_STRATEGY_VERSION
        self.model_name = runtime.model_name

    async def score(
        self,
        case: AgentEvalCase,
        response: EvalResponse,
    ) -> JudgeScoreResult:
        usage = LLMUsageAccumulator()
        prompt = _pointwise_prompt(case, response)
        result = await self._runtime.run(
            output_type=PointwiseJudgeOutput,
            instructions=_POINTWISE_INSTRUCTIONS,
            prompt=prompt,
            retries=self._retries,
            model_settings=self._model_settings,
            usage=usage,
        )
        output = result.output
        return JudgeScoreResult(
            case_id=case.case_id,
            score=output.score,
            reason=output.reason,
            passed=output.score >= self.threshold,
            response_length=len(response.output),
            input_tokens=usage.input_tokens,
            output_tokens=usage.output_tokens,
            latency_ms=None,
            model=self.model_name,
        )

    async def compare(
        self,
        case: AgentEvalCase,
        response_a: EvalResponse,
        response_b: EvalResponse,
    ) -> PairwiseResult:
        usage = LLMUsageAccumulator()
        first = await self._run_pair(case, response_a, response_b, usage)
        second = await self._run_pair(case, response_b, response_a, usage)
        verdict = _combine_pairwise(first, second)
        return PairwiseResult(
            case_id=case.case_id,
            verdict=verdict,
            consistent=verdict != "TIE" or (first.verdict == second.verdict == "TIE"),
            reasons=(first.reason, second.reason),
            input_tokens=usage.input_tokens,
            output_tokens=usage.output_tokens,
        )

    async def _run_pair(
        self,
        case: AgentEvalCase,
        shown_first: EvalResponse,
        shown_second: EvalResponse,
        usage: LLMUsageAccumulator,
    ) -> PairwiseJudgeOutput:
        prompt = _pairwise_prompt(case, shown_first, shown_second)
        result = await self._runtime.run(
            output_type=PairwiseJudgeOutput,
            instructions=_PAIRWISE_INSTRUCTIONS,
            prompt=prompt,
            retries=self._retries,
            model_settings=self._model_settings,
            usage=usage,
        )
        return result.output


def _combine_pairwise(
    first: PairwiseJudgeOutput,
    second: PairwiseJudgeOutput,
) -> str:
    """Only consistent preference counts; inconsistent pairs become TIE."""
    mapping = {"A": "A", "B": "B", "TIE": "TIE"}

    def flip(verdict: str) -> str:
        if verdict == "A":
            return "B"
        if verdict == "B":
            return "A"
        return "TIE"

    if first.verdict == "TIE" and second.verdict == "TIE":
        return "TIE"
    if mapping[first.verdict] == flip(mapping[second.verdict]):
        return mapping[first.verdict]
    return "TIE"


def _pointwise_prompt(case: AgentEvalCase, response: EvalResponse) -> str:
    parts = [
        "## 任务",
        case.task,
        "## 期望行为",
        case.expected_behavior,
    ]
    if case.context:
        parts += ["## 可用上下文", _render_context(case.context)]
    if case.golden:
        parts += ["## 参考答案", case.golden]
    parts += ["## 待评分回答", response.output]
    return "\n\n".join(parts)


def _pairwise_prompt(
    case: AgentEvalCase,
    shown_first: EvalResponse,
    shown_second: EvalResponse,
) -> str:
    parts = [
        "## 任务",
        case.task,
        "## 期望行为",
        case.expected_behavior,
    ]
    if case.context:
        parts += ["## 可用上下文", _render_context(case.context)]
    if case.golden:
        parts += ["## 参考答案", case.golden]
    parts += ["## 候选回答 A", shown_first.output, "## 候选回答 B", shown_second.output]
    return "\n\n".join(parts)


def _render_context(context: Mapping[str, Any]) -> str:
    return "\n".join(f"- {key}: {value}" for key, value in context.items())


__all__ = [
    "JUDGE_STRATEGY_VERSION",
    "AgentJudge",
]
