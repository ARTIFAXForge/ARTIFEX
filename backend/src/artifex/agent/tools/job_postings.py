"""Reviewed contract for importing bounded JD payloads through Agent Actions."""

from __future__ import annotations

from datetime import datetime
from hashlib import sha256
from typing import Annotated, Literal

from pydantic import AnyHttpUrl, Field, StringConstraints, model_validator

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
from artifex.ingestion.import_limits import (
    MAX_IMPORT_EXTERNAL_ID_CHARS,
    MAX_IMPORT_ITEMS,
    MAX_IMPORT_SOURCE_ID_CHARS,
    MAX_RAW_JOB_DESCRIPTION_CHARS,
)
from artifex.models.data_source import DataSourceStatus, SourceType, TrustLevel
from artifex.models.import_task import TaskStatus


_SOURCE_REVIEW_DIGEST_DOMAIN = "artifex.job-postings.import.source-review.v1"

BoundedIdentifier = Annotated[
    str,
    StringConstraints(
        strip_whitespace=True,
        min_length=1,
        max_length=MAX_IMPORT_SOURCE_ID_CHARS,
        pattern=r"^[A-Za-z0-9][A-Za-z0-9_.:-]*$",
    ),
]
BoundedExternalId = Annotated[
    str,
    StringConstraints(
        strip_whitespace=True,
        min_length=1,
        max_length=MAX_IMPORT_EXTERNAL_ID_CHARS,
    ),
]
RawJobDescription = Annotated[
    str,
    StringConstraints(
        strip_whitespace=True,
        min_length=1,
        max_length=MAX_RAW_JOB_DESCRIPTION_CHARS,
    ),
]
BoundedSourceName = Annotated[
    str,
    StringConstraints(strip_whitespace=True, min_length=1, max_length=200),
]
BoundedCompany = Annotated[
    str,
    StringConstraints(strip_whitespace=True, min_length=1, max_length=300),
]


class JobPostingImportItemInput(StrictContract):
    """One raw JD. Missing source identity is derived from the content hash."""

    external_id: BoundedExternalId | None = None
    raw_jd: RawJobDescription
    company: BoundedCompany | None = None
    url: AnyHttpUrl | None = None
    published_at: datetime | None = None

    @model_validator(mode="after")
    def reject_url_credentials(self) -> JobPostingImportItemInput:
        if self.url is not None and (
            self.url.username is not None or self.url.password is not None
        ):
            raise ValueError("JD source URL cannot contain credentials")
        return self


class ImportJobPostingsToolInput(StrictContract):
    """Canonical input accepted by ``job_postings.import@1``."""

    source_id: BoundedIdentifier
    items: tuple[JobPostingImportItemInput, ...] = Field(
        min_length=1,
        max_length=MAX_IMPORT_ITEMS,
    )


class ImportJobPostingsToolOutput(StrictContract):
    """Safe receipt projection; raw JD content is intentionally excluded."""

    task_id: BoundedIdentifier
    status: TaskStatus
    accepted_count: int = Field(ge=0)
    rejected_count: int = Field(ge=0)
    submitted_count: int = Field(ge=1, le=20)
    effect: Literal["create_job_postings_import_task"] = (
        "create_job_postings_import_task"
    )


class JobPostingImportItemReview(StrictContract):
    external_id: BoundedExternalId
    content_sha256: Annotated[str, StringConstraints(pattern=r"^[0-9a-f]{64}$")]
    character_count: int = Field(ge=1, le=100_000)
    company: BoundedCompany | None = None
    has_url: bool
    published_at: datetime | None = None


class JobPostingImportSourceReview(StrictContract):
    source_id: BoundedIdentifier
    name: BoundedSourceName
    source_type: SourceType
    trust_level: TrustLevel
    status: DataSourceStatus
    updated_at: datetime


class JobPostingsImportReviewSummary(StrictContract):
    """Bounded decision view that never copies raw JD text."""

    source: JobPostingImportSourceReview
    submitted_count: int = Field(ge=1, le=20)
    total_character_count: int = Field(ge=1, le=2_000_000)
    items: tuple[JobPostingImportItemReview, ...] = Field(
        min_length=1,
        max_length=20,
    )
    effect: Literal["create_job_postings_import_task"] = (
        "create_job_postings_import_task"
    )


class JobPostingsImportActionResources(StrictContract):
    source_id: BoundedIdentifier
    source_version: str
    source_content_hash: Annotated[
        str,
        StringConstraints(pattern=r"^[0-9a-f]{64}$"),
    ]


class _ApprovalOnlyImportHandler:
    async def invoke(self, value, *, context):  # pragma: no cover - safety tripwire
        del value, context
        raise RuntimeError(
            "job_postings.import@1 must execute through the approved Action port"
        )


