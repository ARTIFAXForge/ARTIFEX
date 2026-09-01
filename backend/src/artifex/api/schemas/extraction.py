from __future__ import annotations

from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, StringConstraints
from typing_extensions import Annotated

from artifex.api.schemas.common import NonEmptyString, StrictRequestModel
from artifex.api.schemas.data_source import ApiMeta
from artifex.models.enums import JobLevel
from artifex.models.extraction import ExtractionRevisionSource
from artifex.models.extraction import ExtractionStatus
from artifex.extraction.limits import (
    MAX_EXTRACTION_CATEGORY_CHARS,
    MAX_EXTRACTION_EVIDENCE_REFERENCES,
    MAX_EXTRACTION_EVIDENCE_TEXT_CHARS,
    MAX_EXTRACTION_IDENTIFIER_CHARS,
    MAX_EXTRACTION_MUTATION_REASON_CHARS,
    MAX_EXTRACTION_RESPONSIBILITIES,
    MAX_EXTRACTION_SCENARIOS,
    MAX_EXTRACTION_SKILL_NAME_CHARS,
    MAX_EXTRACTION_SKILLS,
    MAX_EXTRACTION_TEXT_CHARS,
    MAX_EXTRACTION_TITLE_CHARS,
    MAX_EXTRACTION_WARNING_CHARS,
    MAX_EXTRACTION_WARNINGS,
)


Confidence = Annotated[float, Field(ge=0, le=1)]
ExtractionIdentifier = Annotated[
    str,
    StringConstraints(
        strip_whitespace=True,
        min_length=1,
        max_length=MAX_EXTRACTION_IDENTIFIER_CHARS,
    ),
]
ExtractionContentText = Annotated[
    str,
    StringConstraints(
        strip_whitespace=True,
        min_length=1,
        max_length=MAX_EXTRACTION_TEXT_CHARS,
    ),
]
ExtractionEvidenceText = Annotated[
    str,
    StringConstraints(
        strip_whitespace=True,
        min_length=1,
        max_length=MAX_EXTRACTION_EVIDENCE_TEXT_CHARS,
    ),
]
ExtractionCategory = Annotated[
    str,
    StringConstraints(
        strip_whitespace=True,
        min_length=1,
        max_length=MAX_EXTRACTION_CATEGORY_CHARS,
    ),
]
ExtractionWarning = Annotated[
    str,
    StringConstraints(
        strip_whitespace=True,
        min_length=1,
        max_length=MAX_EXTRACTION_WARNING_CHARS,
    ),
]
ExtractionMutationReason = Annotated[
    str,
    StringConstraints(
        strip_whitespace=True,
        min_length=1,
        max_length=MAX_EXTRACTION_MUTATION_REASON_CHARS,
    ),
]


class ExtractionText(BaseModel):
    model_config = ConfigDict(extra="forbid")

    text: ExtractionContentText
    confidence: Confidence
    evidence_ids: list[ExtractionIdentifier] = Field(
        default_factory=list,
        max_length=MAX_EXTRACTION_EVIDENCE_REFERENCES,
    )
    evidence_texts: list[ExtractionEvidenceText] = Field(
        default_factory=list,
        max_length=MAX_EXTRACTION_EVIDENCE_REFERENCES,
    )


class ExtractionSkill(BaseModel):
    model_config = ConfigDict(extra="forbid")

    skill_id: ExtractionIdentifier
    name: Annotated[
        str,
        StringConstraints(
            strip_whitespace=True,
            min_length=1,
            max_length=MAX_EXTRACTION_SKILL_NAME_CHARS,
        ),
    ]
    required: bool
    weight: Confidence
    confidence: Confidence
    evidence_ids: list[ExtractionIdentifier] = Field(
        default_factory=list,
        max_length=MAX_EXTRACTION_EVIDENCE_REFERENCES,
    )
    evidence_texts: list[ExtractionEvidenceText] = Field(
        default_factory=list,
        max_length=MAX_EXTRACTION_EVIDENCE_REFERENCES,
    )
    ecosystem_evidence_ids: list[ExtractionIdentifier] = Field(
        default_factory=list,
        max_length=MAX_EXTRACTION_EVIDENCE_REFERENCES,
    )
    ecosystem_skill_candidate_ids: list[ExtractionIdentifier] = Field(
        default_factory=list,
        max_length=4,
    )
    category: ExtractionCategory | None = None


class ExtractionPayload(BaseModel):
    model_config = ConfigDict(extra="forbid")

    title: Annotated[
        str,
        StringConstraints(
            strip_whitespace=True,
            min_length=1,
            max_length=MAX_EXTRACTION_TITLE_CHARS,
        ),
    ]
    field: Annotated[
        str,
        StringConstraints(strip_whitespace=True, min_length=1, max_length=64),
    ]
    level: JobLevel
    definition: ExtractionText
    responsibilities: list[ExtractionText] = Field(
        max_length=MAX_EXTRACTION_RESPONSIBILITIES
    )
    application_scenarios: list[ExtractionText] = Field(
        max_length=MAX_EXTRACTION_SCENARIOS
    )
    skills: list[ExtractionSkill] = Field(max_length=MAX_EXTRACTION_SKILLS)
    overall_confidence: Confidence
    warnings: list[ExtractionWarning] = Field(max_length=MAX_EXTRACTION_WARNINGS)


