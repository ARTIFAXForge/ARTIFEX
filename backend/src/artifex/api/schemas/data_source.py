from typing import Annotated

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


class DataSourceRead(BaseModel):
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
    items: list[DataSourceRead]
    page: int = Field(ge=1)
    page_size: int = Field(ge=1)
    total: int = Field(ge=0)
    has_next: bool
