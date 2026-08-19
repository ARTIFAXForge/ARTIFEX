from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, StringConstraints, model_validator

from artifex.api.schemas.data_source import ApiMeta
from artifex.models.enums import ReviewStatus


FieldCode = Annotated[
    str,
    StringConstraints(
        strip_whitespace=True,
        min_length=1,
        max_length=64,
        pattern=r"^[a-z][a-z0-9_]*$",
    ),
]
DisplayName = Annotated[
    str,
    StringConstraints(strip_whitespace=True, min_length=1, max_length=100),
]
Description = Annotated[
    str,
    StringConstraints(strip_whitespace=True, min_length=1),
]


class CreateOccupationFieldRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    code: FieldCode
    display_name: DisplayName
    description: Description | None = None


class UpdateOccupationFieldRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    display_name: DisplayName | None = None
    description: Description | None = None

    @model_validator(mode="after")
    def validate_non_empty_patch(self) -> "UpdateOccupationFieldRequest":
        if not self.model_fields_set:
            raise ValueError("至少提供一个要修改的字段")
        if "display_name" in self.model_fields_set and self.display_name is None:
            raise ValueError("display_name 不能为 null")
        return self


class OccupationField(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    code: FieldCode
    display_name: str
    description: str | None
    status: ReviewStatus


class OccupationFieldPage(BaseModel):
    items: list[OccupationField]
    page: int = Field(ge=1)
    page_size: int = Field(ge=1)
    total: int = Field(ge=0)
    has_next: bool


class OccupationFieldResponse(BaseModel):
    success: Literal[True]
    data: OccupationField
    error: None
    meta: ApiMeta


class OccupationFieldListResponse(BaseModel):
    success: Literal[True]
    data: OccupationFieldPage
    error: None
    meta: ApiMeta


__all__ = [
    "CreateOccupationFieldRequest",
    "FieldCode",
    "OccupationField",
    "OccupationFieldListResponse",
    "OccupationFieldPage",
    "OccupationFieldResponse",
    "UpdateOccupationFieldRequest",
]
