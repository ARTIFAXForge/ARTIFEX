"""Reviewed contract for scheduling one published Job graph projection."""

from __future__ import annotations

from hashlib import sha256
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
from artifex.models.enums import ReviewStatus
from artifex.storage.postgres.jobs import JobDetailRow


_JOB_GRAPH_SOURCE_DIGEST_DOMAIN = "artifex.graphs.generate-job.source.v1"

BoundedIdentifier = Annotated[
    str,
    StringConstraints(
        strip_whitespace=True,
        min_length=1,
        max_length=200,
        pattern=r"^[A-Za-z0-9][A-Za-z0-9_.:-]*$",
    ),
]
BoundedJobName = Annotated[
    str,
    StringConstraints(strip_whitespace=True, min_length=1, max_length=300),
]


class GenerateJobGraphToolInput(StrictContract):
    """Server resolves the mutable Job ID to its exact published version."""

    job_id: BoundedIdentifier


class GenerateJobGraphToolOutput(StrictContract):
    """Receipt for a durable projection request, not a claim of Neo4j success."""

    event_id: BoundedIdentifier
    job_id: BoundedIdentifier
    job_version_id: BoundedIdentifier
    status: Literal["queued"] = "queued"
    effect: Literal["queue_job_graph_projection"] = "queue_job_graph_projection"


class JobGraphSkillSnapshot(StrictContract):
    relation_id: BoundedIdentifier
    skill_id: BoundedIdentifier
    requirement_type: str
    weight: str
    confidence: str
    evidence_ids: tuple[BoundedIdentifier, ...]


class JobGraphSourceSnapshot(StrictContract):
    job_id: BoundedIdentifier
    job_version_id: BoundedIdentifier
    version: int = Field(ge=1)
    published_version: int = Field(ge=1)
    job_name: BoundedJobName
    normalized_name: BoundedJobName
    field: str
    level: str
    job_status: ReviewStatus
    review_status: ReviewStatus
    definition_sha256: Annotated[
        str,
        StringConstraints(pattern=r"^[0-9a-f]{64}$"),
    ]
    confidence: str
    extraction_revision_id: BoundedIdentifier | None = None
    extraction_revision_no: int | None = Field(default=None, ge=1)
    skills: tuple[JobGraphSkillSnapshot, ...]


class JobGraphGenerateReviewSummary(StrictContract):
    job_id: BoundedIdentifier
    job_version_id: BoundedIdentifier
    job_name: BoundedJobName
    version: int = Field(ge=1)
    review_status: ReviewStatus
    skill_count: int = Field(ge=0)
    extraction_revision_id: BoundedIdentifier | None = None
    extraction_revision_no: int | None = Field(default=None, ge=1)
    effect: Literal["queue_job_graph_projection"] = "queue_job_graph_projection"


class JobGraphActionResources(StrictContract):
    job_version_id: BoundedIdentifier
    job_content_hash: Annotated[
        str,
        StringConstraints(pattern=r"^[0-9a-f]{64}$"),
    ]


class _ApprovalOnlyGraphHandler:
    async def invoke(self, value, *, context):  # pragma: no cover - safety tripwire
        del value, context
        raise RuntimeError(
            "graphs.generate_job@1 must execute through the approved Action port"
        )


JOB_GRAPH_GENERATE_TOOL = RegisteredTool(
    spec=build_tool_spec(
        name="graphs.generate_job",
        version="1",
        description=(
            "Queue regeneration of the Neo4j projection for one exact published "
            "JobVersion. The Tool writes only a transactional outbox request; "
            "the existing GraphSyncWorker performs the external graph write."
        ),
        input_model=GenerateJobGraphToolInput,
        output_model=GenerateJobGraphToolOutput,
        required_permissions=(Permission.KNOWLEDGE_REBUILD,),
        allowed_modes=(SupervisionMode.ASK_ME,),
        allowed_decision_sources=(DecisionSource.HUMAN, DecisionSource.AI),
        risk_level=RiskLevel.R2,
        impact_class="job_graph_projection_enqueue",
        side_effect_kind=SideEffectKind.LOCAL_TRANSACTION,
        idempotency=IdempotencyStrategy.INVOCATION_KEY,
        provider_idempotency_required=False,
        reconciliation=ReconciliationStrategy.LOOKUP_BY_IDEMPOTENCY_KEY,
        concurrency=ToolConcurrency.SERIAL,
        timeout_seconds=15,
        max_calls_per_run=3,
        redaction_policy=RedactionPolicy.SAFE_PROJECTION_V1,
    ),
    handler=_ApprovalOnlyGraphHandler(),
    risk_classifier=DeclaredRiskClassifier(),
)


