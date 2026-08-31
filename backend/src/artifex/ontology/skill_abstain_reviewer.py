"""Bounded LLM review for deterministic skill-resolution ABSTAIN pairs."""

from __future__ import annotations

import asyncio
from collections import Counter
from collections.abc import Mapping, Sequence
from copy import deepcopy
from dataclasses import dataclass, replace
from decimal import Decimal, ROUND_HALF_UP
from functools import partial
from hashlib import sha256
import json
from typing import Literal

from loguru import logger
from pydantic import BaseModel, ConfigDict, Field

from artifex.core.settings import Settings
from artifex.llm import (
    GRAPH_VERSION,
    RUNTIME_VERSION,
    LLMCapacityLimiter,
    LLMUsageAccumulator,
    StructuredLLMRuntime,
    StructuredOutputRetry,
    build_llm_model_settings,
    llm_request_max_output_tokens,
)
from artifex.llm.prompts import (
    SKILL_PAIR_REVIEW_INSTRUCTIONS,
    SKILL_PAIR_REVIEW_PROMPT_VERSION,
    render_skill_pair_review_prompt,
)
from artifex.ontology.skill_resolver import (
    PairDecision,
    SKILL_PAIR_REVIEW_STRATEGY_VERSION,
    SkillPairReview,
    SkillProfile,
    SkillRelation,
    SkillResolutionPlan,
    is_llm_review_eligible,
    skill_pair_review_fingerprint,
)


ReasonCode = Literal[
    "same_entity_alias",
    "acronym_expansion",
    "vendor_alias",
    "scope_specialization",
    "composite_vs_atomic",
    "version_variant",
    "different_entity",
    "insufficient_context",
]
_EXACT_REASON_CODES = frozenset(
    {"same_entity_alias", "acronym_expansion", "vendor_alias"}
)
_PERSISTED_CONFIDENCE_QUANTUM = Decimal("0.0001")


class _LLMSkillPairReview(BaseModel):
    model_config = ConfigDict(extra="forbid")

    pair_id: str = Field(min_length=1, max_length=32)
    relation: SkillRelation
    confidence: float = Field(ge=0, le=1)
    reason_code: ReasonCode
    rationale: str = Field(min_length=1, max_length=240)


class _LLMSkillPairReviewBatch(BaseModel):
    model_config = ConfigDict(extra="forbid")

    reviews: list[_LLMSkillPairReview]


@dataclass(frozen=True, slots=True)
class SkillAbstainReviewOutcome:
    reviews: tuple[SkillPairReview, ...]
    eligible_pair_count: int
    batch_count: int
    failed_batch_count: int
    llm_calls: int
    input_tokens: int
    output_tokens: int
    selected_pair_count: int = 0
    budget_skipped_pair_count: int = 0
    cached_pair_count: int = 0


@dataclass(frozen=True, slots=True)
class _ReviewCandidate:
    pair_id: str
    left: SkillProfile
    right: SkillProfile
    decision: PairDecision
    payload: dict[str, object]


@dataclass(frozen=True, slots=True)
class _CandidateSelection:
    candidates: tuple[_ReviewCandidate, ...]
    eligible_pair_count: int
    cached_pair_count: int
    budget_skipped_pair_count: int


@dataclass(frozen=True, slots=True)
class _BatchResult:
    reviews: tuple[SkillPairReview, ...]
    failed: bool
    llm_calls: int
    input_tokens: int
    output_tokens: int