JOB_POSTINGS_IMPORT_TOOL = RegisteredTool(
    spec=build_tool_spec(
        name="job_postings.import",
        version="1",
        description=(
            "Create one durable JD import task for one existing Workspace data "
            "source. Raw JD text is cleaned in the transaction and extracted "
            "later by the existing ImportWorker after a formal approval decision."
        ),
        input_model=ImportJobPostingsToolInput,
        output_model=ImportJobPostingsToolOutput,
        required_permissions=(Permission.DATA_MANAGE,),
        allowed_modes=(SupervisionMode.ASK_ME,),
        allowed_decision_sources=(DecisionSource.HUMAN, DecisionSource.AI),
        risk_level=RiskLevel.R2,
        impact_class="job_postings_import_task_create",
        side_effect_kind=SideEffectKind.LOCAL_TRANSACTION,
        idempotency=IdempotencyStrategy.INVOCATION_KEY,
        provider_idempotency_required=False,
        reconciliation=ReconciliationStrategy.LOOKUP_BY_IDEMPOTENCY_KEY,
        concurrency=ToolConcurrency.SERIAL,
        timeout_seconds=30,
        max_calls_per_run=3,
        redaction_policy=RedactionPolicy.SAFE_PROJECTION_V1,
    ),
    handler=_ApprovalOnlyImportHandler(),
    risk_classifier=DeclaredRiskClassifier(),
)


def resolved_external_id(item: JobPostingImportItemInput) -> str:
    """Return stable source identity without asking the model to compute a hash."""

    if item.external_id is not None:
        return item.external_id
    digest = sha256(item.raw_jd.encode("utf-8")).hexdigest()
    return f"agent_jd_{digest[:24]}"


def job_postings_import_safe_summary(
    value: ImportJobPostingsToolInput,
    *,
    source_id: str,
    source_name: str,
    source_type: str,
    trust_level: str,
    source_status: str,
    source_updated_at: datetime,
) -> dict[str, object]:
    """Build a review projection from trusted source metadata and input hashes."""

    summary = JobPostingsImportReviewSummary(
        source=JobPostingImportSourceReview(
            source_id=source_id,
            name=source_name,
            source_type=source_type,
            trust_level=trust_level,
            status=source_status,
            updated_at=source_updated_at,
        ),
        submitted_count=len(value.items),
        total_character_count=sum(len(item.raw_jd) for item in value.items),
        items=tuple(
            JobPostingImportItemReview(
                external_id=resolved_external_id(item),
                content_sha256=sha256(item.raw_jd.encode("utf-8")).hexdigest(),
                character_count=len(item.raw_jd),
                company=item.company,
                has_url=item.url is not None,
                published_at=item.published_at,
            )
            for item in value.items
        ),
    )
    return summary.model_dump(mode="json")


def job_postings_import_resource_bindings(
    summary: dict[str, object],
) -> tuple[ResourceBinding, ...]:
    validated = JobPostingsImportReviewSummary.model_validate(summary)
    source = validated.source
    return (
        ResourceBinding(
            resource_type="data_source",
            resource_id=source.source_id,
            version=source.updated_at.isoformat(),
            content_hash=canonical_digest(_SOURCE_REVIEW_DIGEST_DOMAIN, source),
            precondition="exact_workspace_data_source_at_proposal",
        ),
    )


def validate_job_postings_import_action_resources(
    value: ImportJobPostingsToolInput,
    bindings: tuple[ResourceBinding, ...],
    summary: dict[str, object],
) -> JobPostingsImportActionResources:
    validated = JobPostingsImportReviewSummary.model_validate(summary)
    if validated.submitted_count != len(value.items):
        raise ValueError("JD import review count does not match canonical input")
    expected_items = tuple(
        JobPostingImportItemReview(
            external_id=resolved_external_id(item),
            content_sha256=sha256(item.raw_jd.encode("utf-8")).hexdigest(),
            character_count=len(item.raw_jd),
            company=item.company,
            has_url=item.url is not None,
            published_at=item.published_at,
        )
        for item in value.items
    )
    if validated.items != expected_items or validated.total_character_count != sum(
        len(item.raw_jd) for item in value.items
    ):
        raise ValueError("JD import review items do not match canonical input")
    if len(bindings) != 1:
        raise ValueError("JD import Action requires one exact data-source binding")
    binding = bindings[0]
    source = validated.source
    expected_hash = canonical_digest(_SOURCE_REVIEW_DIGEST_DOMAIN, source)
    if (
        binding.resource_type != "data_source"
        or binding.resource_id != value.source_id
        or binding.resource_id != source.source_id
        or binding.version != source.updated_at.isoformat()
        or binding.content_hash != expected_hash
        or binding.precondition != "exact_workspace_data_source_at_proposal"
    ):
        raise ValueError("JD import Action does not bind its reviewed data source")
    return JobPostingsImportActionResources(
        source_id=source.source_id,
        source_version=binding.version,
        source_content_hash=binding.content_hash,
    )


def validate_current_import_source(
    value: ImportJobPostingsToolInput,
    resources: JobPostingsImportActionResources,
    current_summary: dict[str, object],
) -> bool:
    expected = job_postings_import_resource_bindings(current_summary)
    current = validate_job_postings_import_action_resources(
        value,
        expected,
        current_summary,
    )
    return current == resources


__all__ = [
    "ImportJobPostingsToolInput",
    "ImportJobPostingsToolOutput",
    "JOB_POSTINGS_IMPORT_TOOL",
    "JobPostingImportItemInput",
    "JobPostingsImportActionResources",
    "JobPostingsImportReviewSummary",
    "job_postings_import_resource_bindings",
    "job_postings_import_safe_summary",
    "resolved_external_id",
    "validate_current_import_source",
    "validate_job_postings_import_action_resources",
]
