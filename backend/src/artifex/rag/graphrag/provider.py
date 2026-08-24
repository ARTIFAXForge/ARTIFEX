"""Knowledge-to-document providers.

The provider is the only layer that knows how PostgreSQL knowledge facts are
assembled.  GraphRAG itself receives only :class:`GraphRAGDocument` values.
"""

from __future__ import annotations

from dataclasses import replace
import logging
from typing import Protocol

from artifex.rag.graphrag.models import GraphRAGDocument, KnowledgeClass, projection_hash

logger = logging.getLogger(__name__)


class KnowledgeProjectionProvider(Protocol):
    async def list_documents(self, workspace_id: str | None = None) -> list[GraphRAGDocument]: ...


class DynamicKnowledgeProjectionProvider:
    def __init__(self, repository: object, *, max_evidence_per_document: int = 5, max_evidence_chars: int = 800) -> None:
        if max_evidence_per_document < 1 or max_evidence_chars < 1:
            raise ValueError("evidence limits must be positive")
        self._repository = repository
        self._max_evidence = max_evidence_per_document
        self._max_chars = max_evidence_chars

    async def list_documents(self, workspace_id: str | None = None) -> list[GraphRAGDocument]:
        logger.info("graphrag_projection_started", extra={"workspace_id": workspace_id})
        rows = await self._repository.list_current_accepted_knowledge(workspace_id=workspace_id)
        documents: list[GraphRAGDocument] = []
        for row in rows:
            if row.get("status") in {"rejected", "pending", "review", "deleted", "superseded"}:
                continue
            evidence = sorted(row["evidence"], key=lambda item: (-float(item.get("trust_score", 0)), item["evidence_id"]))[:self._max_evidence]
            evidence_ids = tuple(item["evidence_id"] for item in evidence)
            source_ids = tuple(dict.fromkeys(item["source_id"] for item in evidence if item.get("source_id")))
            subject = row["source_entity_name"]
            relation = row["relation_type"]
            target = row["target_entity_name"]
            evidence_text = "\n".join(str(item["evidence_text"])[:self._max_chars] for item in evidence)
            text = (f"Knowledge Class: dynamic\nSubject: {subject}\nRelation: {relation}\nObject: {target}\n"
                    f"Evidence:\n{evidence_text}").strip()
            evidence_payload = [
                {"id": item["evidence_id"], "content": item["evidence_text"], "source_url": item.get("source_url"), "source_id": item.get("source_id")}
                for item in evidence
            ]
            source_payload = [
                {"source_id": item["source_id"], "url": item.get("source_url")}
                for item in evidence if item.get("source_id")
            ]
            provenance_metadata = {
                "knowledge_ids": [row["document_id"]], "evidence_ids": list(evidence_ids),
                "source_ids": list(source_ids), "evidence": evidence_payload, "sources": source_payload,
            }
            document = GraphRAGDocument(
                id=f"graphrag:dynamic:{row['relation_id']}:{row['version_id']}",
                title=f"{subject} {relation} {target}", text=text,
                knowledge_class=KnowledgeClass.DYNAMIC, workspace_id=row["workspace_id"],
                knowledge_id=row["document_id"], version_id=row["version_id"],
                entity_ids=tuple(sorted((row["source_entity_id"], row["target_entity_id"]))),
                relation_ids=(row["relation_id"],), evidence_ids=evidence_ids, source_ids=source_ids,
                confidence=float(row["confidence"]), creation_date=row.get("created_at"),
                metadata={"workspace_id": row["workspace_id"], "knowledge_class": "dynamic",
                          "knowledge_id": row["document_id"], "version_id": row["version_id"],
                          "entity_ids": sorted((row["source_entity_id"], row["target_entity_id"])),
                          "relation_ids": [row["relation_id"]], "evidence_ids": list(evidence_ids),
                          "source_ids": list(source_ids), "confidence": float(row["confidence"]),
                          **provenance_metadata},
            )
            documents.append(replace(document, metadata={**document.metadata, "projection_hash": projection_hash(document)}))
        logger.info("graphrag_projection_completed", extra={"workspace_id": workspace_id, "document_count": len(documents)})
        return documents


__all__ = ["DynamicKnowledgeProjectionProvider", "KnowledgeProjectionProvider"]