class SkillAbstainReviewer:
    """Use the configured env LLM on a hard-bounded subset of ABSTAIN pairs."""

    def __init__(
        self,
        runtime: StructuredLLMRuntime,
        settings: Settings,
        capacity_limiter: LLMCapacityLimiter | None = None,
    ) -> None:
        llm_config = settings.llm_profile("skill_pair_review")
        self.model_name = runtime.model_name
        self.prompt_version = SKILL_PAIR_REVIEW_PROMPT_VERSION
        self.enabled = settings.skill_resolution_llm_enabled
        self._max_pairs = settings.skill_resolution_llm_max_pairs
        self._batch_size = settings.skill_resolution_llm_batch_size
        self._exact_threshold = settings.skill_resolution_llm_exact_threshold
        self._contexts_per_skill = settings.skill_resolution_llm_contexts_per_skill
        self._max_prompt_chars = settings.skill_resolution_llm_max_prompt_chars
        self.policy_fingerprint = _policy_fingerprint(
            model_name=llm_config.model,
            runtime_model_name=runtime.model_name,
            runtime_provider=runtime.provider,
            base_url=llm_config.base_url,
            prompt_version=self.prompt_version,
            exact_threshold=self._exact_threshold,
            thinking_enabled=llm_config.thinking_enabled,
            reasoning_effort=llm_config.reasoning_effort,
            batch_size=self._batch_size,
            contexts_per_skill=self._contexts_per_skill,
            max_prompt_chars=self._max_prompt_chars,
            max_output_tokens=settings.skill_resolution_llm_max_output_tokens,
            output_strategy=runtime.output_strategy,
            runtime_version=RUNTIME_VERSION,
            graph_version=GRAPH_VERSION,
        )
        self.concurrency = min(
            settings.skill_resolution_llm_concurrency,
            settings.llm_concurrency,
        )
        self._local_semaphore = asyncio.Semaphore(self.concurrency)
        self._capacity_limiter = capacity_limiter or LLMCapacityLimiter(
            settings.llm_concurrency
        )
        self._run_timeout_seconds = llm_config.timeout_seconds * max(
            llm_config.max_retries + 1,
            1,
        )
        self._runtime = runtime
        self._retries = llm_config.max_retries
        self._model_settings = build_llm_model_settings(llm_config)
        self._model_settings["max_tokens"] = llm_request_max_output_tokens(
            llm_config,
            settings.skill_resolution_llm_max_output_tokens,
        )

    async def review(
        self,
        profiles: Sequence[SkillProfile],
        plan: SkillResolutionPlan,
        cached_reviews: Sequence[SkillPairReview] = (),
    ) -> SkillAbstainReviewOutcome:
        eligible = self._eligible_decisions(plan)
        if not self.enabled:
            return SkillAbstainReviewOutcome(
                reviews=(),
                eligible_pair_count=len(eligible),
                batch_count=0,
                failed_batch_count=0,
                llm_calls=0,
                input_tokens=0,
                output_tokens=0,
                selected_pair_count=0,
                budget_skipped_pair_count=0,
                cached_pair_count=0,
            )

        selection = self._select_candidate_set(
            profiles,
            eligible,
            cached_reviews,
        )
        candidates = selection.candidates
        selected_pair_count = len(candidates)
        if not candidates:
            return SkillAbstainReviewOutcome(
                reviews=(),
                eligible_pair_count=selection.eligible_pair_count,
                batch_count=0,
                failed_batch_count=0,
                llm_calls=0,
                input_tokens=0,
                output_tokens=0,
                selected_pair_count=0,
                budget_skipped_pair_count=selection.budget_skipped_pair_count,
                cached_pair_count=selection.cached_pair_count,
            )

        batches = self._build_batches(candidates)
        results = await asyncio.gather(
            *(self._review_batch(batch) for batch in batches)
        )
        reviews = tuple(
            sorted(
                (review for result in results for review in result.reviews),
                key=lambda review: (
                    review.left_skill_id,
                    review.right_skill_id,
                ),
            )
        )
        return SkillAbstainReviewOutcome(
            reviews=reviews,
            eligible_pair_count=selection.eligible_pair_count,
            batch_count=len(batches),
            failed_batch_count=sum(result.failed for result in results),
            llm_calls=sum(result.llm_calls for result in results),
            input_tokens=sum(result.input_tokens for result in results),
            output_tokens=sum(result.output_tokens for result in results),
            selected_pair_count=selected_pair_count,
            budget_skipped_pair_count=selection.budget_skipped_pair_count,
            cached_pair_count=selection.cached_pair_count,
        )

    def _select_candidates(
        self,
        profiles: Sequence[SkillProfile],
        plan: SkillResolutionPlan,
        cached_reviews: Sequence[SkillPairReview] = (),
    ) -> tuple[_ReviewCandidate, ...]:
        return self._select_candidate_set(
            profiles,
            self._eligible_decisions(plan),
            cached_reviews,
        ).candidates

    @staticmethod
    def _eligible_decisions(
        plan: SkillResolutionPlan,
    ) -> tuple[PairDecision, ...]:
        return tuple(
            sorted(
                (
                    decision
                    for decision in plan.decisions
                    if is_llm_review_eligible(decision)
                ),
                key=lambda decision: (
                    -decision.features.score,
                    -decision.features.lexical_score,
                    decision.left_skill_id,
                    decision.right_skill_id,
                ),
            )
        )

    def _select_candidate_set(
        self,
        profiles: Sequence[SkillProfile],
        eligible: Sequence[PairDecision],
        cached_reviews: Sequence[SkillPairReview],
    ) -> _CandidateSelection:
        profile_by_id = {profile.skill_id: profile for profile in profiles}
        cached_inputs = {
            (
                _pair_key(review.left_skill_id, review.right_skill_id),
                review.input_fingerprint,
            )
            for review in cached_reviews
            if review.policy_fingerprint == self.policy_fingerprint
        }
        uncached: list[PairDecision] = []
        cached_pair_count = 0
        for decision in eligible:
            pair = _pair_key(decision.left_skill_id, decision.right_skill_id)
            input_fingerprint = skill_pair_review_fingerprint(
                profile_by_id[pair[0]],
                profile_by_id[pair[1]],
                decision,
            )
            if (pair, input_fingerprint) in cached_inputs:
                cached_pair_count += 1
            else:
                uncached.append(decision)

        selected = uncached[: self._max_pairs]
        candidates: list[_ReviewCandidate] = []
        for index, decision in enumerate(selected, start=1):
            left = profile_by_id[decision.left_skill_id]
            right = profile_by_id[decision.right_skill_id]
            pair_id = f"pair_{index:04d}"
            candidates.append(
                _ReviewCandidate(
                    pair_id=pair_id,
                    left=left,
                    right=right,
                    decision=decision,
                    payload={
                        "pair_id": pair_id,
                        "deterministic_abstain": {
                            "reason": decision.reason,
                            "lexical_score": round(
                                decision.features.lexical_score,
                                4,
                            ),
                            "context_score": round(
                                decision.features.context_score,
                                4,
                            ),
                            "rules": list(decision.features.rules),
                        },
                        "left": self._profile_context(left),
                        "right": self._profile_context(right),
                    },
                )
            )
        return _CandidateSelection(
            candidates=tuple(candidates),
            eligible_pair_count=len(eligible),
            cached_pair_count=cached_pair_count,
            budget_skipped_pair_count=len(uncached) - len(selected),
        )

    def _profile_context(self, profile: SkillProfile) -> dict[str, object]:
        aggregated = Counter(
            (
                _truncate(observation.field_name, 80),
                _truncate(observation.title, 160),
            )
            for observation in profile.observations
        )
        contexts = [
            {"field": field_name, "job_title": title, "count": count}
            for (field_name, title), count in sorted(
                aggregated.items(),
                key=lambda item: (-item[1], item[0][0], item[0][1]),
            )[: self._contexts_per_skill]
        ]
        return {
            "skill_id": profile.skill_id,
            "name": _truncate(profile.name, 200),
            "normalized_name": _truncate(profile.normalized_name, 200),
            "aliases": [
                _truncate(alias, 120) for alias in sorted(set(profile.aliases))[:4]
            ],
            "category": _truncate(profile.category, 50),
            "status": profile.status,
            "support": profile.support,
            "contexts": contexts,
        }

    def _build_batches(
        self,
        candidates: Sequence[_ReviewCandidate],
    ) -> tuple[tuple[_ReviewCandidate, ...], ...]:
        batches: list[tuple[_ReviewCandidate, ...]] = []
        current: list[_ReviewCandidate] = []
        for original_candidate in candidates:
            candidate = _fit_single_candidate(
                original_candidate,
                self._max_prompt_chars,
                exact_threshold=self._exact_threshold,
            )
            proposed = [*current, candidate]
            prompt = _render_batch(
                proposed,
                exact_threshold=self._exact_threshold,
            )
            if current and (
                len(current) >= self._batch_size or len(prompt) > self._max_prompt_chars
            ):
                batches.append(tuple(current))
                current = [candidate]
            else:
                current = proposed
        if current:
            batches.append(tuple(current))
        return tuple(batches)

    async def _review_batch(
        self,
        candidates: tuple[_ReviewCandidate, ...],
    ) -> _BatchResult:
        usage = LLMUsageAccumulator()
        expected_ids = {candidate.pair_id for candidate in candidates}
        try:
            async with self._local_semaphore:
                async with self._capacity_limiter.semaphore:
                    async with asyncio.timeout(self._run_timeout_seconds):
                        result = await self._runtime.run(
                            output_type=_LLMSkillPairReviewBatch,
                            instructions=SKILL_PAIR_REVIEW_INSTRUCTIONS,
                            prompt=_render_batch(
                                candidates,
                                exact_threshold=self._exact_threshold,
                            ),
                            output_validator=partial(
                                _validate_expected_pair_ids,
                                expected_ids=expected_ids,
                            ),
                            retries=self._retries,
                            model_settings=self._model_settings,
                            usage=usage,
                        )
            output_by_id = _validated_output_by_id(result.output, expected_ids)
        except asyncio.CancelledError:
            raise
        except Exception as error:
            logger.warning(
                "Skill ABSTAIN LLM review batch failed: pairs={}, error_type={}",
                len(candidates),
                type(error).__name__,
            )
            usage_snapshot = usage.snapshot()
            return _BatchResult(
                reviews=(),
                failed=True,
                llm_calls=usage_snapshot.requests,
                input_tokens=usage_snapshot.input_tokens,
                output_tokens=usage_snapshot.output_tokens,
            )

        reviews: list[SkillPairReview] = []
        for candidate in candidates:
            output = output_by_id[candidate.pair_id]
            confidence = _quantize_persisted_confidence(output.confidence)
            applied_relation = output.relation
            if applied_relation == SkillRelation.EXACT and (
                output.confidence < self._exact_threshold
                or output.reason_code not in _EXACT_REASON_CODES
            ):
                applied_relation = SkillRelation.ABSTAIN
            reviews.append(
                SkillPairReview(
                    left_skill_id=candidate.left.skill_id,
                    right_skill_id=candidate.right.skill_id,
                    input_fingerprint=skill_pair_review_fingerprint(
                        candidate.left,
                        candidate.right,
                        candidate.decision,
                    ),
                    reported_relation=output.relation,
                    relation=applied_relation,
                    confidence=confidence,
                    reason_code=output.reason_code,
                    rationale=output.rationale,
                    model_name=self.model_name,
                    prompt_version=self.prompt_version,
                    policy_fingerprint=self.policy_fingerprint,
                )
            )
        usage_snapshot = usage.snapshot()
        return _BatchResult(
            reviews=tuple(reviews),
            failed=False,
            llm_calls=usage_snapshot.requests,
            input_tokens=usage_snapshot.input_tokens,
            output_tokens=usage_snapshot.output_tokens,
        )


