"""Bounded LLM annotation for ambiguous deterministic evolution events.

The classifier is intentionally not imported by the deterministic engine.  Its
output can annotate an event or route it to review, but cannot alter the engine's
statistics, requirement level, scope, or publication decision.
"""

from __future__ import annotations

import asyncio
from dataclasses import dataclass
from time import perf_counter
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator

from artifex.core.reasoning import ReasoningEffort
from artifex.core.settings import LLMProfileSettings
from artifex.llm import LLMCapacityLimiter, StructuredLLMRuntime
from artifex.llm.model import build_llm_model_settings
from artifex.llm.prompts.evolution_context import (
    EVOLUTION_CONTEXT_INSTRUCTIONS,
    EVOLUTION_CONTEXT_PROMPT_VERSION,
    render_evolution_context_prompt,
)
from artifex.llm.runtime import StructuredOutputRetry


_MAX_EVIDENCE_ITEMS = 12
_MAX_EVIDENCE_TEXT = 360
_MAX_CO_SKILLS = 20
_MAX_TITLES = 12
# Context annotation is a small bounded classification problem.  Ox Alpha
# requires reasoning on its current OpenRouter route.  Its minimal tier proved
# slower than low in the live benchmark, so use low with a compact budget.
_MAX_OUTPUT_TOKENS = 1024


class EvolutionContextAssessment(BaseModel):
    model_config = ConfigDict(extra="forbid")

    context_type: Literal[
        "AI_MODEL_RND",
        "AI_APPLICATION_DEVELOPMENT",
        "AI_INFRASTRUCTURE",
        "AI_TOOL_USAGE",
        "BUSINESS_CONTEXT",
        "IRRELEVANT",
        "AMBIGUOUS",
    ]
    decision: Literal["SUPPORT", "REFUTE", "AMBIGUOUS"]
    derived_capability: Literal[
        "AI_MODEL_SERVICE_DEPLOYMENT_AND_OPERATIONS",
        "AI_INFRASTRUCTURE_TECHNICAL_CAPABILITY",
    ] | None = None
    confidence: float = Field(ge=0, le=1)
    evidence_ids: list[str] = Field(max_length=_MAX_EVIDENCE_ITEMS)
    explanation: str = Field(min_length=1, max_length=300)

    @field_validator("evidence_ids")
    @classmethod
    def _unique_evidence_ids(cls, value: list[str]) -> list[str]:
        if len(value) != len(set(value)):
            raise ValueError("evidence_ids 不得重复")
        return value


@dataclass(frozen=True, slots=True)
class ContextEvidence:
    evidence_id: str
    text: str


@dataclass(frozen=True, slots=True)
class EvolutionContextEvent:
    role_id: str
    role_name: str
    skill_id: str
    skill_name: str
    top_job_titles: tuple[str, ...]
    top_co_skills: tuple[str, ...]
    evidence: tuple[ContextEvidence, ...]
    role_mix_effect: float
    within_role_effect: float
    proposed_capability: Literal[
        "AI_MODEL_SERVICE_DEPLOYMENT_AND_OPERATIONS",
        "AI_INFRASTRUCTURE_TECHNICAL_CAPABILITY",
    ] | None


@dataclass(frozen=True, slots=True)
class EvolutionContextClassification:
    assessment: EvolutionContextAssessment
    model_name: str
    prompt_version: str
    requests: int
    input_tokens: int
    output_tokens: int
    latency_ms: float


