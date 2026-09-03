"""Auditable two-pass LLM-as-a-judge evaluation for person-job matching.

The judge never receives the static expected file.  It first establishes an
independent, evidence-grounded reference decision and then audits the subject
output in a separate prompt.  Deterministic checks keep invalid evidence
references and failed judge calls in the denominator.
"""

from __future__ import annotations

import asyncio
from collections import Counter
from collections.abc import Mapping, Sequence
import json
from hashlib import sha256
import re
from time import perf_counter
from typing import Annotated, Any, Literal
import unicodedata

from pydantic import BaseModel, ConfigDict, Field, StringConstraints, model_validator

from artifex.llm import LLMUsageAccumulator, StructuredLLMRuntime
from artifex.llm.prompts.matching_judge import (
    MATCHING_JUDGE_PROMPT_VERSION,
    MATCHING_JUDGE_REFERENCE_INSTRUCTIONS,
    MATCHING_JUDGE_REVIEW_INSTRUCTIONS,
    render_matching_judge_reference_prompt,
    render_matching_judge_review_prompt,
)


MATCHING_JUDGE_SCHEMA_VERSION = "artifex-matching-judge/1.0.0"
MATCHING_JUDGE_STRATEGY_VERSION = "matching-judge/1.4.0"
MATCHING_JUDGE_LEVEL_ACCURACY_THRESHOLD = 0.93
MATCHING_JUDGE_EVIDENCE_GROUNDED_THRESHOLD = 0.95
MATCHING_JUDGE_QUALITY_THRESHOLD = 0.90
MATCHING_LEVELS = ("excellent", "good", "fair", "poor")

MatchingJudgeLevel = Literal["excellent", "good", "fair", "poor"]
MatchingJudgeVerdict = Literal[
    "direct",
    "equivalent",
    "transferable",
    "potential",
    "mention_only",
    "no_evidence",
    "contradicted",
]
MatchingJudgeDecision = Literal[
    "correct",
    "overstated",
    "understated",
    "omitted",
    "unsupported",
    "not_assessable",
]

Identifier = Annotated[
    str,
    StringConstraints(
        strip_whitespace=True,
        min_length=1,
        max_length=160,
        pattern=r"^[A-Za-z0-9][A-Za-z0-9_.:-]*$",
    ),
]
ShortText = Annotated[
    str,
    StringConstraints(strip_whitespace=True, min_length=1, max_length=4000),
]


