"""Bounded LLM veto layer for high-value ecosystem role impacts.

The deterministic engine owns topic extraction, role retrieval, stable
capability mapping, lifecycle, and publication thresholds.  This optional
reviewer receives only already-publishable candidates and can preserve or veto
them; it cannot promote an observation-only candidate or invent evidence.
"""

from __future__ import annotations

import asyncio
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, replace
from hashlib import sha256
from time import perf_counter
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator

from artifex.core.settings import LLMProfileSettings
from artifex.evolution.capability_schema import CapabilityProfileAnalysis
from artifex.llm import LLMCapacityLimiter, StructuredLLMRuntime
from artifex.llm.model import build_llm_model_settings
from artifex.llm.prompts.ecosystem_impact import (
    ECOSYSTEM_IMPACT_INSTRUCTIONS,
    ECOSYSTEM_IMPACT_PROMPT_VERSION,
    render_ecosystem_impact_prompt,
)
from artifex.llm.runtime import StructuredOutputRetry
from artifex.storage.postgres.ecosystem_trends import EcosystemTrendRepository


_PURPOSE = "role_capability_impact_review"
_MAX_CANDIDATES = 12
_MAX_EVIDENCE = 30
_MAX_JD_EVIDENCE = 12
_MAX_TEXT = 420
_MAX_JD_TEXT = 700
_MAX_OUTPUT_TOKENS = 2048


class EcosystemImpactDecision(BaseModel):
    model_config = ConfigDict(extra="forbid")

    candidate_id: str = Field(min_length=1, max_length=200)
    decision: Literal["SUPPORT", "REFUTE", "AMBIGUOUS"]
    confidence: float = Field(ge=0, le=1)
    evidence_ids: list[str] = Field(max_length=8)
    explanation: str = Field(min_length=1, max_length=300)

    @field_validator("evidence_ids")
    @classmethod
    def _unique_evidence_ids(cls, value: list[str]) -> list[str]:
        if len(value) != len(set(value)):
            raise ValueError("evidence_ids 不得重复")
        return value


class EcosystemImpactReviewOutput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    decisions: list[EcosystemImpactDecision] = Field(
        min_length=1,
        max_length=_MAX_CANDIDATES,
    )


@dataclass(frozen=True, slots=True)
class EcosystemImpactReviewMetrics:
    requests: int = 0
    input_tokens: int = 0
    output_tokens: int = 0
    cache_hits: int = 0
    latency_ms: float = 0.0


@dataclass(frozen=True, slots=True)
class EcosystemImpactReviewResult:
    analysis: CapabilityProfileAnalysis
    metrics: EcosystemImpactReviewMetrics


