"""ARTIFEX-owned GraphRAG retrieval adapter."""

from __future__ import annotations

from time import perf_counter
from typing import Any

from artifex.rag.graphrag.models import GraphRAGContext


class Neo4jGraphExpander:
    def __init__(self, transaction: Any, *, max_hops: int = 1) -> None:
        self._transaction = transaction
        self._max_hops = max(1, min(max_hops, 2))

    async def expand(self, *, workspace_id: str, entity_ids: list[str], relation_ids: list[str]) -> tuple[tuple[dict[str, Any], ...], tuple[dict[str, Any], ...]]:
        if not entity_ids and not relation_ids:
            return (), ()
        result = await self._transaction.run(
            """
            MATCH (n)-[r]-(m)
            WHERE n.workspace_id = $workspace_id
              AND m.workspace_id = $workspace_id
              AND (n.knowledge_entity_id IN $entity_ids OR r.knowledge_relation_id IN $relation_ids)
            RETURN n, properties(r) AS relationship_properties, type(r) AS relationship_type, m
            LIMIT 200
            """,
            workspace_id=workspace_id,
            entity_ids=entity_ids,
            relation_ids=relation_ids,
        )
        rows = await result.data()
        entities: dict[str, dict[str, Any]] = {}
        relationships: dict[str, dict[str, Any]] = {}
        for row in rows:
            for key in ("n", "m"):
                node = row.get(key)
                if node is not None:
                    props = self._properties(node)
                    node_id = str(props.get("knowledge_entity_id") or props.get("graph_entity_id") or props.get("id"))
                    entities[node_id] = {"id": node_id, "properties": props}
            relationship = row.get("relationship_properties")
            if relationship is not None:
                props = self._properties(relationship)
                relationship_type = row.get("relationship_type")
                if relationship_type and "relationship_type" not in props:
                    props["relationship_type"] = relationship_type
                rel_id = str(props.get("knowledge_relation_id") or props.get("graph_edge_id") or props.get("id"))
                relationships[rel_id] = {"id": rel_id, "properties": props}
        return tuple(entities.values()), tuple(relationships.values())

    @staticmethod
    def _properties(value: Any) -> dict[str, Any]:
        """Convert Neo4j Node/Relationship values without iterating keys as pairs."""
        private_properties = getattr(value, "_properties", None)
        if isinstance(private_properties, dict):
            return dict(private_properties)
        items = getattr(value, "items", None)
        if callable(items):
            return dict(items())
        keys = getattr(value, "keys", None)
        if callable(keys):
            return {key: value[key] for key in keys()}
        raise TypeError(
            f"unsupported Neo4j value type: {type(value).__name__} value={value!r}"
        )


class PostgresProvenanceResolver:
    def __init__(self, repository: Any) -> None:
        self._repository = repository

    async def resolve(self, *, workspace_id: str, evidence_ids: list[str]) -> tuple[dict[str, Any], ...]:
        rows = await self._repository.get_many(workspace_id=workspace_id, evidence_ids=evidence_ids)
        output = []
        for evidence_id in evidence_ids:
            row = rows.get(evidence_id)
            if row is None:
                continue
            output.append({"evidence_id": evidence_id, "source_id": getattr(row.source, "source_id", None), "source_url": getattr(row.evidence, "source_url", None), "document_id": getattr(row.document, "document_id", None), "version_id": getattr(row.version, "version_id", None)})
        return tuple(output)


class ArtifexGraphRAGAdapter:
    name = "artifex"

    def __init__(self, evidence_retriever: Any, *, graph_expander: Neo4jGraphExpander | None = None, provenance_resolver: PostgresProvenanceResolver | None = None, reranker: Any | None = None, rerank_enabled: bool = False, max_hops: int = 1) -> None:
        self._evidence_retriever = evidence_retriever
        self._graph_expander = graph_expander
        self._provenance_resolver = provenance_resolver
        self._reranker = reranker
        self._rerank_enabled = rerank_enabled
        self._max_hops = max_hops

    async def retrieve(self, *, workspace_id: str, query: str, top_k: int) -> GraphRAGContext:
        started = perf_counter()
        search = await self._evidence_retriever.search(workspace_id=workspace_id, query=query, top_k=top_k)
        candidates = list(search.candidates)
        reranker_ms = 0.0
        rerank_degraded = False
        if self._rerank_enabled and self._reranker is not None and candidates:
            rerank_started = perf_counter()
            outcome = await self._reranker.rerank(query=query, candidates=candidates, top_k=top_k)
            candidates = list(outcome.candidates)
            reranker_ms = round((perf_counter() - rerank_started) * 1000, 2)
            rerank_degraded = bool(outcome.degraded)
        evidence = tuple(self._evidence_item(candidate) for candidate in candidates[:top_k])
        entity_ids = [str(item["entity_id"]) for item in evidence if item.get("entity_id")]
        relation_ids = [str(item["relation_id"]) for item in evidence if item.get("relation_id")]
        graph_entities, graph_relationships = ((), ())
        if self._graph_expander is not None:
            graph_entities, graph_relationships = await self._graph_expander.expand(workspace_id=workspace_id, entity_ids=entity_ids, relation_ids=relation_ids)
        provenance = ()
        if self._provenance_resolver is not None:
            provenance = await self._provenance_resolver.resolve(workspace_id=workspace_id, evidence_ids=[item["evidence_id"] for item in evidence])
        total_ms = round((perf_counter() - started) * 1000, 2)
        return GraphRAGContext(
            direct_evidence=evidence,
            graph_entities=graph_entities,
            graph_relationships=graph_relationships,
            provenance=provenance,
            retrieval_metadata={"backend": self.name, "degraded_mode": search.degraded_mode, "rerank_enabled": self._rerank_enabled, "rerank_degraded": rerank_degraded},
            timing={"reranker_ms": reranker_ms, "total_retrieval_ms": total_ms, "request_total_ms": total_ms},
        )

    @staticmethod
    def _evidence_item(candidate: Any) -> dict[str, Any]:
        row = candidate.row
        evidence = row.evidence
        entity = row.entity
        relation = row.relation
        return {"evidence_id": candidate.evidence_id, "text": getattr(evidence, "evidence_text", "") or "", "source_url": getattr(evidence, "source_url", None), "entity_id": getattr(entity, "entity_id", None), "relation_id": getattr(relation, "relation_id", None), "score": getattr(candidate, "rerank_score", None) or candidate.rrf_score}


__all__ = ["ArtifexGraphRAGAdapter", "Neo4jGraphExpander", "PostgresProvenanceResolver"]
