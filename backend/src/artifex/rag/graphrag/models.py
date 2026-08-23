"""ARTIFEX-owned contracts for the GraphRAG projection boundary."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from enum import StrEnum
from hashlib import sha256
import json
from typing import Any


class KnowledgeClass(StrEnum):
    FOUNDATIONAL = "foundational"
    DYNAMIC = "dynamic"
    PROJECT = "project"


@dataclass(frozen=True, slots=True)
class GraphRAGDocument:
    id: str
    title: str
    text: str
    knowledge_class: KnowledgeClass
    workspace_id: str | None = None
    knowledge_id: str | None = None
    version_id: str | None = None
    entity_ids: tuple[str, ...] = ()
    relation_ids: tuple[str, ...] = ()
    evidence_ids: tuple[str, ...] = ()
    source_ids: tuple[str, ...] = ()
    confidence: float | None = None
    creation_date: datetime | None = None
    metadata: dict[str, Any] = field(default_factory=dict)


def projection_hash(document: GraphRAGDocument) -> str:
    """Return a stable hash for the content and traceability of a document."""
    payload = {
        "title": document.title,
        "text": document.text,
        "knowledge_class": document.knowledge_class.value,
        "version_id": document.version_id,
        "entity_ids": sorted(document.entity_ids),
        "relation_ids": sorted(document.relation_ids),
        "evidence_ids": sorted(document.evidence_ids),
    }
    return sha256(json.dumps(payload, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode("utf-8")).hexdigest()


__all__ = ["GraphRAGDocument", "KnowledgeClass", "projection_hash"]