def _quantize_persisted_confidence(value: float) -> float:
    """Match PostgreSQL NUMERIC(5, 4) before planning or caching."""
    return float(
        Decimal(str(value)).quantize(
            _PERSISTED_CONFIDENCE_QUANTUM,
            rounding=ROUND_HALF_UP,
        )
    )


def _pair_key(left_skill_id: str, right_skill_id: str) -> tuple[str, str]:
    left, right = sorted((left_skill_id, right_skill_id))
    return left, right


def _policy_fingerprint(
    *,
    model_name: str,
    runtime_model_name: str,
    runtime_provider: str,
    base_url: str,
    prompt_version: str,
    exact_threshold: float,
    thinking_enabled: bool | None,
    reasoning_effort: str | None,
    batch_size: int,
    contexts_per_skill: int,
    max_prompt_chars: int,
    max_output_tokens: int,
    output_strategy: str,
    runtime_version: str,
    graph_version: str,
) -> str:
    """Hash only non-secret settings that can change a cached review."""
    payload = {
        "schema_version": "3",
        "model_name": model_name,
        "runtime_model_name": runtime_model_name,
        "runtime_provider": runtime_provider,
        "base_url": base_url,
        "prompt_version": prompt_version,
        "instructions_sha256": sha256(
            SKILL_PAIR_REVIEW_INSTRUCTIONS.encode("utf-8")
        ).hexdigest(),
        "exact_threshold": exact_threshold,
        "exact_reason_codes": sorted(_EXACT_REASON_CODES),
        "strategy_version": SKILL_PAIR_REVIEW_STRATEGY_VERSION,
        "thinking_enabled": thinking_enabled,
        "reasoning_effort": reasoning_effort,
        "batch_size": batch_size,
        "contexts_per_skill": contexts_per_skill,
        "max_prompt_chars": max_prompt_chars,
        "max_output_tokens": max_output_tokens,
        "output_strategy": output_strategy,
        "runtime_version": runtime_version,
        "graph_version": graph_version,
    }
    encoded = json.dumps(
        payload,
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
    ).encode("utf-8")
    return sha256(encoded).hexdigest()


