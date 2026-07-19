from typing import Annotated, Literal

from pydantic import BaseModel, Field, StringConstraints

from artifex.api.schemas.data_source import ApiMeta
from artifex.models.enums import ReviewStatus


NonEmptyString = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1)]


class PublishJobRequest(BaseModel):
    version: int = Field(ge=1)
    reviewer: Annotated[
        str,
        StringConstraints(strip_whitespace=True, min_length=1, max_length=200),
    ]
    review_note: NonEmptyString | None = None


class PublishedJob(BaseModel):
    job_id: str
    status: Literal[ReviewStatus.PUBLISHED]
    published_version: int = Field(ge=1)


class PublishJobResponse(BaseModel):
    success: Literal[True]
    data: PublishedJob
    error: None
    meta: ApiMeta


__all__ = ["PublishJobRequest", "PublishJobResponse", "PublishedJob"]
