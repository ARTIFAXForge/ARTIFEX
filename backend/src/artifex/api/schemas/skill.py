from datetime import datetime
from typing import Annotated, Any, Literal

from pydantic import BaseModel, ConfigDict, Field, StringConstraints, model_validator

from artifex.models.enums import ReviewStatus, SkillCategory


NonEmptyString = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1)]
SkillName = Annotated[
    str, StringConstraints(strip_whitespace=True, min_length=1, max_length=200)
]


class CreateSkillRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    skill_name: SkillName
    category: SkillCategory
    description: NonEmptyString | None = None
    aliases: list[SkillName] = Field(default_factory=list)

    @model_validator(mode="after")
    def validate_unique_aliases(self) -> "CreateSkillRequest":
        normalized = [alias.casefold() for alias in self.aliases]
        if len(normalized) != len(set(normalized)):
            raise ValueError("aliases 不能包含重复项")
        return self


class MergeSkillsRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    target_skill_id: NonEmptyString
    merged_skill_ids: list[NonEmptyString] = Field(min_length=1)
    reason: NonEmptyString

    @model_validator(mode="after")
    def validate_merge_ids(self) -> "MergeSkillsRequest":
        if len(self.merged_skill_ids) != len(set(self.merged_skill_ids)):
            raise ValueError("merged_skill_ids 不能包含重复项")
        if self.target_skill_id in self.merged_skill_ids:
            raise ValueError("merged_skill_ids 不能包含 target_skill_id")
        return self


class ApiMeta(BaseModel):
    request_id: str
    timestamp: datetime


class ApiError(BaseModel):
    code: str
    message: str
    details: list[dict[str, Any]] | None = None


class ErrorResponse(BaseModel):
    success: Literal[False]
    data: None
    error: ApiError
    meta: ApiMeta


class Skill(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    skill_id: str
    skill_name: str
    normalized_name: str
    category: SkillCategory
    description: str | None = None
    aliases: list[str] = Field(default_factory=list)
    status: ReviewStatus
    merged_into_skill_id: str | None = None


class SkillPage(BaseModel):
    items: list[Skill]
    page: int = Field(ge=1)
    page_size: int = Field(ge=1)
    total: int = Field(ge=0)
    has_next: bool


class SkillMutation(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    skill_id: str
    status: ReviewStatus


class MergeSkillsResult(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    target_skill_id: str
    merged_skill_ids: list[str] = Field(min_length=1)
    status: Literal["succeeded"]
    migrated_alias_count: int = Field(ge=0)
    migrated_relation_count: int = Field(ge=0)
    migrated_evidence_count: int = Field(ge=0)
    collapsed_relation_count: int = Field(ge=0)


class SkillListResponse(BaseModel):
    success: Literal[True]
    data: SkillPage
    error: None
    meta: ApiMeta


class SkillMutationResponse(BaseModel):
    success: Literal[True]
    data: SkillMutation
    error: None
    meta: ApiMeta


class MergeSkillsResponse(BaseModel):
    success: Literal[True]
    data: MergeSkillsResult
    error: None
    meta: ApiMeta


SkillRead = Skill
