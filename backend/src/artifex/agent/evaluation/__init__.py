"""Agent evaluation plane: eval sets, LLM-as-a-judge, regression gating."""

from artifex.agent.evaluation.dataset import AgentEvalSet, EvalSetError
from artifex.agent.evaluation.judge import JUDGE_STRATEGY_VERSION, AgentJudge
from artifex.agent.evaluation.live import (
    LiveAgentEvalSubject,
    LiveEngineRunner,
    build_authorization,
    build_run_request,
    engine_runner,
)
from artifex.agent.evaluation.regression import (
    AgentEvalRunner,
    EvalSubject,
    EvalSubjectError,
    OfflineEvalSubject,
    RegressionGate,
)
from artifex.agent.evaluation.report import render_eval_report
from artifex.agent.evaluation.schema import (
    AGENT_EVAL_SCHEMA_VERSION,
    AgentEvalCase,
    CaseDelta,
    EvalCaseResult,
    EvalResponse,
    EvalRunSummary,
    EvalSetManifest,
    JudgeScoreResult,
    PairwiseJudgeOutput,
    PairwiseResult,
    PointwiseJudgeOutput,
    RegressionDecision,
)

__all__ = [
    "AGENT_EVAL_SCHEMA_VERSION",
    "AgentEvalCase",
    "AgentEvalRunner",
    "AgentEvalSet",
    "AgentJudge",
    "CaseDelta",
    "EvalCaseResult",
    "EvalResponse",
    "EvalRunSummary",
    "EvalSetError",
    "EvalSetManifest",
    "EvalSubject",
    "EvalSubjectError",
    "JUDGE_STRATEGY_VERSION",
    "JudgeScoreResult",
    "LiveAgentEvalSubject",
    "LiveEngineRunner",
    "OfflineEvalSubject",
    "PairwiseJudgeOutput",
    "PairwiseResult",
    "PointwiseJudgeOutput",
    "RegressionDecision",
    "RegressionGate",
    "build_authorization",
    "build_run_request",
    "engine_runner",
    "render_eval_report",
]
