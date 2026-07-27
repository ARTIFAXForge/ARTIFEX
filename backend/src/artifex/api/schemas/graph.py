from __future__ import annotations

from datetime import datetime
from enum import StrEnum
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field

from artifex.api.schemas.data_source import ApiMeta
from artifex.api.schemas.field import FieldCode
from artifex.models.enums import ReviewStatus


class GraphView(StrEnum):
    SKILL = "skill"
    TECHNOLOGY_STACK = "technology-stack"
    INDUSTRY = "industry"
    SCENARIO = "scenario"


class GraphLevel(StrEnum):
    JOB = "job"
    STACK = "stack"
    SKILL = "skill"
    SKILL_POINT = "skill_point"


class GraphExportFormat(StrEnum):
    JSON = "json"
    GRAPHML = "graphml"
    CSV = "csv"


class GraphNode(BaseModel):
    node_id: str
    node_type: Literal[
        "job",
        "skill",
        "responsibility",
        "industry",
        "technology_stack",
        "application_scenario",
        "evidence",
    ]
    label: str
    properties: dict[str, Any] = Field(default_factory=dict)


class GraphEdge(BaseModel):
    source: str
    target: str
    edge_id: str
    edge_type: Literal[
        "requires_skill",
        "prefers_skill",
        "has_responsibility",
        "belongs_to_industry",
        "belongs_to_stack",
        "used_in_scenario",
        "prerequisite_of",
        "similar_to",
        "emerged_from",
        "changed_to",
        "supported_by",
        "recommends_resource",
    ]
    properties: dict[str, Any] = Field(default_factory=dict)


class Graph(BaseModel):
    model_config = ConfigDict(extra="forbid")

    graph_id: str | None = None
    snapshot_id: str | None = None
    graph_version: str | None = None
    schema_version: str | None = None
    job_id: str | None = None
    field: FieldCode | None = None
    view: GraphView | None = None
    level: GraphLevel | None = None
    nodes: list[GraphNode]
    edges: list[GraphEdge]
    legend: dict[str, str] = Field(default_factory=dict)


class CreateGraphSnapshotRequest(BaseModel):
    field: FieldCode
    source_ids: list[str]
    include_statuses: list[ReviewStatus] = Field(default_factory=list)
    snapshot_note: str | None = None


class GraphSnapshotCreated(BaseModel):
    snapshot_id: str
    status: Literal["succeeded"]


class GraphExport(BaseModel):
    snapshot_id: str
    format: GraphExportFormat
    download_url: str
    expires_at: datetime


class GraphResponse(BaseModel):
    success: Literal[True]
    data: Graph
    error: None
    meta: ApiMeta


class GraphSnapshotCreatedResponse(BaseModel):
    success: Literal[True]
    data: GraphSnapshotCreated
    error: None
    meta: ApiMeta


class GraphExportResponse(BaseModel):
    success: Literal[True]
    data: GraphExport
    error: None
    meta: ApiMeta


__all__ = [
    "CreateGraphSnapshotRequest",
    "Graph",
    "GraphEdge",
    "GraphExport",
    "GraphExportFormat",
    "GraphExportResponse",
    "GraphLevel",
    "GraphNode",
    "GraphResponse",
    "GraphSnapshotCreated",
    "GraphSnapshotCreatedResponse",
    "GraphView",
]
