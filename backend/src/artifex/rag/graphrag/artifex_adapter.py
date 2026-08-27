"""ARTIFEX-owned GraphRAG retrieval adapter."""

from __future__ import annotations

from time import perf_counter
from typing import Any

from artifex.rag.contracts import RelationType
from artifex.rag.graphrag.models import GraphRAGContext


_MAX_SEEDS_PER_KIND = 20
_ALLOWED_RELATION_TYPES = tuple(item.value for item in RelationType)


class Neo4jGraphExpander:
    def __init__(
        self,
        transaction: Any,
        *,
        max_hops: int = 2,
        max_paths: int = 100,
    ) -> None:
        if not 1 <= max_hops <= 2:
            raise ValueError("Graph expansion max_hops must be between 1 and 2")
        if not 1 <= max_paths <= 500:
            raise ValueError("Graph expansion max_paths must be between 1 and 500")
        self._transaction = transaction
        self._max_hops = max_hops
        self._max_paths = max_paths

    async def expand(
        self,
        *,
        workspace_id: str,
        entity_ids: list[str],
        relation_ids: list[str],
    ) -> tuple[tuple[dict[str, Any], ...], tuple[dict[str, Any], ...]]:
        entity_ids = list(dict.fromkeys(entity_ids))[:_MAX_SEEDS_PER_KIND]
        relation_ids = list(dict.fromkeys(relation_ids))[:_MAX_SEEDS_PER_KIND]
        if not entity_ids and not relation_ids:
            return (), ()
        result = await self._transaction.run(
            f"""
            MATCH path=(seed)-[path_relationships*1..{self._max_hops}]-(neighbor)
            WHERE seed.workspace_id = $workspace_id
              AND all(node IN nodes(path) WHERE node.workspace_id = $workspace_id)
              AND (
                coalesce(
                  seed.knowledge_entity_id,
                  seed.graph_entity_id
                ) IN $entity_ids
                OR any(
                  seed_relationship IN relationships(path)
                  WHERE coalesce(
                    seed_relationship.knowledge_relation_id,
                    seed_relationship.graph_edge_id
                  ) IN $relation_ids
                )
              )
              AND all(
                relationship IN relationships(path)
                WHERE relationship.workspace_id = $workspace_id
                  AND (
                    type(relationship) IN $allowed_relation_types
                    OR relationship.relation_type IN $allowed_relation_types
                  )
              )
            WITH path, length(path) AS hop_count
            ORDER BY hop_count
            RETURN
              [node IN nodes(path) | properties(node)] AS path_nodes,
              [relationship IN relationships(path) | {{
                properties: properties(relationship),
                relationship_type: type(relationship)
              }}] AS path_relationships,
              hop_count
            LIMIT $max_paths
            """,
            workspace_id=workspace_id,
            entity_ids=entity_ids,
            relation_ids=relation_ids,
            allowed_relation_types=list(_ALLOWED_RELATION_TYPES),
            max_paths=self._max_paths,
        )
        rows = await result.data()
        entities: dict[str, dict[str, Any]] = {}
        relationships: dict[str, dict[str, Any]] = {}
        for row in rows:
            hop_count = int(row.get("hop_count") or 0)
            for node in row.get("path_nodes", ()):
                props = self._properties(node)
                node_id = _graph_id(
                    props,
                    "knowledge_entity_id",
                    "graph_entity_id",
                    "id",
                )
                if node_id is None:
                    continue
                current = entities.get(node_id)
                if current is None or hop_count < int(current["hop_count"]):
                    entities[node_id] = {
                        "id": node_id,
                        "properties": props,
                        "hop_count": hop_count,
                    }
            for relationship in row.get("path_relationships", ()):
                wrapped = self._properties(relationship)
                props = self._properties(wrapped.get("properties", wrapped))
                relationship_type = wrapped.get("relationship_type")
                if relationship_type and "relationship_type" not in props:
                    props["relationship_type"] = relationship_type
                rel_id = _graph_id(
                    props,
                    "knowledge_relation_id",
                    "graph_edge_id",
                    "id",
                )
                if rel_id is None:
                    continue
                current = relationships.get(rel_id)
                if current is None or hop_count < int(current["hop_count"]):
                    relationships[rel_id] = {
                        "id": rel_id,
                        "properties": props,
                        "hop_count": hop_count,
                    }
        return (
            tuple(entities[item] for item in sorted(entities)),
            tuple(relationships[item] for item in sorted(relationships)),
        )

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

    async def resolve(
        self, *, workspace_id: str, evidence_ids: list[str]
    ) -> tuple[dict[str, Any], ...]:
        rows = await self._repository.get_many(
            workspace_id=workspace_id, evidence_ids=evidence_ids
        )
        output = []
        for evidence_id in evidence_ids:
            row = rows.get(evidence_id)
            if row is None:
                continue
            output.append(
                {
                    "evidence_id": evidence_id,
                    "source_id": getattr(row.source, "source_id", None),
                    "source_url": getattr(row.evidence, "source_url", None),
                    "document_id": getattr(row.document, "document_id", None),
                    "version_id": getattr(row.version, "version_id", None),
                }
            )
        return tuple(output)

    async def validate_graph_ids(
        self,
        *,
        workspace_id: str,
        entity_ids: list[str],
        relation_ids: list[str],
    ) -> Any:
        return await self._repository.validate_graph_ids(
            workspace_id=workspace_id,
            entity_ids=entity_ids,
            relation_ids=relation_ids,
        )


