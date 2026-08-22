from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from artifex.api.schemas.data_source import ApiMeta


class HealthData(BaseModel):
    status: Literal["ok"]
    service: str
    version: str


class HealthResponse(BaseModel):
    success: Literal[True]
    data: HealthData
    error: None
    meta: ApiMeta


class DependencyHealthItem(BaseModel):
    model_config = ConfigDict(extra="allow")

    status: str
    latency_ms: float | None
    error: str | None = None
    model: str | None = None
    collections: int | None = Field(default=None, ge=0)
    transport: str | None = None
    profiles: dict[str, "DependencyHealthItem"] | None = None


class DependencyHealthData(BaseModel):
    status: Literal["ok", "unhealthy"]
    dependencies: dict[str, DependencyHealthItem]


class DependencyHealthResponse(BaseModel):
    success: Literal[True]
    data: DependencyHealthData
    error: None
    meta: ApiMeta


__all__ = [
    "DependencyHealthData",
    "DependencyHealthItem",
    "DependencyHealthResponse",
    "HealthData",
    "HealthResponse",
]