def _render_batch(
    candidates: Sequence[_ReviewCandidate],
    *,
    exact_threshold: float,
) -> str:
    return render_skill_pair_review_prompt(
        {
            "schema_version": "1.1",
            "exact_acceptance_threshold": exact_threshold,
            "pairs": [candidate.payload for candidate in candidates],
        }
    )


def _validated_output_by_id(
    output: _LLMSkillPairReviewBatch,
    expected_ids: set[str],
) -> Mapping[str, _LLMSkillPairReview]:
    output_by_id = {review.pair_id: review for review in output.reviews}
    if len(output_by_id) != len(output.reviews):
        raise StructuredOutputRetry("LLM review returned duplicate pair_id")
    if set(output_by_id) != expected_ids:
        missing_ids = sorted(expected_ids - set(output_by_id))
        unknown_ids = sorted(set(output_by_id) - expected_ids)
        raise StructuredOutputRetry(
            "LLM review returned incomplete pair_id coverage: "
            f"missing={missing_ids}, unknown={unknown_ids}"
        )
    return output_by_id


def _validate_expected_pair_ids(
    output: _LLMSkillPairReviewBatch,
    *,
    expected_ids: set[str],
) -> _LLMSkillPairReviewBatch:
    _validated_output_by_id(output, expected_ids)
    return output