class ArtifexGraphRAGAdapter:
    name = "artifex"

    def __init__(
        self,
        evidence_retriever: Any,
        *,
        graph_expander: Neo4jGraphExpander | None = None,
        provenance_resolver: PostgresProvenanceResolver | None = None,
        reranker: Any | None = None,
        evidence_policy: Any | None = None,
        rerank_enabled: bool = False,
        candidate_k: int | None = None,
    ) -> None:
        self._evidence_retriever = evidence_retriever
        self._graph_expander = graph_expander
        self._provenance_resolver = provenance_resolver
        self._reranker = reranker
        self._evidence_policy = evidence_policy
        self._rerank_enabled = rerank_enabled
        self._candidate_k = candidate_k

    async def retrieve(
        self,
        *,
        workspace_id: str,
        query: str,
        top_k: int,
        version_id: str | None = None,
    ) -> GraphRAGContext:
        started = perf_counter()
        search = await self._evidence_retriever.search(
            workspace_id=workspace_id,
            query=query,
            top_k=max(top_k, self._candidate_k or top_k),
            version_id=version_id,
        )
        candidates = list(search.candidates)
        reranker_ms = 0.0
        rerank_degraded = False
        if self._rerank_enabled and self._reranker is not None and candidates:
            rerank_started = perf_counter()
            outcome = await self._reranker.rerank(
                query=query, candidates=candidates, top_k=top_k
            )
            candidates = list(outcome.candidates)
            reranker_ms = round((perf_counter() - rerank_started) * 1000, 2)
            rerank_degraded = bool(outcome.degraded)
        if self._evidence_policy is not None:
            candidates = self._evidence_policy.apply(
                candidates,
                workspace_id=workspace_id,
                top_k=top_k,
            )
        evidence = tuple(
            self._evidence_item(candidate) for candidate in candidates[:top_k]
        )
        entity_ids = [
            str(item["entity_id"]) for item in evidence if item.get("entity_id")
        ]
        relation_ids = [
            str(item["relation_id"]) for item in evidence if item.get("relation_id")
        ]
        graph_entities, graph_relationships = ((), ())
        graph_expansion = "disabled"
        graph_validation = "not_run"
        graph_error_type: str | None = None
        graph_expansion_ms = 0.0
        graph_validation_ms = 0.0
        if version_id is not None:
            # Neo4j is a current-state projection and cannot prove an exact
            # historical knowledge version.  Keep the authoritative evidence
            # results and skip unversioned expansion instead of leaking facts
            # from another version.
            graph_expansion = "skipped_for_version_filter"
        elif self._graph_expander is not None:
            try:
                graph_started = perf_counter()
                graph_entities, graph_relationships = await self._graph_expander.expand(
                    workspace_id=workspace_id,
                    entity_ids=entity_ids,
                    relation_ids=relation_ids,
                )
                graph_expansion_ms = round(
                    (perf_counter() - graph_started) * 1000,
                    2,
                )
                graph_expansion = "enabled"
                if self._provenance_resolver is None:
                    graph_entities, graph_relationships = (), ()
                    graph_validation = "unavailable"
                else:
                    validation_started = perf_counter()
                    validation = await self._provenance_resolver.validate_graph_ids(
                        workspace_id=workspace_id,
                        entity_ids=[str(item["id"]) for item in graph_entities],
                        relation_ids=[str(item["id"]) for item in graph_relationships],
                    )
                    graph_validation_ms = round(
                        (perf_counter() - validation_started) * 1000,
                        2,
                    )
                    graph_entities = tuple(
                        item
                        for item in graph_entities
                        if item["id"] in validation.entity_ids
                    )
                    graph_relationships = tuple(
                        item
                        for item in graph_relationships
                        if item["id"] in validation.relation_ids
                    )
                    graph_validation = "postgres_validated"
            except Exception as error:
                graph_entities, graph_relationships = (), ()
                graph_expansion = "degraded"
                graph_validation = "failed_closed"
                graph_error_type = type(error).__name__
        provenance = ()
        if self._provenance_resolver is not None:
            provenance = await self._provenance_resolver.resolve(
                workspace_id=workspace_id,
                evidence_ids=[item["evidence_id"] for item in evidence],
            )
        total_ms = round((perf_counter() - started) * 1000, 2)
        return GraphRAGContext(
            direct_evidence=evidence,
            graph_entities=graph_entities,
            graph_relationships=graph_relationships,
            provenance=provenance,
            retrieval_metadata={
                "backend": self.name,
                "degraded_mode": search.degraded_mode,
                "rerank_enabled": self._rerank_enabled,
                "rerank_degraded": rerank_degraded,
                "version_id": version_id,
                "graph_expansion": graph_expansion,
                "graph_validation": graph_validation,
                "graph_error_type": graph_error_type,
                "graph_entity_count": len(graph_entities),
                "graph_relationship_count": len(graph_relationships),
            },
            timing={
                "reranker_ms": reranker_ms,
                "graph_expansion_ms": graph_expansion_ms,
                "graph_validation_ms": graph_validation_ms,
                "total_retrieval_ms": total_ms,
                "request_total_ms": total_ms,
            },
        )

    @staticmethod
    def _evidence_item(candidate: Any) -> dict[str, Any]:
        row = candidate.row
        evidence = row.evidence
        entity = row.entity
        relation = row.relation
        return {
            "evidence_id": candidate.evidence_id,
            "text": getattr(evidence, "evidence_text", "") or "",
            "source_url": getattr(evidence, "source_url", None),
            "entity_id": getattr(entity, "entity_id", None),
            "relation_id": getattr(relation, "relation_id", None),
            "score": getattr(candidate, "rerank_score", None) or candidate.rrf_score,
        }


def _graph_id(properties: dict[str, Any], *keys: str) -> str | None:
    for key in keys:
        value = properties.get(key)
        if value is not None and str(value):
            return str(value)
    return None


__all__ = ["ArtifexGraphRAGAdapter", "Neo4jGraphExpander", "PostgresProvenanceResolver"]
