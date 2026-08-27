from datetime import datetime

from artifex.api.schemas.common import StrictRequestModel
from pydantic import AliasChoices, BaseModel, ConfigDict, Field


class GraphEvidenceData(BaseModel):
    model_config = ConfigDict(extra="forbid")

    evidence_id: str
    text: str
    excerpt: str
    source_name: str | None = None
    source_id: str | None = None
    source_url: str | None = None
    published_at: datetime | None = None
    collected_at: datetime | None = None
    created_at: datetime | None = None


class EvidenceSearchRequest(StrictRequestModel):
    workspace_id: str = Field(min_length=1)
    query: str = Field(min_length=1)
    top_k: int = Field(default=20, ge=1, le=100)
    version_id: str | None = None
    retrieval_mode: str = Field(default="hybrid", validation_alias=AliasChoices("retrieval_mode", "mode"), pattern="^(sparse|dense|hybrid)$")


class EvidenceDebugSearchRequest(StrictRequestModel):
    workspace_id: str = Field(min_length=1)
    query: str = Field(min_length=1)
    top_k: int = Field(default=20, ge=1, le=100)
    version_id: str | None = None
    retrieval_mode: str = Field(
        default="hybrid",
        validation_alias=AliasChoices("retrieval_mode", "mode"),
        pattern="^(sparse|dense|hybrid)$",
    )
    include_content: bool = False


class EvidenceSource(BaseModel):
    model_config = ConfigDict(extra="forbid")

    source_id: str
    source_type: str
    url: str


class EvidenceRetrievalMetadata(BaseModel):
    model_config = ConfigDict(extra="forbid")

    sparse_rank: int | None = None
    sparse_score: float | None = None
    dense_rank: int | None = None
    dense_score: float | None = None
    rrf_rank: int | None = None
    rrf_score: float | None = None
    rerank_raw_score: float | None = None
    rerank_rank: int | None = None
    rerank_score: float | None = None
    final_rank: int | None = None
    policy: dict[str, object] | None = None


class EvidenceSearchResult(BaseModel):
    model_config = ConfigDict(extra="forbid")

    evidence_id: str
    knowledge_id: str
    entity_id: str | None = None
    relation_id: str | None = None
    version_id: str
    content: str
    confidence: float
    source: EvidenceSource
    retrieval: EvidenceRetrievalMetadata | None = None
    created_at: datetime | None = None
    published_at: datetime | None = None
    policy_score: float | None = None


class EvidenceSearchData(BaseModel):
    model_config = ConfigDict(extra="forbid")

    query: str
    results: list[EvidenceSearchResult]
    retrieval_mode: str | None = None
    degraded_mode: str | None = None


class EvidenceDetailData(EvidenceSearchResult):
    locator: dict


__all__ = [
    "EvidenceDetailData",
    "EvidenceRetrievalMetadata",
    "EvidenceSearchData",
    "EvidenceDebugSearchRequest",
    "EvidenceSearchRequest",
    "EvidenceSearchResult",
    "EvidenceSource",
    "GraphEvidenceData",
]