class EvolutionContextClassifier:
    """Classify one aggregated event after deterministic rules request help."""

    def __init__(
        self,
        runtime: StructuredLLMRuntime,
        profile: LLMProfileSettings,
        capacity_limiter: LLMCapacityLimiter | None = None,
    ) -> None:
        self._runtime = runtime
        self._semaphore = (
            capacity_limiter.semaphore if capacity_limiter is not None else None
        )
        self._timeout_seconds = profile.timeout_seconds * max(
            profile.max_retries + 1,
            1,
        )
        self._model_settings = build_llm_model_settings(
            profile,
            temperature=0,
            reasoning_effort=ReasoningEffort.LOW,
        )
        self._model_settings["max_tokens"] = _MAX_OUTPUT_TOKENS

    async def classify(
        self,
        event: EvolutionContextEvent,
    ) -> EvolutionContextClassification:
        evidence = tuple(event.evidence[:_MAX_EVIDENCE_ITEMS])
        allowed_evidence_ids = {item.evidence_id for item in evidence}
        prompt = render_evolution_context_prompt(
            {
                "role_id": event.role_id,
                "role_name": _bounded(event.role_name, 200),
                "skill_id": event.skill_id,
                "skill_name": _bounded(event.skill_name, 160),
                "top_job_titles": [
                    _bounded(item, 200) for item in event.top_job_titles[:_MAX_TITLES]
                ],
                "top_co_skills": [
                    _bounded(item, 160) for item in event.top_co_skills[:_MAX_CO_SKILLS]
                ],
                "representative_evidence": [
                    {
                        "evidence_id": item.evidence_id,
                        "text": _bounded(item.text, _MAX_EVIDENCE_TEXT),
                    }
                    for item in evidence
                ],
                "role_mix_effect": round(event.role_mix_effect, 6),
                "within_role_effect": round(event.within_role_effect, 6),
                "proposed_capability": event.proposed_capability,
            }
        )

        def validate(
            output: EvolutionContextAssessment,
        ) -> EvolutionContextAssessment:
            unknown = set(output.evidence_ids) - allowed_evidence_ids
            if unknown:
                raise StructuredOutputRetry(
                    f"evidence_ids 引用了输入中不存在的值: {sorted(unknown)!r}"
                )
            if output.decision == "SUPPORT" and not output.evidence_ids:
                raise StructuredOutputRetry("SUPPORT 必须引用至少一条输入 Evidence")
            if (
                output.decision == "SUPPORT"
                and event.proposed_capability is not None
                and output.derived_capability is None
            ):
                output = output.model_copy(
                    update={"derived_capability": event.proposed_capability}
                )
            if output.decision != "SUPPORT" and output.derived_capability is not None:
                raise StructuredOutputRetry(
                    "只有 SUPPORT 可以返回 derived_capability"
                )
            if (
                output.derived_capability is not None
                and output.derived_capability != event.proposed_capability
            ):
                raise StructuredOutputRetry(
                    "不得创造或替换 proposed_capability"
                )
            if output.context_type == "AMBIGUOUS" and output.decision == "SUPPORT":
                raise StructuredOutputRetry("AMBIGUOUS 语境不得返回 SUPPORT")
            return output

        started_at = perf_counter()

        async def invoke():
            async with asyncio.timeout(self._timeout_seconds):
                return await self._runtime.run(
                    output_type=EvolutionContextAssessment,
                    instructions=EVOLUTION_CONTEXT_INSTRUCTIONS,
                    prompt=prompt,
                    output_validator=validate,
                    retries=1,
                    model_settings=self._model_settings,
                )

        if self._semaphore is None:
            result = await invoke()
        else:
            async with self._semaphore:
                result = await invoke()
        return EvolutionContextClassification(
            assessment=result.output,
            model_name=result.model_name,
            prompt_version=EVOLUTION_CONTEXT_PROMPT_VERSION,
            requests=result.usage.requests,
            input_tokens=result.usage.input_tokens,
            output_tokens=result.usage.output_tokens,
            latency_ms=round((perf_counter() - started_at) * 1000, 3),
        )


def _bounded(value: str, limit: int) -> str:
    return " ".join(value.split())[:limit]


__all__ = [
    "ContextEvidence",
    "EvolutionContextAssessment",
    "EvolutionContextClassification",
    "EvolutionContextClassifier",
    "EvolutionContextEvent",
]