class EcosystemImpactReviewer:
    """Review one role batch while enforcing candidate/evidence identity."""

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
            reasoning_effort=profile.reasoning_effort,
        )
        self._model_settings["max_tokens"] = min(
            profile.max_output_tokens or _MAX_OUTPUT_TOKENS,
            _MAX_OUTPUT_TOKENS,
        )

    async def review(
        self,
        analysis: CapabilityProfileAnalysis,
        *,
        repository: EcosystemTrendRepository,
        release_before_model: Callable[[], Awaitable[None]] | None = None,
    ) -> EcosystemImpactReviewResult:
        candidates = tuple(
            item
            for item in analysis.items
            if item.publishable and item.ecosystem_signal is not None
        )[:_MAX_CANDIDATES]
        if not candidates:
            return EcosystemImpactReviewResult(
                analysis=analysis,
                metrics=EcosystemImpactReviewMetrics(),
            )

        evidence_ids = tuple(
            dict.fromkeys(
                evidence_id
                for item in candidates
                for evidence_id in item.evidence_ids
                if evidence_id.startswith("eco_ev_")
            )
        )[:_MAX_EVIDENCE]
        evidence = await repository.get_evidence_batch(evidence_ids)
        evidence_by_id = {item.evidence_id: item for item in evidence}
        jd_evidence_ids = tuple(
            dict.fromkeys(
                str(evidence_id)
                for item in candidates
                for evidence_id in (item.jd_confirmation or {}).get("evidence_ids", [])
                if str(evidence_id).startswith("ev_")
            )
        )[:_MAX_JD_EVIDENCE]
        jd_evidence = (
            await repository.get_job_evidence_batch(jd_evidence_ids)
            if jd_evidence_ids
            else {}
        )
        allowed_by_candidate = {
            item.item_id: frozenset(
                value for value in item.evidence_ids if value in evidence_by_id
            )
            for item in candidates
        }
        package = {
            "role": {
                "role_id": analysis.role_id,
                "role_name": _bounded(analysis.role_name, 200),
            },
            "candidates": [
                {
                    "candidate_id": item.item_id,
                    "capability_name": _bounded(item.name, 160),
                    "topic_id": str((item.ecosystem_signal or {}).get("topic_id", "")),
                    "lifecycle_state": item.trend_state,
                    "change_type": item.change_type,
                    "role_relation": item.role_relation,
                    "usage_scenario": _bounded(item.usage_scenario or "", 280),
                    "responsibility": _bounded(item.responsibility or "", 280),
                    "allowed_evidence_ids": sorted(allowed_by_candidate[item.item_id]),
                    "jd_confirmation": {
                        "score": float((item.jd_confirmation or {}).get("score", 0)),
                        "posting_count": int(
                            (item.jd_confirmation or {}).get("posting_count", 0)
                        ),
                        "evidence": [
                            {
                                "evidence_id": evidence_id,
                                "text": _bounded(
                                    jd_evidence[evidence_id],
                                    _MAX_JD_TEXT,
                                ),
                            }
                            for evidence_id in (item.jd_confirmation or {}).get(
                                "evidence_ids", []
                            )
                            if evidence_id in jd_evidence
                        ],
                    },
                }
                for item in candidates
            ],
            "evidence": [
                {
                    "evidence_id": item.evidence_id,
                    "source_type": item.source_type,
                    "title": _bounded(item.title, 240),
                    "raw_text": _bounded(item.raw_text, _MAX_TEXT),
                }
                for item in evidence
            ],
        }
        prompt = render_ecosystem_impact_prompt(package)
        input_digest = sha256(prompt.encode()).hexdigest()
        cached = await repository.get_semantic_cache(
            purpose=_PURPOSE,
            input_digest=input_digest,
            prompt_version=ECOSYSTEM_IMPACT_PROMPT_VERSION,
            model_name=self._runtime.model_name,
        )
        if cached is not None:
            output = EcosystemImpactReviewOutput.model_validate(cached)
            output = _validate_output(output, allowed_by_candidate)
            return EcosystemImpactReviewResult(
                analysis=_apply_output(
                    analysis,
                    output,
                    model_name=self._runtime.model_name,
                ),
                metrics=EcosystemImpactReviewMetrics(cache_hits=1),
            )

        if release_before_model is not None:
            await release_before_model()
        started_at = perf_counter()

        def validate(
            output: EcosystemImpactReviewOutput,
        ) -> EcosystemImpactReviewOutput:
            return _validate_output(output, allowed_by_candidate)

        async def invoke():
            async with asyncio.timeout(self._timeout_seconds):
                return await self._runtime.run(
                    output_type=EcosystemImpactReviewOutput,
                    instructions=ECOSYSTEM_IMPACT_INSTRUCTIONS,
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
        latency_ms = (perf_counter() - started_at) * 1000
        cache_key = sha256(
            f"{_PURPOSE}\x1f{input_digest}\x1f{ECOSYSTEM_IMPACT_PROMPT_VERSION}"
            f"\x1f{result.model_name}".encode()
        ).hexdigest()
        await repository.put_semantic_cache(
            cache_key=cache_key,
            purpose=_PURPOSE,
            input_digest=input_digest,
            prompt_version=ECOSYSTEM_IMPACT_PROMPT_VERSION,
            model_name=result.model_name,
            result_payload=result.output.model_dump(mode="json"),
            input_tokens=result.usage.input_tokens,
            output_tokens=result.usage.output_tokens,
            latency_ms=round(latency_ms),
        )
        return EcosystemImpactReviewResult(
            analysis=_apply_output(
                analysis,
                result.output,
                model_name=result.model_name,
            ),
            metrics=EcosystemImpactReviewMetrics(
                requests=result.usage.requests,
                input_tokens=result.usage.input_tokens,
                output_tokens=result.usage.output_tokens,
                latency_ms=round(latency_ms, 3),
            ),
        )


def _validate_output(
    output: EcosystemImpactReviewOutput,
    allowed_by_candidate: dict[str, frozenset[str]],
) -> EcosystemImpactReviewOutput:
    expected = set(allowed_by_candidate)
    observed = [item.candidate_id for item in output.decisions]
    if len(observed) != len(set(observed)) or set(observed) != expected:
        raise StructuredOutputRetry("decisions 必须逐一且仅一次覆盖输入 candidate_id")
    for item in output.decisions:
        unknown = set(item.evidence_ids) - allowed_by_candidate[item.candidate_id]
        if unknown:
            raise StructuredOutputRetry(
                f"candidate {item.candidate_id!r} 引用了不属于输入的 evidence_id"
            )
        if item.decision == "SUPPORT" and not item.evidence_ids:
            raise StructuredOutputRetry("SUPPORT 必须引用至少一条候选证据")
    return output


def _apply_output(
    analysis: CapabilityProfileAnalysis,
    output: EcosystemImpactReviewOutput,
    *,
    model_name: str,
) -> CapabilityProfileAnalysis:
    by_id = {item.candidate_id: item for item in output.decisions}
    items = []
    for item in analysis.items:
        decision = by_id.get(item.item_id)
        if decision is None:
            items.append(item)
            continue
        supported = decision.decision == "SUPPORT"
        signal = dict(item.ecosystem_signal or {})
        signal["semantic_review"] = {
            "decision": decision.decision,
            "confidence": decision.confidence,
            "evidence_ids": list(decision.evidence_ids),
            "explanation": decision.explanation,
            "prompt_version": ECOSYSTEM_IMPACT_PROMPT_VERSION,
            "model_name": model_name,
            "authority": "veto_only",
        }
        items.append(
            replace(
                item,
                publishable=item.publishable and supported,
                reason_codes=tuple(
                    dict.fromkeys(
                        (
                            *item.reason_codes,
                            f"llm_semantic_{decision.decision.lower()}",
                        )
                    )
                ),
                ecosystem_signal=signal,
            )
        )
    ecosystem_ready = any(
        item.publishable and item.ecosystem_signal is not None for item in items
    )
    diagnostics = replace(
        analysis.diagnostics,
        ready=bool(analysis.diagnostics.jd_ready or ecosystem_ready),
        ecosystem_ready=ecosystem_ready,
    )
    return replace(analysis, diagnostics=diagnostics, items=tuple(items))


def _bounded(value: str, limit: int) -> str:
    return " ".join(value.split())[:limit]


__all__ = [
    "EcosystemImpactDecision",
    "EcosystemImpactReviewMetrics",
    "EcosystemImpactReviewOutput",
    "EcosystemImpactReviewResult",
    "EcosystemImpactReviewer",
]