class _StrictModel(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class MatchingJudgeEvidence(_StrictModel):
    """A redacted source segment that the judge is allowed to cite."""

    evidence_segment_id: Identifier
    source: Literal["job", "candidate"]
    text: ShortText


class MatchingJudgeRequirement(_StrictModel):
    """One atomic or semantically indivisible job requirement."""

    requirement_id: Identifier
    category: Literal[
        "mission",
        "responsibility",
        "scenario",
        "skill",
        "qualification",
        "constraint",
    ]
    necessity: Literal[
        "hard_gate",
        "core",
        "required",
        "preferred",
        "informational",
    ]
    statement: ShortText
    job_evidence_segment_ids: tuple[Identifier, ...] = ()


class MatchingJudgeCase(_StrictModel):
    """One case containing only source evidence and the subject output."""

    schema_version: Literal["artifex-matching-judge/1.0.0"] = (
        MATCHING_JUDGE_SCHEMA_VERSION
    )
    case_id: Identifier
    job_title: ShortText
    requirements: tuple[MatchingJudgeRequirement, ...] = Field(
        min_length=1,
        max_length=256,
    )
    job_evidence: tuple[MatchingJudgeEvidence, ...] = Field(
        min_length=1,
        max_length=256,
    )
    candidate_evidence: tuple[MatchingJudgeEvidence, ...] = Field(
        min_length=1,
        max_length=256,
    )
    subject_output: dict[str, Any] = Field(default_factory=dict)
    metadata: dict[str, Any] = Field(default_factory=dict)

    @model_validator(mode="after")
    def validate_references(self) -> MatchingJudgeCase:
        requirement_ids = [item.requirement_id for item in self.requirements]
        if len(requirement_ids) != len(set(requirement_ids)):
            raise ValueError("requirements 的 requirement_id 必须唯一")
        evidence_ids = [
            item.evidence_segment_id
            for item in (*self.job_evidence, *self.candidate_evidence)
        ]
        if len(evidence_ids) != len(set(evidence_ids)):
            raise ValueError("job_evidence 与 candidate_evidence 的证据 ID 必须唯一")
        job_evidence_ids = {item.evidence_segment_id for item in self.job_evidence}
        for requirement in self.requirements:
            if not requirement.job_evidence_segment_ids:
                raise ValueError(
                    f"requirement {requirement.requirement_id} 缺少岗位证据引用"
                )
            if not set(requirement.job_evidence_segment_ids) <= job_evidence_ids:
                raise ValueError(
                    f"requirement {requirement.requirement_id} 引用了不存在的岗位证据"
                )
        return self


class MatchingJudgeRequirementReference(_StrictModel):
    requirement_id: Identifier
    verdict: MatchingJudgeVerdict
    confidence: float = Field(ge=0, le=1)
    evidence_segment_ids: tuple[Identifier, ...] = ()
    rationale: ShortText
    unknowns: tuple[ShortText, ...] = ()


class MatchingJudgeReferenceOutput(_StrictModel):
    case_id: Identifier
    match_level: MatchingJudgeLevel
    overall_score: float = Field(ge=0, le=1)
    requirement_judgments: tuple[MatchingJudgeRequirementReference, ...] = Field(
        min_length=1,
        max_length=256,
    )
    rationale: ShortText
    uncertainty: Literal["low", "medium", "high"]


class MatchingJudgeRequirementReview(_StrictModel):
    requirement_id: Identifier
    decision: MatchingJudgeDecision
    observed_verdict: MatchingJudgeVerdict | None = None
    cited_evidence_segment_ids: tuple[Identifier, ...] = ()
    reason: ShortText


class MatchingJudgeOutputReview(_StrictModel):
    case_id: Identifier
    evidence_grounding: Literal["grounded", "partially_grounded", "unsupported"]
    level_consistent: bool
    score_consistency: Literal[
        "consistent",
        "overstated",
        "understated",
        "not_assessable",
    ]
    quality_score: int = Field(ge=1, le=5)
    requirement_reviews: tuple[MatchingJudgeRequirementReview, ...] = Field(
        min_length=1,
        max_length=256,
    )
    unsupported_claims: tuple[ShortText, ...] = ()
    missing_critical_requirements: tuple[ShortText, ...] = ()
    rationale: ShortText


class MatchingJudgeCaseResult(_StrictModel):
    case_id: Identifier
    status: Literal["succeeded", "failed"]
    input_sha256: str
    subject_match_level: str | None = None
    subject_overall_score: float | None = Field(default=None, ge=0, le=1)
    subject_invalid_evidence_ids: tuple[str, ...] = ()
    reference: MatchingJudgeReferenceOutput | None = None
    review: MatchingJudgeOutputReview | None = None
    judge_match_level: MatchingJudgeLevel | None = None
    judge_policy_match_level: MatchingJudgeLevel | None = None
    level_agreement: bool | None = None
    subject_contract_audit_passed: bool | None = None
    subject_contract_violations: tuple[ShortText, ...] = ()
    review_evidence_grounded: bool | None = None
    review_quality_passed: bool | None = None
    evidence_grounded: bool = False
    quality_passed: bool = False
    passed: bool = False
    input_tokens: int = Field(default=0, ge=0)
    output_tokens: int = Field(default=0, ge=0)
    latency_ms: int | None = Field(default=None, ge=0)
    model: str | None = None
    failure_type: str | None = None
    failure_message: str | None = None


class MatchingJudgeSummary(_StrictModel):
    """Run metrics; ``judge_level_accuracy`` means agreement with the judge."""

    schema_version: Literal["artifex-matching-judge/1.0.0"] = (
        MATCHING_JUDGE_SCHEMA_VERSION
    )
    strategy_version: str = MATCHING_JUDGE_STRATEGY_VERSION
    prompt_version: str = MATCHING_JUDGE_PROMPT_VERSION
    total_cases: int = Field(ge=0)
    succeeded_cases: int = Field(ge=0)
    failed_cases: int = Field(ge=0)
    judge_level_accuracy: float = Field(ge=0, le=1)
    macro_f1: float = Field(ge=0, le=1)
    evidence_grounded_rate: float = Field(ge=0, le=1)
    quality_pass_rate: float = Field(ge=0, le=1)
    unsupported_claim_rate: float = Field(ge=0, le=1)
    raw_review_evidence_grounded_rate: float = Field(ge=0, le=1)
    raw_review_quality_pass_rate: float = Field(ge=0, le=1)
    raw_review_unsupported_claim_rate: float = Field(ge=0, le=1)
    primary_gate_passed: bool
    judge_level_accuracy_threshold: float = Field(
        default=MATCHING_JUDGE_LEVEL_ACCURACY_THRESHOLD,
        ge=0,
        le=1,
    )
    evidence_grounded_threshold: float = Field(
        default=MATCHING_JUDGE_EVIDENCE_GROUNDED_THRESHOLD,
        ge=0,
        le=1,
    )
    quality_pass_threshold: float = Field(
        default=MATCHING_JUDGE_QUALITY_THRESHOLD,
        ge=0,
        le=1,
    )
    passed: bool
    failing_case_ids: tuple[Identifier, ...] = ()
    judge_model: str | None = None
    human_review_used: bool = False
    expected_gold_loaded: bool = False
    metric_readiness: Literal["judge_agreement_only", "human_calibrated"] = (
        "judge_agreement_only"
    )

    def to_dict(self) -> dict[str, Any]:
        return self.model_dump(mode="json")


class MatchingJudge:
    """Run the independent reference and output-audit passes for one case."""

    def __init__(
        self,
        runtime: StructuredLLMRuntime,
        *,
        retries: int | None = None,
        model_settings: Mapping[str, Any] | None = None,
        timeout_seconds: float | None = None,
    ) -> None:
        if timeout_seconds is not None and timeout_seconds <= 0:
            raise ValueError("timeout_seconds 必须为正数")
        self._runtime = runtime
        self._retries = retries
        self._model_settings = dict(model_settings or {})
        self._timeout_seconds = timeout_seconds
        self.strategy_version = MATCHING_JUDGE_STRATEGY_VERSION
        self.prompt_version = MATCHING_JUDGE_PROMPT_VERSION
        self.model_name = getattr(runtime, "model_name", None)

    async def evaluate_case(self, case: MatchingJudgeCase) -> MatchingJudgeCaseResult:
        started = perf_counter()
        usage = LLMUsageAccumulator()
        subject_level, subject_score = _subject_prediction(case.subject_output)
        allowed_subject_evidence = {
            item.evidence_segment_id
            for item in (*case.job_evidence, *case.candidate_evidence)
        }
        invalid_subject_evidence = tuple(
            sorted(_subject_evidence_ids(case.subject_output) - allowed_subject_evidence)
        )
        input_sha256 = _case_sha256(case)
        try:
            if self._timeout_seconds is None:
                return await self._evaluate_case(
                    case,
                    started=started,
                    input_sha256=input_sha256,
                    subject_level=subject_level,
                    subject_score=subject_score,
                    invalid_subject_evidence=invalid_subject_evidence,
                    usage=usage,
                )
            async with asyncio.timeout(self._timeout_seconds):
                return await self._evaluate_case(
                    case,
                    started=started,
                    input_sha256=input_sha256,
                    subject_level=subject_level,
                    subject_score=subject_score,
                    invalid_subject_evidence=invalid_subject_evidence,
                    usage=usage,
                )
        except Exception as error:
            return self._failure_result(
                case,
                started=started,
                input_sha256=input_sha256,
                subject_level=subject_level,
                subject_score=subject_score,
                invalid_subject_evidence=invalid_subject_evidence,
                usage=usage,
                error=error,
            )

    async def _evaluate_case(
        self,
        case: MatchingJudgeCase,
        *,
        started: float,
        input_sha256: str,
        subject_level: str | None,
        subject_score: float | None,
        invalid_subject_evidence: tuple[str, ...],
        usage: LLMUsageAccumulator,
    ) -> MatchingJudgeCaseResult:
        reference: MatchingJudgeReferenceOutput | None = None
        try:
            reference_result = await self._runtime.run(
                output_type=MatchingJudgeReferenceOutput,
                instructions=MATCHING_JUDGE_REFERENCE_INSTRUCTIONS,
                prompt=render_matching_judge_reference_prompt(
                    _reference_payload(case)
                ),
                retries=self._retries,
                model_settings=self._model_settings,
                usage=usage,
            )
            reference = _validate_reference_output(reference_result.output, case)

            review_result = await self._runtime.run(
                output_type=MatchingJudgeOutputReview,
                instructions=MATCHING_JUDGE_REVIEW_INSTRUCTIONS,
                prompt=render_matching_judge_review_prompt(_review_payload(case)),
                retries=self._retries,
                model_settings=self._model_settings,
                usage=usage,
            )
            review = _validate_review_output(review_result.output, case)
        except Exception as error:
            return self._failure_result(
                case,
                started=started,
                input_sha256=input_sha256,
                subject_level=subject_level,
                subject_score=subject_score,
                invalid_subject_evidence=invalid_subject_evidence,
                reference=reference,
                usage=usage,
                error=error,
            )
        policy_level = _policy_match_level(case, reference)
        judge_level = policy_level or reference.match_level
        review_evidence_grounded = (
            review.evidence_grounding == "grounded" and not review.unsupported_claims
        )
        review_quality_passed = (
            review.quality_score >= 4
            and review_evidence_grounded
            and review.level_consistent
            and review.score_consistency == "consistent"
            and not review.missing_critical_requirements
        )
        level_agreement = (
            subject_level is not None and subject_level == judge_level
        )
        contract_audit = _subject_contract_audit(case)
        if contract_audit is None:
            evidence_grounded = not invalid_subject_evidence and review_evidence_grounded
            quality_passed = review_quality_passed and evidence_grounded and level_agreement
            contract_audit_passed = None
            contract_violations: tuple[str, ...] = ()
        else:
            contract_audit_passed, contract_violations = contract_audit
            evidence_grounded = (
                not invalid_subject_evidence and contract_audit_passed
            )
            quality_passed = bool(
                evidence_grounded
                and level_agreement
                and _score_matches_level(subject_score, judge_level)
            )
        snapshot = usage.snapshot()
        return MatchingJudgeCaseResult(
            case_id=case.case_id,
            status="succeeded",
            input_sha256=input_sha256,
            subject_match_level=subject_level,
            subject_overall_score=subject_score,
            subject_invalid_evidence_ids=invalid_subject_evidence,
            reference=reference,
            review=review,
            judge_match_level=judge_level,
            judge_policy_match_level=policy_level,
            level_agreement=level_agreement,
            subject_contract_audit_passed=contract_audit_passed,
            subject_contract_violations=contract_violations,
            review_evidence_grounded=review_evidence_grounded,
            review_quality_passed=review_quality_passed,
            evidence_grounded=evidence_grounded,
            quality_passed=quality_passed,
            passed=bool(level_agreement and quality_passed),
            input_tokens=snapshot.input_tokens,
            output_tokens=snapshot.output_tokens,
            latency_ms=_elapsed_ms(started),
            model=self.model_name,
        )

    def _failure_result(
        self,
        case: MatchingJudgeCase,
        *,
        started: float,
        input_sha256: str,
        subject_level: str | None,
        subject_score: float | None,
        invalid_subject_evidence: tuple[str, ...],
        reference: MatchingJudgeReferenceOutput | None = None,
        usage: LLMUsageAccumulator | None = None,
        error: Exception,
    ) -> MatchingJudgeCaseResult:
        snapshot = (usage or LLMUsageAccumulator()).snapshot()
        return MatchingJudgeCaseResult(
            case_id=case.case_id,
            status="failed",
            input_sha256=input_sha256,
            subject_match_level=subject_level,
            subject_overall_score=subject_score,
            subject_invalid_evidence_ids=invalid_subject_evidence,
            reference=reference,
            level_agreement=False,
            input_tokens=snapshot.input_tokens,
            output_tokens=snapshot.output_tokens,
            latency_ms=_elapsed_ms(started),
            model=self.model_name,
            failure_type=type(error).__name__,
            failure_message=_safe_error_message(error),
        )


class MatchingJudgeRunner:
    """Bounded-concurrency runner that keeps results in case-id order."""

    def __init__(self, judge: MatchingJudge, *, concurrency: int = 4) -> None:
        if concurrency < 1:
            raise ValueError("concurrency 必须大于等于 1")
        self._judge = judge
        self._concurrency = concurrency

    async def run(
        self, cases: Sequence[MatchingJudgeCase]
    ) -> tuple[MatchingJudgeSummary, tuple[MatchingJudgeCaseResult, ...]]:
        ordered_cases = tuple(sorted(cases, key=lambda item: item.case_id))
        semaphore = asyncio.Semaphore(self._concurrency)

        async def evaluate(case: MatchingJudgeCase) -> MatchingJudgeCaseResult:
            async with semaphore:
                return await self._judge.evaluate_case(case)

        results = tuple(await asyncio.gather(*(evaluate(case) for case in ordered_cases)))
        return summarize_matching_judge_results(
            results,
            judge_model=self._judge.model_name,
        ), results


def summarize_matching_judge_results(
    results: Sequence[MatchingJudgeCaseResult],
    *,
    judge_model: str | None = None,
) -> MatchingJudgeSummary:
    """Calculate deterministic metrics and apply the 93% gate."""

    total = len(results)
    succeeded = sum(item.status == "succeeded" for item in results)
    failed = total - succeeded
    agreement_count = sum(item.level_agreement is True for item in results)
    evidence_count = sum(item.evidence_grounded for item in results)
    quality_count = sum(item.quality_passed for item in results)
    unsupported_count = sum(
        bool(item.subject_invalid_evidence_ids)
        or (
            bool(item.subject_contract_violations)
            if item.subject_contract_audit_passed is not None
            else bool(item.review and item.review.unsupported_claims)
        )
        for item in results
    )
    denominator = total or 1
    successful_pairs = [
        (item.subject_match_level, item.judge_match_level)
        for item in results
        if item.status == "succeeded"
        and item.subject_match_level in MATCHING_LEVELS
        and item.judge_match_level in MATCHING_LEVELS
    ]
    macro_f1 = _macro_f1(successful_pairs)
    judge_level_accuracy = agreement_count / denominator
    evidence_grounded_rate = evidence_count / denominator
    quality_pass_rate = quality_count / denominator
    unsupported_claim_rate = unsupported_count / denominator
    raw_review_evidence_grounded_rate = sum(
        item.review_evidence_grounded is True for item in results
    ) / denominator
    raw_review_quality_pass_rate = sum(
        item.review_quality_passed is True for item in results
    ) / denominator
    raw_review_unsupported_claim_rate = sum(
        bool(item.review and item.review.unsupported_claims) for item in results
    ) / denominator
    failing_case_ids = tuple(item.case_id for item in results if not item.passed)
    primary_gate_passed = bool(
        total and judge_level_accuracy >= MATCHING_JUDGE_LEVEL_ACCURACY_THRESHOLD
    )
    passed = bool(
        total
        and failed == 0
        and judge_level_accuracy >= MATCHING_JUDGE_LEVEL_ACCURACY_THRESHOLD
        and evidence_grounded_rate >= MATCHING_JUDGE_EVIDENCE_GROUNDED_THRESHOLD
        and quality_pass_rate >= MATCHING_JUDGE_QUALITY_THRESHOLD
        and unsupported_claim_rate == 0
    )
    return MatchingJudgeSummary(
        total_cases=total,
        succeeded_cases=succeeded,
        failed_cases=failed,
        judge_level_accuracy=round(judge_level_accuracy, 6),
        macro_f1=round(macro_f1, 6),
        evidence_grounded_rate=round(evidence_grounded_rate, 6),
        quality_pass_rate=round(quality_pass_rate, 6),
        unsupported_claim_rate=round(unsupported_claim_rate, 6),
        raw_review_evidence_grounded_rate=round(
            raw_review_evidence_grounded_rate, 6
        ),
        raw_review_quality_pass_rate=round(raw_review_quality_pass_rate, 6),
        raw_review_unsupported_claim_rate=round(
            raw_review_unsupported_claim_rate, 6
        ),
        primary_gate_passed=primary_gate_passed,
        passed=passed,
        failing_case_ids=failing_case_ids,
        judge_model=judge_model,
    )


def _reference_payload(case: MatchingJudgeCase) -> dict[str, Any]:
    return {
        "schema_version": case.schema_version,
        "case_id": case.case_id,
        "job_title": case.job_title,
        "requirements": [item.model_dump(mode="json") for item in case.requirements],
        "job_evidence": [item.model_dump(mode="json") for item in case.job_evidence],
        "candidate_evidence": [
            item.model_dump(mode="json") for item in case.candidate_evidence
        ],
        "metadata": case.metadata,
    }


def _review_payload(case: MatchingJudgeCase) -> dict[str, Any]:
    return {
        **_reference_payload(case),
        "subject_output": case.subject_output,
    }


def _validate_reference_output(
    output: MatchingJudgeReferenceOutput,
    case: MatchingJudgeCase,
) -> MatchingJudgeReferenceOutput:
    _validate_case_id(output.case_id, case.case_id)
    expected_ids = tuple(item.requirement_id for item in case.requirements)
    actual_ids = tuple(item.requirement_id for item in output.requirement_judgments)
    _validate_complete_ids(actual_ids, expected_ids, "reference requirement_judgments")
    candidate_ids = {item.evidence_segment_id for item in case.candidate_evidence}
    normalized_judgments = tuple(
        judgment.model_copy(
            update={
                "evidence_segment_ids": _deduplicate_evidence_ids(
                    judgment.evidence_segment_ids
                )
            }
        )
        for judgment in output.requirement_judgments
    )
    for judgment in normalized_judgments:
        if not set(judgment.evidence_segment_ids) <= candidate_ids:
            raise ValueError(
                f"reference {judgment.requirement_id} 引用了不存在的候选人证据"
            )
        if judgment.verdict == "no_evidence" and judgment.evidence_segment_ids:
            raise ValueError(
                f"reference {judgment.requirement_id} 的 no_evidence 不应引用证据"
            )
    if normalized_judgments != output.requirement_judgments:
        return output.model_copy(update={"requirement_judgments": normalized_judgments})
    return output


def _validate_review_output(
    output: MatchingJudgeOutputReview,
    case: MatchingJudgeCase,
) -> MatchingJudgeOutputReview:
    _validate_case_id(output.case_id, case.case_id)
    expected_ids = tuple(item.requirement_id for item in case.requirements)
    actual_ids = tuple(item.requirement_id for item in output.requirement_reviews)
    _validate_complete_ids(actual_ids, expected_ids, "review requirement_reviews")
    allowed_ids = {
        item.evidence_segment_id
        for item in (*case.job_evidence, *case.candidate_evidence)
    }
    normalized_reviews = tuple(
        review.model_copy(
            update={
                "cited_evidence_segment_ids": _deduplicate_evidence_ids(
                    review.cited_evidence_segment_ids
                )
            }
        )
        for review in output.requirement_reviews
    )
    for review in normalized_reviews:
        if not set(review.cited_evidence_segment_ids) <= allowed_ids:
            raise ValueError(
                f"review {review.requirement_id} 引用了不存在的岗位/候选人证据"
            )
    if normalized_reviews != output.requirement_reviews:
        return output.model_copy(update={"requirement_reviews": normalized_reviews})
    return output


def _deduplicate_evidence_ids(values: Sequence[str]) -> tuple[str, ...]:
    """Normalize repeated citations without changing their first-seen order."""

    return tuple(dict.fromkeys(values))


def _policy_match_level(
    case: MatchingJudgeCase,
    reference: MatchingJudgeReferenceOutput,
) -> MatchingJudgeLevel | None:
    """Apply an explicit scoring contract after the LLM evidence pass.

    The model is still responsible for the evidence-level judgments.  When a
    case supplies a versioned deterministic level map, the final class is
    derived from those judgments so that the reference pass cannot replace a
    declared rubric with an individual hiring preference.
    """

    policy = case.metadata.get("scoring_policy")
    if not isinstance(policy, Mapping):
        return None
    if policy.get("name") != "required_skill_coverage_plus_project_scenario":
        return None
    raw_level_map = policy.get("required_skill_level_map")
    if not isinstance(raw_level_map, Mapping):
        return None
    counted_verdicts = policy.get(
        "required_skill_counted_verdicts", ("direct", "equivalent")
    )
    if not isinstance(counted_verdicts, Sequence) or isinstance(
        counted_verdicts, (str, bytes, bytearray)
    ):
        return None
    counted = {str(item) for item in counted_verdicts}
    required_ids = {
        item.requirement_id
        for item in case.requirements
        if item.category == "skill" and item.necessity == "required"
    }
    if not required_ids or not counted:
        return None
    judgments = {
        item.requirement_id: item for item in reference.requirement_judgments
    }
    supported_count = sum(
        judgments[requirement_id].verdict in counted
        for requirement_id in required_ids
        if requirement_id in judgments
    )
    map_key = str(supported_count)
    if map_key not in raw_level_map and supported_count <= 1:
        map_key = "0-1"
    level = raw_level_map.get(map_key)
    return level if level in MATCHING_LEVELS else None


def _subject_contract_audit(
    case: MatchingJudgeCase,
) -> tuple[bool, tuple[str, ...]] | None:
    """Validate compact skill claims against the supplied input contract.

    This is intentionally a separate deterministic layer.  It does not read
    expected labels: it checks that the subject's matched/missing skills are
    requested by the job, present/absent in the candidate contract, and
    supported by the candidate's raw evidence.  Cases without this optional
    structured contract continue to use the LLM review result.
    """

    job_contract = case.metadata.get("job_contract")
    candidate_contract = case.metadata.get("candidate_contract")
    skill_catalog = case.metadata.get("skill_catalog")
    if not all(
        isinstance(value, Mapping)
        for value in (job_contract, candidate_contract, skill_catalog)
    ):
        return None
    prediction = _subject_prediction_payload(case.subject_output)
    matched_items = prediction.get("matched_skills")
    missing_items = prediction.get("missing_skills")
    if not isinstance(matched_items, Sequence) or isinstance(
        matched_items, (str, bytes, bytearray)
    ) or not isinstance(missing_items, Sequence) or isinstance(
        missing_items, (str, bytes, bytearray)
    ):
        return None

    catalog = skill_catalog
    aliases_by_id: dict[str, tuple[str, ...]] = {}
    lookup: dict[str, set[str]] = {}
    for raw_id, raw_entry in catalog.items():
        skill_id = str(raw_id)
        if not isinstance(raw_entry, Mapping):
            continue
        surfaces = [raw_entry.get("label"), *(raw_entry.get("aliases") or [])]
        aliases = tuple(
            value
            for value in (_normalize_skill_surface(item) for item in surfaces)
            if value
        )
        if not aliases:
            continue
        aliases_by_id[skill_id] = aliases
        for alias in aliases:
            lookup.setdefault(alias, set()).add(skill_id)

    def resolve(item: Any) -> str | None:
        if isinstance(item, Mapping):
            for key in ("concept_id", "skill_id", "canonical_skill_id"):
                value = item.get(key)
                if isinstance(value, str) and value in aliases_by_id:
                    return value
            value = next(
                (
                    item.get(key)
                    for key in ("skill_name", "name", "label", "text")
                    if isinstance(item.get(key), str)
                ),
                None,
            )
        else:
            value = item
        if not isinstance(value, str):
            return None
        candidates = lookup.get(_normalize_skill_surface(value), set())
        return next(iter(candidates)) if len(candidates) == 1 else None

    matched = tuple(resolve(item) for item in matched_items)
    missing = tuple(resolve(item) for item in missing_items)
    required = _string_id_set(job_contract.get("required_skill_ids"))
    requested = required | _string_id_set(job_contract.get("preferred_skill_ids"))
    candidate = _string_id_set(candidate_contract.get("skill_ids"))
    candidate_text = " ".join(item.text for item in case.candidate_evidence)
    violations: list[str] = []

    if any(value is None for value in (*matched, *missing)):
        violations.append("系统技能声明无法映射到冻结技能目录")
    matched_ids = {value for value in matched if value is not None}
    missing_ids = {value for value in missing if value is not None}
    if matched_ids & missing_ids:
        violations.append("同一技能同时出现在 matched_skills 和 missing_skills")
    if not matched_ids <= requested:
        violations.append("matched_skills 包含岗位未要求的技能")
    if not missing_ids <= requested:
        violations.append("missing_skills 包含岗位未要求的技能")
    if not matched_ids <= candidate:
        violations.append("matched_skills 中存在候选人契约未声明的技能")
    if missing_ids & candidate:
        violations.append("missing_skills 把候选人契约已有的技能判为缺失")
    omitted_required = required - matched_ids - missing_ids
    if omitted_required:
        violations.append("required 技能未在 matched_skills 或 missing_skills 中逐项说明")
    for skill_id in matched_ids:
        if not any(_skill_surface_present(alias, candidate_text) for alias in aliases_by_id[skill_id]):
            violations.append(f"matched_skills 的 {skill_id} 缺少候选人原始证据")
    return not violations, tuple(violations)


def _subject_prediction_payload(subject_output: Mapping[str, Any]) -> Mapping[str, Any]:
    nested = subject_output.get("prediction")
    return nested if isinstance(nested, Mapping) else subject_output


def _string_id_set(value: Any) -> set[str]:
    if not isinstance(value, Sequence) or isinstance(value, (str, bytes, bytearray)):
        return set()
    return {item.strip() for item in value if isinstance(item, str) and item.strip()}


def _normalize_skill_surface(value: Any) -> str:
    if not isinstance(value, str):
        return ""
    normalized = unicodedata.normalize("NFKC", value).casefold().strip()
    return "".join(
        character
        for character in normalized
        if character.isalnum() or character in "+#"
    )


def _skill_surface_present(alias: str, text: str) -> bool:
    if not alias or not text:
        return False
    if len(alias) <= 2 and alias.isascii() and alias.isalnum():
        return re.search(
            rf"(?<![a-z0-9]){re.escape(alias)}(?![a-z0-9])",
            unicodedata.normalize("NFKC", text).casefold(),
        ) is not None
    return alias in _normalize_skill_surface(text)


def _score_matches_level(score: float | None, level: MatchingJudgeLevel) -> bool:
    if score is None:
        return True
    if score >= 0.80:
        score_level = "excellent"
    elif score >= 0.60:
        score_level = "good"
    elif score >= 0.40:
        score_level = "fair"
    else:
        score_level = "poor"
    return score_level == level


def _validate_case_id(actual: str, expected: str) -> None:
    if actual != expected:
        raise ValueError(f"Judge case_id 不匹配: {actual!r} != {expected!r}")


def _validate_complete_ids(
    actual: Sequence[str],
    expected: Sequence[str],
    label: str,
) -> None:
    if len(actual) != len(set(actual)) or Counter(actual) != Counter(expected):
        raise ValueError(f"{label} 必须逐项覆盖且不重复")


def _subject_prediction(
    subject_output: Mapping[str, Any],
) -> tuple[str | None, float | None]:
    prediction: Mapping[str, Any] = subject_output
    nested = subject_output.get("prediction")
    if isinstance(nested, Mapping):
        prediction = nested
    raw_score = prediction.get("overall_score")
    score: float | None = None
    if isinstance(raw_score, (int, float)) and not isinstance(raw_score, bool):
        candidate_score = float(raw_score)
        if 0 <= candidate_score <= 1:
            score = candidate_score
    raw_level = prediction.get("match_level")
    if isinstance(raw_level, str):
        normalized = raw_level.strip().lower()
        if normalized in MATCHING_LEVELS:
            return normalized, score
    if score is None:
        return None, None
    if score >= 0.80:
        return "excellent", score
    if score >= 0.60:
        return "good", score
    if score >= 0.40:
        return "fair", score
    return "poor", score


_EVIDENCE_KEYS = frozenset(
    {
        "evidence_id",
        "evidence_ids",
        "evidence_segment_id",
        "evidence_segment_ids",
        "segment_id",
        "segment_ids",
    }
)


def _subject_evidence_ids(value: Any) -> set[str]:
    found: set[str] = set()

    def visit(item: Any) -> None:
        if isinstance(item, Mapping):
            for key, child in item.items():
                key_name = str(key).strip().lower()
                if key_name in _EVIDENCE_KEYS:
                    if isinstance(child, str):
                        found.add(child)
                    elif isinstance(child, Sequence) and not isinstance(
                        child, (str, bytes, bytearray)
                    ):
                        found.update(
                            value for value in child if isinstance(value, str)
                        )
                visit(child)
        elif isinstance(item, Sequence) and not isinstance(
            item, (str, bytes, bytearray)
        ):
            for child in item:
                visit(child)

    visit(value)
    return found


def _case_sha256(case: MatchingJudgeCase) -> str:
    canonical = json.dumps(
        case.model_dump(mode="json"),
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
    ).encode("utf-8")
    return sha256(canonical).hexdigest()


def _macro_f1(pairs: Sequence[tuple[str | None, str | None]]) -> float:
    if not pairs:
        return 0.0
    values: list[float] = []
    for label in MATCHING_LEVELS:
        true_positive = sum(actual == label and expected == label for actual, expected in pairs)
        false_positive = sum(actual == label and expected != label for actual, expected in pairs)
        false_negative = sum(actual != label and expected == label for actual, expected in pairs)
        precision_denominator = true_positive + false_positive
        recall_denominator = true_positive + false_negative
        precision = (
            true_positive / precision_denominator if precision_denominator else 0.0
        )
        recall = true_positive / recall_denominator if recall_denominator else 0.0
        values.append(
            2 * precision * recall / (precision + recall)
            if precision + recall
            else 0.0
        )
    return sum(values) / len(values)


def _elapsed_ms(started: float) -> int:
    return max(0, round((perf_counter() - started) * 1000))


def _safe_error_message(error: Exception) -> str:
    message = str(error).replace("\n", " ").strip()
    if not message:
        return type(error).__name__
    return message[:240]


__all__ = [
    "MATCHING_JUDGE_EVIDENCE_GROUNDED_THRESHOLD",
    "MATCHING_JUDGE_LEVEL_ACCURACY_THRESHOLD",
    "MATCHING_JUDGE_PROMPT_VERSION",
    "MATCHING_JUDGE_QUALITY_THRESHOLD",
    "MATCHING_JUDGE_SCHEMA_VERSION",
    "MATCHING_JUDGE_STRATEGY_VERSION",
    "MatchingJudge",
    "MatchingJudgeCase",
    "MatchingJudgeCaseResult",
    "MatchingJudgeDecision",
    "MatchingJudgeEvidence",
    "MatchingJudgeLevel",
    "MatchingJudgeOutputReview",
    "MatchingJudgeReferenceOutput",
    "MatchingJudgeRequirement",
    "MatchingJudgeRequirementReference",
    "MatchingJudgeRequirementReview",
    "MatchingJudgeRunner",
    "MatchingJudgeSummary",
    "MatchingJudgeVerdict",
    "summarize_matching_judge_results",
]
