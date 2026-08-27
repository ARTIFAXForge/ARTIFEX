from typing import Annotated, Literal

from pydantic import BaseModel, Field, StringConstraints, model_validator

from artifex.api.schemas.common import StrictRequestModel
from artifex.api.schemas.data_source import ApiMeta
from artifex.models.enums import ReviewStatus, SkillCategory
from artifex.ontology.skill_limits import (
    MAX_SKILL_ALIASES,
    MAX_SKILL_DESCRIPTION_CHARS,
    MAX_SKILL_IDENTIFIER_CHARS,
    MAX_SKILL_MERGE_REASON_CHARS,
    MAX_SKILL_MERGE_SOURCES,
    MAX_SKILL_NAME_CHARS,
)


SkillName = Annotated[
    str,
    StringConstraints(
        strip_whitespace=True,
        min_length=1,
        max_length=MAX_SKILL_NAME_CHARS,
    ),
]
SkillIdentifier = Annotated[
    str,
    StringConstraints(
        strip_whitespace=True,
        min_length=1,
        max_length=MAX_SKILL_IDENTIFIER_CHARS,
    ),
]
SkillDescription = Annotated[
    str,
    StringConstraints(
        strip_whitespace=True,
        min_length=1,
        max_length=MAX_SKILL_DESCRIPTION_CHARS,
    ),
]
SkillMergeReason = Annotated[
    str,
    StringConstraints(
        strip_whitespace=True,
        min_length=1,
        max_length=MAX_SKILL_MERGE_REASON_CHARS,
    ),
]


class SkillQuery(BaseModel):
    page: int = Field(default=1, ge=1)
    page_size: int = Field(default=20, ge=1, le=100)
    keyword: str | None = None
    category: SkillCategory | None = None
    status: ReviewStatus | None = None


class SkillItem(BaseModel):
    skill_id: str
    skill_name: str
    normalized_name: str
    category: SkillCategory
    description: str | None = None
    aliases: list[str] = Field(default_factory=list)
    status: ReviewStatus
    merged_into_skill_id: str | None


class SkillListData(BaseModel):
    items: list[SkillItem]
    page: int = Field(ge=1)
    page_size: int = Field(ge=1)
    total: int = Field(ge=0)
    has_next: bool


class SkillListResponse(BaseModel):
    success: Literal[True]
    data: SkillListData
    error: None
    meta: ApiMeta


class CreateSkillRequest(StrictRequestModel):
    skill_name: SkillName
    category: SkillCategory
    description: SkillDescription | None = None
    aliases: list[SkillName] = Field(
        default_factory=list,
        max_length=MAX_SKILL_ALIASES,
        json_schema_extra={"uniqueItems": True},
    )

    @model_validator(mode="after")
    def validate_unique_aliases(self) -> "CreateSkillRequest":
        if len(set(self.aliases)) != len(self.aliases):
            raise ValueError("aliases must be unique")
        return self


class SkillMutationData(BaseModel):
    skill_id: str
    status: ReviewStatus


class SkillMutationResponse(BaseModel):
    success: Literal[True]
    data: SkillMutationData
    error: None
    meta: ApiMeta


class MergeSkillsRequest(StrictRequestModel):
    target_skill_id: SkillIdentifier
    merged_skill_ids: list[SkillIdentifier] = Field(
        min_length=1,
        max_length=MAX_SKILL_MERGE_SOURCES,
        json_schema_extra={"uniqueItems": True},
    )
    reason: SkillMergeReason

    @model_validator(mode="after")
    def validate_distinct_skills(self) -> "MergeSkillsRequest":
        if len(set(self.merged_skill_ids)) != len(self.merged_skill_ids):
            raise ValueError("merged_skill_ids must be unique")
        if self.target_skill_id in self.merged_skill_ids:
            raise ValueError("target_skill_id must not appear in merged_skill_ids")
        return self


class MergeSkillsData(BaseModel):
    target_skill_id: str
    merged_skill_ids: list[str] = Field(
        min_length=1,
        json_schema_extra={"uniqueItems": True},
    )
    status: Literal["succeeded"]
    migrated_alias_count: int = Field(ge=0)
    migrated_relation_count: int = Field(ge=0)
    migrated_evidence_count: int = Field(ge=0)
    collapsed_relation_count: int = Field(ge=0)


class MergeSkillsResponse(BaseModel):
    success: Literal[True]
    data: MergeSkillsData
    error: None
    meta: ApiMeta


__all__ = [
    "CreateSkillRequest",
    "MergeSkillsData",
    "MergeSkillsRequest",
    "MergeSkillsResponse",
    "SkillItem",
    "SkillListData",
    "SkillListResponse",
    "SkillMutationData",
    "SkillMutationResponse",
    "SkillQuery",
]
