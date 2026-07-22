from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field

from artifex.api.schemas.data_source import ApiMeta


class AuditLogItem(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    audit_id: str
    actor_type: str | None
    actor_id: str | None
    action: str
    resource_type: str
    resource_id: str
    before_data: dict[str, Any] | None
    after_data: dict[str, Any] | None
    request_id: str | None
    created_at: datetime


class AuditLogPage(BaseModel):
    items: list[AuditLogItem]
    page: int = Field(ge=1)
    page_size: int = Field(ge=1, le=100)
    total: int = Field(ge=0)
    has_next: bool


class AuditLogListResponse(BaseModel):
    success: Literal[True]
    data: AuditLogPage
    error: None
    meta: ApiMeta


__all__ = ["AuditLogItem", "AuditLogListResponse", "AuditLogPage"]
