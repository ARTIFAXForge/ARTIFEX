from datetime import datetime
from typing import Annotated, Any, Literal

from pydantic import AnyHttpUrl, BaseModel, ConfigDict, Field, StringConstraints

from artifex.models.data_source import DataSourceStatus, SourceType, TrustLevel


NonEmptyString = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1)]


class CreateDataSourceRequest(BaseModel):
    name: Annotated[
        str, StringConstraints(strip_whitespace=True, min_length=1, max_length=200)
    ]
    source_type: SourceType
    base_url: AnyHttpUrl | None = None
    license: Annotated[
        str | None, StringConstraints(strip_whitespace=True, min_length=1, max_length=100)
    ] = None
    trust_level: TrustLevel
    description: NonEmptyString | None = None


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


class DataSource(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    source_id: str
    name: str
    source_type: SourceType
    base_url: str | None = None
    license: str | None = None
    trust_level: TrustLevel
    description: str | None = None
    status: DataSourceStatus


class DataSourcePage(BaseModel):
    items: list[DataSource]
    page: int = Field(ge=1)
    page_size: int = Field(ge=1)
    total: int = Field(ge=0)
    has_next: bool


class DataSourceResponse(BaseModel):
    success: Literal[True]
    data: DataSource
    error: None
    meta: ApiMeta


class DataSourceListResponse(BaseModel):
    success: Literal[True]
    data: DataSourcePage
    error: None
    meta: ApiMeta


# Backwards-compatible name for internal callers.
DataSourceRead = DataSource
