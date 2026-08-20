"""Reviewed contract for the first Agent matching write Tool."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Annotated, Literal

from pydantic import Field, StringConstraints

from artifex.agent.contracts import (
    DecisionSource,
    IdempotencyStrategy,
    RedactionPolicy,
    ReconciliationStrategy,
    ResourceBinding,
    RiskLevel,
    SideEffectKind,
    StrictContract,
    SupervisionMode,
    ToolConcurrency,
)
from artifex.agent.digest import canonical_digest
from artifex.agent.tools.spec import (
    DeclaredRiskClassifier,
    RegisteredTool,
    build_tool_spec,
)
from artifex.identity.permissions import Permission
from artifex.matching.service import BoundMatchPreparation, MatchDetailResult
from artifex.models.matching import MatchLevel


_JOB_RESOURCE_DIGEST_DOMAIN = "artifex.matching.job-resource.v1"
_RESUME_RESOURCE_DIGEST_DOMAIN = "artifex.matching.resume-resource.v1"
_REVIEW_DIGEST_DOMAIN = "artifex.matching.review-view.v1"

BoundedIdentifier = Annotated[
    str,
    StringConstraints(
        strip_whitespace=True,
        min_length=1,
        max_length=200,
        pattern=r"^[A-Za-z0-9][A-Za-z0-9_.:-]*$",
    ),
]
BoundedResumeIdentifier = Annotated[
    str,
    StringConstraints(
        strip_whitespace=True,
        min_length=1,
        max_length=64,
        pattern=r"^[A-Za-z0-9][A-Za-z0-9_.:-]*$",
    ),
]
BoundedSkillName = Annotated[
    str,
    StringConstraints(strip_whitespace=True, min_length=1, max_length=200),
]
BoundedSkillNames = Annotated[
    tuple[BoundedSkillName, ...],
    Field(max_length=100),
]
BoundedReviewSkillNames = Annotated[
    tuple[BoundedSkillName, ...],
    Field(max_length=20),
]


class CreateMatchToolInput(StrictContract):
    """Server resolves both mutable IDs to exact immutable versions."""

    target_job_id: BoundedIdentifier
    resume_id: BoundedResumeIdentifier


class MatchDimensionScores(StrictContract):
    required_skills: float = Field(ge=0, le=1)
    preferred_skills: float = Field(ge=0, le=1)
    project_experience: float = Field(ge=0, le=1)
    domain_experience: float = Field(ge=0, le=1)


class CreateMatchToolOutput(StrictContract):
    """Safe result projection; raw resume evidence is intentionally excluded."""

    match_id: BoundedIdentifier
    target_job_id: BoundedIdentifier
    job_version_id: BoundedIdentifier
    resume_id: BoundedResumeIdentifier
    resume_parse_run_id: BoundedResumeIdentifier
    algorithm_version: Annotated[str, StringConstraints(min_length=1, max_length=50)]
    overall_score: float = Field(ge=0, le=1)
    match_level: MatchLevel
    dimension_scores: MatchDimensionScores
    matched_skill_count: int = Field(ge=0)
    missing_skill_count: int = Field(ge=0)
    advantage_skill_count: int = Field(ge=0)
    matched_skills: BoundedSkillNames
    missing_skills: BoundedSkillNames
    advantage_skills: BoundedSkillNames
    skills_truncated: bool
    status: Literal["succeeded"] = "succeeded"
    effect: Literal["create_matching_analysis_record"] = (
        "create_matching_analysis_record"
    )
    employment_decision: Literal[False] = False


class MatchCreateReviewSummary(StrictContract):
    """Bounded view shown to a Human or future AI decision actor."""

    target_job_id: BoundedIdentifier
    job_title: Annotated[
        str,
        StringConstraints(strip_whitespace=True, min_length=1, max_length=300),
    ]
    job_version_id: BoundedIdentifier
    resume_id: BoundedResumeIdentifier
    resume_parse_run_id: BoundedResumeIdentifier
    algorithm_version: Annotated[str, StringConstraints(min_length=1, max_length=50)]
    overall_score: float = Field(ge=0, le=1)
    match_level: MatchLevel
    matched_skill_count: int = Field(ge=0)
    missing_skill_count: int = Field(ge=0)
    advantage_skill_count: int = Field(ge=0)
    missing_skills: BoundedReviewSkillNames
    effect: Literal["create_matching_analysis_record"] = (
        "create_matching_analysis_record"
    )
    employment_decision: Literal[False] = False


@dataclass(frozen=True, slots=True)
class MatchingActionResources:
    job_version_id: str
    job_content_hash: str
    resume_parse_run_id: str
    resume_content_hash: str
    algorithm_version: str
    review_content_hash: str


class _ApprovalOnlyMatchingHandler:
    async def invoke(self, value, *, context):  # pragma: no cover - safety tripwire
        del value, context
        raise RuntimeError(
            "matching.create_match@1 must execute through the approved Action port"
        )


MATCHING_CREATE_TOOL = RegisteredTool(
    spec=build_tool_spec(
        name="matching.create_match",
        version="1",
        description=(
            "Create one derived person-to-job matching analysis for an exact "
            "published JobVersion and successful ResumeParseRun after a formal "
            "approval decision. This never records an employment decision."
        ),
        input_model=CreateMatchToolInput,
        output_model=CreateMatchToolOutput,
        required_permissions=(Permission.ANALYSIS_RUN,),
        allowed_modes=(SupervisionMode.ASK_ME,),
        allowed_decision_sources=(DecisionSource.HUMAN, DecisionSource.AI),
        risk_level=RiskLevel.R2,
        impact_class="matching_result_create",
        side_effect_kind=SideEffectKind.LOCAL_TRANSACTION,
        idempotency=IdempotencyStrategy.INVOCATION_KEY,
        provider_idempotency_required=False,
        reconciliation=ReconciliationStrategy.LOOKUP_BY_IDEMPOTENCY_KEY,
        concurrency=ToolConcurrency.SERIAL,
        timeout_seconds=15,
        max_calls_per_run=3,
        redaction_policy=RedactionPolicy.SAFE_PROJECTION_V1,
    ),
    handler=_ApprovalOnlyMatchingHandler(),
    risk_classifier=DeclaredRiskClassifier(),
)


def matching_create_safe_summary(
    preparation: BoundMatchPreparation,
) -> dict[str, object]:
    detail = preparation.detail
    return MatchCreateReviewSummary(
        target_job_id=preparation.target_job_id,
        job_title=preparation.job_title,
        job_version_id=preparation.job_version_id,
        resume_id=preparation.resume_id,
        resume_parse_run_id=preparation.resume_parse_run_id,
        algorithm_version=preparation.algorithm_version,
        overall_score=detail.overall_score,
        match_level=detail.match_level,
        matched_skill_count=len(detail.matched_skills),
        missing_skill_count=len(detail.missing_skills),
        advantage_skill_count=len(detail.advantage_skills),
        missing_skills=tuple(item.skill_name for item in detail.missing_skills[:20]),
    ).model_dump(mode="json")


def matching_create_resource_bindings(
    preparation: BoundMatchPreparation,
    summary: dict[str, object],
) -> tuple[ResourceBinding, ...]:
    validated_summary = MatchCreateReviewSummary.model_validate(summary)
    return (
        ResourceBinding(
            resource_type="job_version",
            resource_id=preparation.target_job_id,
            version=preparation.job_version_id,
            content_hash=canonical_digest(
                _JOB_RESOURCE_DIGEST_DOMAIN,
                preparation.job_snapshot,
            ),
            precondition="exact_published_version_at_proposal",
        ),
        ResourceBinding(
            resource_type="matching_review",
            resource_id="preview",
            version=preparation.algorithm_version,
            content_hash=canonical_digest(
                _REVIEW_DIGEST_DOMAIN,
                validated_summary,
            ),
            precondition="derived_analysis_record_only",
        ),
        ResourceBinding(
            resource_type="resume_parse_run",
            resource_id=preparation.resume_id,
            version=preparation.resume_parse_run_id,
            content_hash=canonical_digest(
                _RESUME_RESOURCE_DIGEST_DOMAIN,
                preparation.resume_snapshot,
            ),
            precondition="exact_succeeded_parse_run",
        ),
    )


def validate_matching_action_resources(
    value: CreateMatchToolInput,
    bindings: tuple[ResourceBinding, ...],
    summary: dict[str, object],
) -> MatchingActionResources:
    """Validate the digest-bound review projection without reading live data."""

    validated_summary = MatchCreateReviewSummary.model_validate(summary)
    by_type = {item.resource_type: item for item in bindings}
    if len(bindings) != 3 or set(by_type) != {
        "job_version",
        "matching_review",
        "resume_parse_run",
    }:
        raise ValueError("matching Action requires three exact resource bindings")
    job = by_type["job_version"]
    review = by_type["matching_review"]
    resume = by_type["resume_parse_run"]
    if (
        job.resource_id != value.target_job_id
        or job.precondition != "exact_published_version_at_proposal"
        or resume.resource_id != value.resume_id
        or resume.precondition != "exact_succeeded_parse_run"
        or review.resource_id != "preview"
        or review.precondition != "derived_analysis_record_only"
        or review.version != validated_summary.algorithm_version
        or validated_summary.target_job_id != value.target_job_id
        or validated_summary.job_version_id != job.version
        or validated_summary.resume_id != value.resume_id
        or validated_summary.resume_parse_run_id != resume.version
        or canonical_digest(_REVIEW_DIGEST_DOMAIN, validated_summary)
        != review.content_hash
    ):
        raise ValueError("matching Action resources do not bind its review view")
    return MatchingActionResources(
        job_version_id=job.version,
        job_content_hash=job.content_hash,
        resume_parse_run_id=resume.version,
        resume_content_hash=resume.content_hash,
        algorithm_version=review.version,
        review_content_hash=review.content_hash,
    )


def validate_preparation_against_resources(
    preparation: BoundMatchPreparation,
    resources: MatchingActionResources,
    summary: dict[str, object],
) -> bool:
    expected = matching_create_resource_bindings(preparation, summary)
    expected_resources = validate_matching_action_resources(
        CreateMatchToolInput(
            target_job_id=preparation.target_job_id,
            resume_id=preparation.resume_id,
        ),
        expected,
        summary,
    )
    return expected_resources == resources


def matching_create_output(
    preparation: BoundMatchPreparation,
    result: MatchDetailResult,
) -> CreateMatchToolOutput:
    matched_skills = tuple(item.skill_name for item in result.matched_skills)
    missing_skills = tuple(item.skill_name for item in result.missing_skills)
    advantage_skills = tuple(item.skill_name for item in result.advantage_skills)
    return CreateMatchToolOutput(
        match_id=result.match_id,
        target_job_id=preparation.target_job_id,
        job_version_id=preparation.job_version_id,
        resume_id=preparation.resume_id,
        resume_parse_run_id=preparation.resume_parse_run_id,
        algorithm_version=preparation.algorithm_version,
        overall_score=result.overall_score,
        match_level=result.match_level,
        dimension_scores=MatchDimensionScores.model_validate(result.dimension_scores),
        matched_skill_count=len(matched_skills),
        missing_skill_count=len(missing_skills),
        advantage_skill_count=len(advantage_skills),
        matched_skills=matched_skills[:100],
        missing_skills=missing_skills[:100],
        advantage_skills=advantage_skills[:100],
        skills_truncated=any(
            len(items) > 100
            for items in (matched_skills, missing_skills, advantage_skills)
        ),
    )


__all__ = [
    "CreateMatchToolInput",
    "CreateMatchToolOutput",
    "MATCHING_CREATE_TOOL",
    "MatchCreateReviewSummary",
    "MatchDimensionScores",
    "MatchingActionResources",
    "matching_create_output",
    "matching_create_resource_bindings",
    "matching_create_safe_summary",
    "validate_matching_action_resources",
    "validate_preparation_against_resources",
]
