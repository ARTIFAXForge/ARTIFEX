"""Strict schemas for the Agent evaluation plane.

An evaluation set is versioned and append-only: production failures are added
back as ``AgentEvalCase`` rows (失败样本回流) and the manifest version is
bumped, so regressions are always measured against a pinned set.
"""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Annotated, Any, Literal

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    JsonValue,
    StringConstraints,
    field_validator,
)


AGENT_EVAL_SCHEMA_VERSION = "artifex-agent-eval/1.0"
EVAL_MANIFEST_VERSION = "artifex-agent-eval-manifest/1.0"

NonEmptyString = Annotated[
    str,
    StringConstraints(strip_whitespace=True, min_length=1),
]
Identifier = Annotated[
    str,
    StringConstraints(
        strip_whitespace=True,
        min_length=1,
        pattern=r"^[A-Za-z0-9][A-Za-z0-9_.:-]*$",
    ),
]


class _StrictModel(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class AgentEvalCase(_StrictModel):
    """One evaluable Agent task with the expected behavior and failure tag."""

    schema_version: Literal["artifex-agent-eval/1.0"] = AGENT_EVAL_SCHEMA_VERSION
    case_id: Identifier
    task: NonEmptyString
    context: dict[str, JsonValue] = Field(default_factory=dict)
    expected_behavior: NonEmptyString
    golden: str | None = None
    failure_tag: str | None = None
    tags: tuple[str, ...] = ()
    created_at: datetime

    @field_validator("tags")
    @classmethod
    def normalize_tags(cls, values: tuple[str, ...]) -> tuple[str, ...]:
        cleaned = tuple(tag.strip() for tag in values if tag and tag.strip())
        if len(cleaned) != len(set(cleaned)):
            raise ValueError("tags 必须唯一")
        return cleaned


class EvalResponse(_StrictModel):
    """A subject's answer to one eval case, with usage attribution."""

    output: str
    input_tokens: int = Field(default=0, ge=0)
    output_tokens: int = Field(default=0, ge=0)
    cache_read_tokens: int = Field(default=0, ge=0)
    cache_write_tokens: int = Field(default=0, ge=0)
    model: str | None = None
    provider: str | None = None
    latency_ms: int | None = Field(default=None, ge=0)
    metadata: dict[str, Any] = Field(default_factory=dict)


class PointwiseJudgeOutput(_StrictModel):
    """Reason-first structured judge output for a single response."""

    reason: NonEmptyString
    score: int = Field(ge=1, le=5)


class PairwiseJudgeOutput(_StrictModel):
    """Judge verdict for a candidate pair; order is the prompt's presented order."""

    reason: NonEmptyString
    verdict: Literal["A", "B", "TIE"]


class JudgeScoreResult(_StrictModel):
    case_id: Identifier
    score: int = Field(ge=1, le=5)
    reason: NonEmptyString
    passed: bool
    response_length: int = Field(ge=0)
    input_tokens: int = Field(default=0, ge=0)
    output_tokens: int = Field(default=0, ge=0)
    latency_ms: int | None = Field(default=None, ge=0)
    model: str | None = None


class PairwiseResult(_StrictModel):
    case_id: Identifier
    verdict: Literal["A", "B", "TIE"]
    consistent: bool
    reasons: tuple[str, str]
    input_tokens: int = Field(default=0, ge=0)
    output_tokens: int = Field(default=0, ge=0)


class CaseDelta(_StrictModel):
    case_id: Identifier
    baseline_score: float
    candidate_score: float
    delta: float


class EvalCaseResult(_StrictModel):
    case_id: Identifier
    score: int = Field(ge=1, le=5)
    reason: NonEmptyString
    passed: bool
    response_length: int = Field(ge=0)
    failure_tag: str | None = None
    output_tokens: int = Field(default=0, ge=0)
    input_tokens: int = Field(default=0, ge=0)
    latency_ms: int | None = Field(default=None, ge=0)
    model: str | None = None


class EvalRunSummary(_StrictModel):
    eval_set_name: Identifier
    eval_set_version: str
    threshold: int = Field(ge=1, le=5)
    total_cases: int = Field(ge=0)
    passed_count: int = Field(ge=0)
    pass_rate: float = Field(ge=0, le=1)
    # 空评测集时 average_score 为 0.0（无数据哨兵），故下限为 0
    average_score: float = Field(ge=0, le=5)
    total_input_tokens: int = Field(ge=0)
    total_output_tokens: int = Field(ge=0)
    total_cost_usd: float | None = None
    results: tuple[EvalCaseResult, ...] = ()
    deltas: tuple[CaseDelta, ...] = ()

    def to_dict(self) -> dict[str, object]:
        return {
            "eval_set_name": self.eval_set_name,
            "eval_set_version": self.eval_set_version,
            "threshold": self.threshold,
            "total_cases": self.total_cases,
            "passed_count": self.passed_count,
            "pass_rate": round(self.pass_rate, 4),
            "average_score": round(self.average_score, 4),
            "total_input_tokens": self.total_input_tokens,
            "total_output_tokens": self.total_output_tokens,
            "total_cost_usd": self.total_cost_usd,
            "results": [result.model_dump() for result in self.results],
            "deltas": [delta.model_dump() for delta in self.deltas],
        }


class RegressionDecision(_StrictModel):
    passed: bool
    regressed_cases: tuple[CaseDelta, ...] = ()
    average_delta: float
    violations: tuple[str, ...] = ()


class EvalSetManifest(_StrictModel):
    schema_version: Literal["artifex-agent-eval-manifest/1.0"] = EVAL_MANIFEST_VERSION
    name: Identifier
    version: str
    case_count: int = Field(ge=0)
    created_at: datetime
    updated_at: datetime
    source: str | None = None


def utc_now() -> datetime:
    return datetime.now(UTC)


__all__ = [
    "AGENT_EVAL_SCHEMA_VERSION",
    "AgentEvalCase",
    "CaseDelta",
    "EvalCaseResult",
    "EvalResponse",
    "EvalRunSummary",
    "EvalSetManifest",
    "JudgeScoreResult",
    "PairwiseJudgeOutput",
    "PairwiseResult",
    "PointwiseJudgeOutput",
    "RegressionDecision",
    "utc_now",
]
