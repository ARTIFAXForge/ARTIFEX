from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field

from artifex.api.schemas.common import StrictRequestModel
from artifex.api.schemas.data_source import ApiMeta


class SnapshotNode(BaseModel):
    model_config = ConfigDict(extra="allow")

    element_id: str | None = Field(
        default=None,
        description="节点在图数据库中的稳定标识，用于与 SnapshotEdge 的端点关联",
    )
    labels: list[str]
    properties: dict[str, Any]


class SnapshotEdge(BaseModel):
    model_config = ConfigDict(extra="allow")

    source_element_id: str
    target_element_id: str
    relationship_id: str
    rel_type: str
    properties: dict[str, Any]


class SnapshotStats(BaseModel):
    model_config = ConfigDict(extra="forbid")

    job_count: int = Field(ge=0)
    skill_count: int = Field(ge=0)
    field_count: int = Field(ge=0)
    evidence_count: int = Field(ge=0)
    source_count: int = Field(ge=0)
    edge_count: int | None = Field(default=None, ge=0)


class JobSkillEdge(BaseModel):
    model_config = ConfigDict(extra="forbid")

    relationship: dict[str, Any]
    skill: dict[str, Any]


class JobEvidenceEdge(BaseModel):
    model_config = ConfigDict(extra="forbid")

    evidence: dict[str, Any]
    source: dict[str, Any] | None


class JobGraphData(BaseModel):
    model_config = ConfigDict(extra="forbid")

    job: dict[str, Any]
    field: dict[str, Any] | None
    skills: list[JobSkillEdge]
    evidences: list[JobEvidenceEdge]


class FieldJobNode(BaseModel):
    model_config = ConfigDict(extra="allow")

    job_id: str
    name: str | None = None
    normalized_name: str | None = None
    field: str | None = None
    level: str | None = None
    status: str | None = None
    confidence: float | None = None
    version: int | None = None


class FieldSkillEdge(BaseModel):
    model_config = ConfigDict(extra="forbid")

    relationship: dict[str, Any]
    skill: dict[str, Any]


class FieldGraphData(BaseModel):
    model_config = ConfigDict(extra="forbid")

    field: dict[str, Any]
    jobs: list[dict[str, Any]]
    skill_edges: list[FieldSkillEdge]
    evidences_by_job: dict[str, list[JobEvidenceEdge]]


class SnapshotCreateRequest(StrictRequestModel):
    rebuild: bool = Field(
        default=False,
        description="是否在快照前先从 PostgreSQL 重建 Neo4j 业务图谱",
    )
    label: str | None = Field(
        default=None,
        max_length=200,
        description="可选的标签，便于人工识别快照用途",
    )


class SnapshotBuildResultData(BaseModel):
    model_config = ConfigDict(extra="forbid")

    snapshot_id: str
    job_count: int
    skill_count: int
    field_count: int
    evidence_count: int
    source_count: int
    edge_count: int
    created_at: datetime
    rebuild_performed: bool


class SnapshotExportData(BaseModel):
    model_config = ConfigDict(extra="forbid")

    snapshot_id: str
    label: str | None
    created_at: datetime
    nodes: list[SnapshotNode]
    edges: list[SnapshotEdge]
    stats: SnapshotStats


class JobGraphResponse(BaseModel):
    success: Literal[True]
    data: JobGraphData
    error: None
    meta: ApiMeta


class FieldGraphResponse(BaseModel):
    success: Literal[True]
    data: FieldGraphData
    error: None
    meta: ApiMeta


class SnapshotBuildResponse(BaseModel):
    success: Literal[True]
    data: SnapshotBuildResultData
    error: None
    meta: ApiMeta


class SnapshotExportResponse(BaseModel):
    success: Literal[True]
    data: SnapshotExportData
    error: None
    meta: ApiMeta


__all__ = [
    "FieldGraphData",
    "FieldGraphResponse",
    "FieldJobNode",
    "FieldSkillEdge",
    "JobEvidenceEdge",
    "JobGraphData",
    "JobGraphResponse",
    "JobSkillEdge",
    "SnapshotBuildResponse",
    "SnapshotBuildResultData",
    "SnapshotCreateRequest",
    "SnapshotExportData",
    "SnapshotExportResponse",
    "SnapshotEdge",
    "SnapshotNode",
    "SnapshotStats",
]
