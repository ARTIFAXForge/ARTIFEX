from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime

from artifex.models.base import DEFAULT_WORKSPACE_ID


@dataclass(frozen=True, slots=True)
class GraphSource:
    source_id: str
    name: str
    source_type: str
    trust_level: str
    status: str
    raw_posting_id: str
    external_id: str
    source_url: str | None

    def to_cypher_parameters(self) -> dict[str, object]:
        return {
            "source_id": self.source_id,
            "name": self.name,
            "source_type": self.source_type,
            "trust_level": self.trust_level,
            "status": self.status,
            "raw_posting_id": self.raw_posting_id,
            "external_id": self.external_id,
            "source_url": self.source_url,
        }


@dataclass(frozen=True, slots=True)
class GraphEvidence:
    evidence_id: str
    segment_id: str
    text_span: str
    source_text: str
    source_order: int
    confidence: float
    extractor_version: str
    source: GraphSource

    def to_cypher_parameters(self) -> dict[str, object]:
        return {
            "evidence_id": self.evidence_id,
            "segment_id": self.segment_id,
            "text_span": self.text_span,
            "source_text": self.source_text,
            "source_order": self.source_order,
            "confidence": self.confidence,
            "extractor_version": self.extractor_version,
            "source": self.source.to_cypher_parameters(),
        }


@dataclass(frozen=True, slots=True)
class GraphSkillRelation:
    edge_id: str
    skill_id: str
    name: str
    normalized_name: str
    category: str
    description: str | None
    status: str
    requirement_type: str
    weight: float
    confidence: float
    evidences: tuple[GraphEvidence, ...]

    def to_cypher_parameters(self) -> dict[str, object]:
        return {
            "edge_id": self.edge_id,
            "skill_id": self.skill_id,
            "name": self.name,
            "normalized_name": self.normalized_name,
            "category": self.category,
            "description": self.description,
            "status": self.status,
            "requirement_type": self.requirement_type,
            "weight": self.weight,
            "confidence": self.confidence,
            "evidence_ids": [evidence.evidence_id for evidence in self.evidences],
            "evidences": [
                evidence.to_cypher_parameters() for evidence in self.evidences
            ],
        }


@dataclass(frozen=True, slots=True)
class JobGraphProjection:
    job_id: str
    job_version_id: str
    version: int
    normalized_name: str
    job_name: str
    definition: str
    field: str
    level: str
    status: str
    confidence: float
    published_at: datetime | None
    skills: tuple[GraphSkillRelation, ...]
    workspace_id: str = DEFAULT_WORKSPACE_ID
    projection_revision: int | None = None

    def to_cypher_parameters(self) -> dict[str, object]:
        return {
            "workspace_id": self.workspace_id,
            "job": {
                "job_id": self.job_id,
                "job_version_id": self.job_version_id,
                "version": self.version,
                "normalized_name": self.normalized_name,
                "name": self.job_name,
                "definition": self.definition,
                "field": self.field,
                "level": self.level,
                "status": self.status,
                "confidence": self.confidence,
                "published_at": (
                    self.published_at.isoformat()
                    if self.published_at is not None
                    else None
                ),
                "projection_revision": self.projection_revision or self.version,
            },
            "skills": [skill.to_cypher_parameters() for skill in self.skills],
        }


__all__ = [
    "GraphEvidence",
    "GraphSkillRelation",
    "GraphSource",
    "JobGraphProjection",
]
