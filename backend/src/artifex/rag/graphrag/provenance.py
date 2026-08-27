"""Trace GraphRAG entities and relationships back to ARTIFEX knowledge."""

from __future__ import annotations

import json
from typing import Any

from artifex.rag.graphrag.exceptions import GraphRAGArtifactValidationError
from artifex.rag.graphrag.visualization import GraphRAGVisualizationService, _items, _row_value, _text
from artifex.rag.graphrag.workspace import GraphRAGWorkspace


def _unique(values: Any) -> list[str]:
    return list(dict.fromkeys(item for item in _items(values) if item))


class GraphRAGProvenanceService(GraphRAGVisualizationService):
    """Read-only provenance bridge for vendor artifacts and ARTIFEX sidecars."""

    @staticmethod
    def _documents(workspace: GraphRAGWorkspace) -> list[dict[str, Any]]:
        path = workspace.documents_path
        if not path.exists():
            return []
        documents: list[dict[str, Any]] = []
        for line in path.read_text(encoding="utf-8").splitlines():
            if line.strip():
                try:
                    documents.append(json.loads(line))
                except json.JSONDecodeError:
                    continue
        return documents

    @staticmethod
    def _metadata_by_document(workspace: GraphRAGWorkspace) -> dict[str, dict[str, Any]]:
        result: dict[str, dict[str, Any]] = {}
        for row in GraphRAGVisualizationService._metadata(workspace):
            document_id = _text(row.get("document_id") or row.get("id"))
            metadata = row.get("metadata")
            normalized = dict(metadata) if isinstance(metadata, dict) else {
                key: value for key, value in row.items() if key not in {"document_id", "id"}
            }
            if document_id:
                result[document_id] = normalized
        return result

    @staticmethod
    def _ids(metadata: dict[str, Any], plural: str, singular: str) -> list[str]:
        return _unique(metadata.get(plural, metadata.get(singular, [])))

    @staticmethod
    def _source_values(metadata: dict[str, Any]) -> list[dict[str, Any]]:
        source = metadata.get("sources", metadata.get("source", []))
        if isinstance(source, dict):
            return [source]
        if isinstance(source, list):
            return [item if isinstance(item, dict) else {"source_id": _text(item)} for item in source]
        return [{"source_id": item} for item in _unique(source)]

    def _bridge(
        self,
        workspace_id: str,
        *,
        entity_id: str | None = None,
        relationship_id: str | None = None,
    ) -> dict[str, Any]:
        workspace = self._workspace(workspace_id)
        entities = self._read_table(workspace, "entities")
        relationships = self._read_table(workspace, "relationships")
        text_units = self._read_table(workspace, "text_units")
        documents = self._documents(workspace)
        metadata_by_document = self._metadata_by_document(workspace)

        entity_by_id = {_text(_row_value(row, "id", "human_readable_id", "title")): row for row in entities}
        relation_by_id = {_text(_row_value(row, "id", "human_readable_id")): row for row in relationships}
        selected_entity = entity_by_id.get(entity_id or "")
        selected_relation = relation_by_id.get(relationship_id or "")
        if entity_id and selected_entity is None:
            raise GraphRAGArtifactValidationError(f"entity 不存在: {entity_id}")
        if relationship_id and selected_relation is None:
            raise GraphRAGArtifactValidationError(f"relationship 不存在: {relationship_id}")

        def relation_matches(row: dict[str, Any]) -> bool:
            if selected_relation is not None:
                return row is selected_relation or _text(_row_value(row, "id", "human_readable_id")) == relationship_id
            if selected_entity is None:
                return True
            selected = _text(_row_value(selected_entity, "id", "human_readable_id", "title"))
            return _text(row.get("source")) == selected or _text(row.get("target")) == selected

        selected_relationships = [row for row in relationships if relation_matches(row)]
        relation_ids = {_text(_row_value(row, "id", "human_readable_id")) for row in selected_relationships}

        def text_unit_matches(row: dict[str, Any]) -> bool:
            linked_relations = set(_unique(_row_value(row, "relationship_ids", "relationships", "relationship_id")))
            if linked_relations & relation_ids:
                return True
            linked_entities = set(_unique(_row_value(row, "entity_ids", "entities", "entity_id")))
            if entity_id and entity_id in linked_entities:
                return True
            if selected_relation is not None:
                needle = _text(selected_relation.get("description")).casefold()
                return bool(needle and needle in _text(row.get("text")).casefold())
            return False

        selected_text_units = [row for row in text_units if text_unit_matches(row)]
        document_ids: set[str] = set()
        for row in selected_text_units:
            document_ids.update(_unique(_row_value(row, "document_ids", "documents", "document_id")))
        if not document_ids:
            document_ids.update(
                _text(item.get("document_id"))
                for item in documents
                if set(_unique((item.get("metadata") or {}).get("relation_ids", []))) & relation_ids
            )
        selected_documents = [item for item in documents if _text(item.get("id")) in document_ids]

        knowledge_ids: set[str] = set()
        evidence_ids: set[str] = set()
        evidence: list[dict[str, Any]] = []
        sources: list[dict[str, Any]] = []
        for document in selected_documents:
            metadata = metadata_by_document.get(_text(document.get("id")), document.get("metadata") or {})
            knowledge_ids.update(self._ids(metadata, "knowledge_ids", "knowledge_id"))
            evidence_ids.update(self._ids(metadata, "evidence_ids", "evidence_id"))
            raw_evidence = metadata.get("evidence", [])
            if isinstance(raw_evidence, dict):
                raw_evidence = [raw_evidence]
            if isinstance(raw_evidence, list):
                evidence.extend(item if isinstance(item, dict) else {"id": _text(item)} for item in raw_evidence)
            sources.extend(self._source_values(metadata))
        evidence_by_id = {_text(item.get("id") or item.get("evidence_id")): item for item in evidence}
        evidence = [evidence_by_id.get(item, {"id": item}) for item in sorted(evidence_ids)]
        source_by_id = {_text(item.get("source_id") or item.get("id")): item for item in sources}
        sources = [source_by_id[item] for item in sorted(source_by_id) if item]

        def public_entity(row: dict[str, Any] | None) -> dict[str, Any] | None:
            if row is None:
                return None
            return {
                "id": _text(_row_value(row, "id", "human_readable_id")),
                "name": _text(_row_value(row, "title", "name", "id")),
                "type": _text(_row_value(row, "type", "entity_type")),
            }

        return {
            "entity": public_entity(selected_entity),
            "relationship": public_entity(selected_relation),
            "relationships": [
                {
                    "id": _text(_row_value(row, "id", "human_readable_id")),
                    "source": _text(row.get("source")),
                    "target": _text(row.get("target")),
                    "type": _text(_row_value(row, "relationship_type", "type", "human_readable_id"), "relationship"),
                    "confidence": _row_value(row, "confidence", "weight"),
                }
                for row in selected_relationships
            ],
            "text_units": [
                {
                    "id": _text(_row_value(row, "id", "human_readable_id")),
                    "text": _text(row.get("text")),
                    "document_ids": _unique(_row_value(row, "document_ids", "documents", "document_id")),
                }
                for row in selected_text_units
            ],
            "documents": [
                {
                    "id": _text(item.get("id")),
                    "title": _text(item.get("title")),
                    "text": _text(item.get("text")),
                    "metadata": metadata_by_document.get(_text(item.get("id")), item.get("metadata") or {}),
                }
                for item in selected_documents
            ],
            "knowledge_ids": sorted(knowledge_ids),
            "evidence_ids": sorted(evidence_ids),
            "evidence": evidence,
            "sources": sources,
        }

    def entity(self, workspace_id: str, entity_id: str) -> dict[str, Any]:
        return self._bridge(workspace_id, entity_id=entity_id)

    def relationship(self, workspace_id: str, relationship_id: str) -> dict[str, Any]:
        return self._bridge(workspace_id, relationship_id=relationship_id)


__all__ = ["GraphRAGProvenanceService"]
