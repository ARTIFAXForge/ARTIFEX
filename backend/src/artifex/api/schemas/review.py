from datetime import datetime
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, StringConstraints

from artifex.api.schemas.data_source import ApiMeta
from artifex.models.enums import (
    ReviewAction,
    ReviewResourceType,
    ReviewStatus,
)


NonEmptyString = Annotated[
    str,
    StringConstraints(strip_whitespace=True, min_length=1),
]
ActorId = Annotated[
    str,
    StringConstraints(strip_whitespace=True, min_length=1, max_length=200),
]


class ReviewItem(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    resource_type: ReviewResourceType
    resource_id: str
    title: str
    status: ReviewStatus
    created_at: datetime
    allowed_actions: list[ReviewAction]


class ReviewItemPage(BaseModel):
    items: list[ReviewItem]
    page: int = Field(ge=1)
    page_size: int = Field(ge=1, le=100)
    total: int = Field(ge=0)
    has_next: bool


class ReviewItemListResponse(BaseModel):
    success: Literal[True]
    data: ReviewItemPage
    error: None
    meta: ApiMeta


class ReviewTransitionRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    action: ReviewAction
    expected_status: ReviewStatus
    actor_id: ActorId
    note: NonEmptyString | None = None


class ReviewTransitionData(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    resource_type: ReviewResourceType
    resource_id: str
    action: ReviewAction
    from_status: ReviewStatus
    status: ReviewStatus
    allowed_actions: list[ReviewAction]
    audit_id: str


class ReviewTransitionResponse(BaseModel):
    success: Literal[True]
    data: ReviewTransitionData
    error: None
    meta: ApiMeta


__all__ = [
    "ReviewItem",
    "ReviewItemListResponse",
    "ReviewItemPage",
    "ReviewTransitionData",
    "ReviewTransitionRequest",
    "ReviewTransitionResponse",
]