def job_graph_source_snapshot(detail: JobDetailRow) -> JobGraphSourceSnapshot:
    job = detail.job
    version = detail.version
    if job.published_version is None:
        raise ValueError("Job has no published version")
    return JobGraphSourceSnapshot(
        job_id=job.job_id,
        job_version_id=version.job_version_id,
        version=version.version,
        published_version=job.published_version,
        job_name=version.job_name,
        normalized_name=job.normalized_name,
        field=job.field,
        level=job.level,
        job_status=job.status,
        review_status=version.review_status,
        definition_sha256=sha256(version.definition.encode("utf-8")).hexdigest(),
        confidence=str(version.confidence),
        extraction_revision_id=job.current_extraction_revision_id,
        extraction_revision_no=job.extraction_revision_no,
        skills=tuple(
            JobGraphSkillSnapshot(
                relation_id=item.job_version_skill_id,
                skill_id=item.skill_id,
                requirement_type=item.requirement_type,
                weight=str(item.weight),
                confidence=str(item.confidence),
                evidence_ids=tuple(
                    sorted(evidence.evidence_id for evidence in item.evidences)
                ),
            )
            for item in sorted(
                version.skills,
                key=lambda relation: (
                    relation.requirement_type,
                    relation.skill_id,
                    relation.job_version_skill_id,
                ),
            )
        ),
    )


def job_graph_generate_safe_summary(detail: JobDetailRow) -> dict[str, object]:
    snapshot = job_graph_source_snapshot(detail)
    return JobGraphGenerateReviewSummary(
        job_id=snapshot.job_id,
        job_version_id=snapshot.job_version_id,
        job_name=snapshot.job_name,
        version=snapshot.version,
        review_status=snapshot.review_status,
        skill_count=len(snapshot.skills),
        extraction_revision_id=snapshot.extraction_revision_id,
        extraction_revision_no=snapshot.extraction_revision_no,
    ).model_dump(mode="json")


def job_graph_generate_resource_bindings(
    detail: JobDetailRow,
    summary: dict[str, object],
) -> tuple[ResourceBinding, ...]:
    snapshot = job_graph_source_snapshot(detail)
    validated = JobGraphGenerateReviewSummary.model_validate(summary)
    if (
        validated.job_id != snapshot.job_id
        or validated.job_version_id != snapshot.job_version_id
        or validated.job_name != snapshot.job_name
        or validated.version != snapshot.version
        or validated.review_status != snapshot.review_status
        or validated.skill_count != len(snapshot.skills)
        or validated.extraction_revision_id != snapshot.extraction_revision_id
        or validated.extraction_revision_no != snapshot.extraction_revision_no
    ):
        raise ValueError("Job graph review does not match its source snapshot")
    return (
        ResourceBinding(
            resource_type="job_version",
            resource_id=snapshot.job_id,
            version=snapshot.job_version_id,
            content_hash=canonical_digest(
                _JOB_GRAPH_SOURCE_DIGEST_DOMAIN,
                snapshot,
            ),
            precondition="exact_published_job_version_at_proposal",
        ),
    )


def validate_job_graph_action_resources(
    value: GenerateJobGraphToolInput,
    bindings: tuple[ResourceBinding, ...],
    summary: dict[str, object],
) -> JobGraphActionResources:
    validated = JobGraphGenerateReviewSummary.model_validate(summary)
    if len(bindings) != 1:
        raise ValueError("Job graph Action requires one exact JobVersion binding")
    binding = bindings[0]
    if (
        binding.resource_type != "job_version"
        or binding.resource_id != value.job_id
        or binding.resource_id != validated.job_id
        or binding.version != validated.job_version_id
        or binding.precondition != "exact_published_job_version_at_proposal"
    ):
        raise ValueError("Job graph Action does not bind its reviewed JobVersion")
    return JobGraphActionResources(
        job_version_id=binding.version,
        job_content_hash=binding.content_hash,
    )


def validate_current_job_graph_source(
    detail: JobDetailRow,
    resources: JobGraphActionResources,
    summary: dict[str, object],
) -> bool:
    expected_bindings = job_graph_generate_resource_bindings(detail, summary)
    expected = validate_job_graph_action_resources(
        GenerateJobGraphToolInput(job_id=detail.job.job_id),
        expected_bindings,
        summary,
    )
    return expected == resources


__all__ = [
    "GenerateJobGraphToolInput",
    "GenerateJobGraphToolOutput",
    "JOB_GRAPH_GENERATE_TOOL",
    "JobGraphActionResources",
    "JobGraphGenerateReviewSummary",
    "job_graph_generate_resource_bindings",
    "job_graph_generate_safe_summary",
    "job_graph_source_snapshot",
    "validate_current_job_graph_source",
    "validate_job_graph_action_resources",
]
