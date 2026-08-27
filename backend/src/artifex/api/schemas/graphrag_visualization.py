from typing import Any

from pydantic import BaseModel, ConfigDict, Field
from artifex.api.schemas.common import StrictRequestModel


class GraphRAGQueryRequest(StrictRequestModel):
    query: str = Field(min_length=1, max_length=4000)
    version_id: str | None = Field(default=None, min_length=1, max_length=120)


class GraphRAGVisualizationResponse(BaseModel):
    model_config = ConfigDict(extra="allow")
    workspace_id: str
    stats: dict[str, int]
    nodes: list[dict[str, Any]]
    edges: list[dict[str, Any]]