class ExtractionRevisionData(BaseModel):
    model_config = ConfigDict(extra="forbid")

    job_id: str
    revision_id: str
    revision_no: int = Field(ge=1)
    source: ExtractionRevisionSource
    parent_revision_id: str | None = None
    restored_from_revision_id: str | None = None
    run_id: str | None = None
    created_by: str | None = None
    created_at: datetime
    change_reason: str | None = None
    payload: ExtractionPayload
    schema_version: str
    normalizer_version: str
    diff_version: str
    payload_digest: str = Field(min_length=64, max_length=64)
    source_revision_id: str | None = None
    source_content_digest: str | None = None
    diff_from_previous: dict[str, Any] | None = None
    diff_summary: str


class ExtractionRevisionMetadata(BaseModel):
    model_config = ConfigDict(extra="forbid")

    job_id: str
    revision_id: str
    revision_no: int = Field(ge=1)
    source: ExtractionRevisionSource
    parent_revision_id: str | None = None
    restored_from_revision_id: str | None = None
    run_id: str | None = None
    created_by: str | None = None
    created_at: datetime
    change_reason: str | None = None
    schema_version: str
    normalizer_version: str
    diff_version: str
    payload_digest: str = Field(min_length=64, max_length=64)
    source_revision_id: str | None = None
    source_content_digest: str | None = None
    diff_from_previous: dict[str, Any] | None = None
    diff_summary: str


class ExtractionRevisionPage(BaseModel):
    items: list[ExtractionRevisionMetadata]
    page: int = Field(ge=1)
    page_size: int = Field(ge=1, le=100)
    total: int = Field(ge=0)
    has_next: bool


class ExtractionCurrentResponse(BaseModel):
    success: Literal[True]
    data: ExtractionRevisionData
    error: None
    meta: ApiMeta


class VisibleEvidenceExcerpt(BaseModel):
    model_config = ConfigDict(extra="forbid")

    evidence_id: NonEmptyString
    segment_id: NonEmptyString
    text_span: str
    source_text: str


class VisibleEvidenceClaim(BaseModel):
    model_config = ConfigDict(extra="forbid")

    claim_type: Literal[
        "title",
        "field",
        "level",
        "definition",
        "responsibility",
        "skill",
        "scenario",
    ]
    text: NonEmptyString
    requirement_type: Literal["required", "preferred"] | None = None
    evidence: list[VisibleEvidenceExcerpt]


class VisibleEvidenceData(BaseModel):
    model_config = ConfigDict(extra="forbid")

    claims: list[VisibleEvidenceClaim]


class VisibleEvidenceResponse(BaseModel):
    success: Literal[True]
    data: VisibleEvidenceData
    error: None
    meta: ApiMeta


class ExtractionRevisionResponse(BaseModel):
    success: Literal[True]
    data: ExtractionRevisionData
    error: None
    meta: ApiMeta


class ExtractionRevisionListResponse(BaseModel):
    success: Literal[True]
    data: ExtractionRevisionPage
    error: None
    meta: ApiMeta


class ExtractionRunListItem(BaseModel):
    model_config = ConfigDict(extra="forbid")

    extraction_id: str
    job_id: str | None
    job_number: str | None
    job_name: str
    source_name: str
    status: ExtractionStatus
    model_name: str
    prompt_version: str
    schema_version: str
    input_tokens: int | None
    output_tokens: int | None
    latency_ms: int | None
    error_message: str | None
    created_at: datetime
    finished_at: datetime | None


class ExtractionRunPage(BaseModel):
    model_config = ConfigDict(extra="forbid")

    items: list[ExtractionRunListItem]
    page: int = Field(ge=1)
    page_size: int = Field(ge=1, le=100)
    total: int = Field(ge=0)
    has_next: bool


class ExtractionRunListResponse(BaseModel):
    success: Literal[True]
    data: ExtractionRunPage
    error: None
    meta: ApiMeta


class ExtractionRunClearResult(BaseModel):
    deleted_count: int = Field(ge=0)
    deleted_at: datetime


class ExtractionRunClearResponse(BaseModel):
    success: Literal[True]
    data: ExtractionRunClearResult
    error: None
    meta: ApiMeta


class ExtractionMutationRequest(StrictRequestModel):
    payload: ExtractionPayload
    reason: ExtractionMutationReason


class ExtractionMutationData(BaseModel):
    changed: bool
    current: ExtractionRevisionData
    revision: ExtractionRevisionData | None


class ExtractionMutationResponse(BaseModel):
    success: Literal[True]
    data: ExtractionMutationData
    error: None
    meta: ApiMeta


class ExtractionRestoreRequest(StrictRequestModel):
    reason: ExtractionMutationReason | None = None


__all__ = [
    "ExtractionCurrentResponse",
    "ExtractionMutationData",
    "ExtractionMutationRequest",
    "ExtractionMutationResponse",
    "ExtractionPayload",
    "ExtractionRestoreRequest",
    "ExtractionRunListItem",
    "ExtractionRunListResponse",
    "ExtractionRunPage",
    "ExtractionRunClearResponse",
    "ExtractionRunClearResult",
    "ExtractionRevisionData",
    "ExtractionRevisionListResponse",
    "ExtractionRevisionMetadata",
    "ExtractionRevisionResponse",
    "ExtractionRevisionPage",
    "ExtractionSkill",
    "ExtractionText",
    "VisibleEvidenceClaim",
    "VisibleEvidenceData",
    "VisibleEvidenceExcerpt",
    "VisibleEvidenceResponse",
]
