from __future__ import annotations

from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, StringConstraints
from typing_extensions import Annotated

from artifex.api.schemas.data_source import ApiMeta
from artifex.models.enums import JobLevel
from artifex.models.extraction import ExtractionRevisionSource


NonEmptyString = Annotated[
    str,
    StringConstraints(strip_whitespace=True, min_length=1),
]
Confidence = Annotated[float, Field(ge=0, le=1)]


class ExtractionText(BaseModel):
    model_config = ConfigDict(extra="forbid")

    text: NonEmptyString
    confidence: Confidence = 1.0
    evidence_ids: list[NonEmptyString] = Field(default_factory=list)


class ExtractionSkill(BaseModel):
    model_config = ConfigDict(extra="forbid")

    skill_id: NonEmptyString
    name: NonEmptyString
    required: bool = True
    weight: Confidence = 1.0
    confidence: Confidence = 1.0
    evidence_ids: list[NonEmptyString] = Field(min_length=1)
    category: NonEmptyString | None = None


class ExtractionPayload(BaseModel):
    model_config = ConfigDict(extra="forbid")

    title: NonEmptyString
    field: Annotated[
        str,
        StringConstraints(strip_whitespace=True, min_length=1, max_length=64),
    ]
    level: JobLevel
    definition: ExtractionText
    responsibilities: list[ExtractionText] = Field(default_factory=list)
    application_scenarios: list[ExtractionText] = Field(default_factory=list)
    skills: list[ExtractionSkill] = Field(default_factory=list)
    overall_confidence: Confidence = 1.0
    warnings: list[NonEmptyString] = Field(default_factory=list)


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


class ExtractionMutationRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    payload: ExtractionPayload
    reason: NonEmptyString


class ExtractionMutationData(BaseModel):
    changed: bool
    current: ExtractionRevisionData
    revision: ExtractionRevisionData | None = None


class ExtractionMutationResponse(BaseModel):
    success: Literal[True]
    data: ExtractionMutationData
    error: None
    meta: ApiMeta


class ExtractionRestoreRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    reason: NonEmptyString | None = None


__all__ = [
    "ExtractionCurrentResponse",
    "ExtractionMutationData",
    "ExtractionMutationRequest",
    "ExtractionMutationResponse",
    "ExtractionPayload",
    "ExtractionRestoreRequest",
    "ExtractionRevisionData",
    "ExtractionRevisionListResponse",
    "ExtractionRevisionMetadata",
    "ExtractionRevisionResponse",
    "ExtractionRevisionPage",
    "ExtractionSkill",
    "ExtractionText",
]