def _truncate(value: str, limit: int) -> str:
    if len(value) <= limit:
        return value
    return value[: limit - 1] + "…"


def _fit_single_candidate(
    candidate: _ReviewCandidate,
    max_prompt_chars: int,
    *,
    exact_threshold: float,
) -> _ReviewCandidate:
    """Drop lowest-ranked contexts until one pair fits the hard prompt cap."""
    if (
        len(_render_batch((candidate,), exact_threshold=exact_threshold))
        <= max_prompt_chars
    ):
        return candidate
    payload = deepcopy(candidate.payload)
    fitted = replace(candidate, payload=payload)
    while (
        len(_render_batch((fitted,), exact_threshold=exact_threshold))
        > max_prompt_chars
    ):
        removed = False
        for side in ("right", "left"):
            profile_data = payload.get(side)
            if not isinstance(profile_data, dict):
                continue
            contexts = profile_data.get("contexts")
            if isinstance(contexts, list) and contexts:
                contexts.pop()
                removed = True
                if (
                    len(_render_batch((fitted,), exact_threshold=exact_threshold))
                    <= max_prompt_chars
                ):
                    return fitted
        if not removed:
            raise ValueError(
                f"skill review metadata exceeds prompt limit: {candidate.pair_id}"
            )
    return fitted


__all__ = [
    "SkillAbstainReviewOutcome",
    "SkillAbstainReviewer",
]
