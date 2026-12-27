"""Sparse retrieval over authoritative dynamic-knowledge evidence."""

from __future__ import annotations

from dataclasses import dataclass

from sqlalchemy import and_, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import aliased

from artifex.models.knowledge_store import (
    EntityEvidence,
    KnowledgeDocument,
    KnowledgeEntity,
    KnowledgeRelation,
    KnowledgeSource,
    KnowledgeVersion,
)
from artifex.rag.telemetry import RetrievalTelemetry
from artifex.rag.contracts import RelationType


@dataclass(frozen=True)
class EvidenceRow:
    evidence: EntityEvidence
    document: KnowledgeDocument
    source: KnowledgeSource
    version: KnowledgeVersion
    entity: KnowledgeEntity | None
    relation: KnowledgeRelation | None
    sparse_score: float | None = None

    @property
    def evidence_id(self) -> str:
        return self.evidence.evidence_id


@dataclass(frozen=True, slots=True)
class GraphIdValidation:
    entity_ids: frozenset[str]
    relation_ids: frozenset[str]


class EvidenceRetrievalRepository:
    """Repository for retrieval reads; transaction ownership remains external."""

    def __init__(
        self, session: AsyncSession, *, telemetry: RetrievalTelemetry | None = None
    ) -> None:
        self._session = session
        self._telemetry = telemetry or RetrievalTelemetry(enabled=False)

    async def release_read_transaction(self) -> None:
        """Release the connection before an embedding/Qdrant network wait."""

        self._session.expunge_all()
        await self._session.rollback()

    def _statement(
        self,
        *,
        workspace_id: str,
        evidence_id: str | None = None,
        version_id: str | None = None,
    ):
        statement = (
            select(
                EntityEvidence,
                KnowledgeDocument,
                KnowledgeSource,
                KnowledgeVersion,
                KnowledgeEntity,
                KnowledgeRelation,
            )
            .join(
                KnowledgeVersion,
                KnowledgeVersion.version_id == EntityEvidence.version_id,
            )
            .join(
                KnowledgeDocument,
                KnowledgeDocument.document_id == KnowledgeVersion.document_id,
            )
            .join(
                KnowledgeSource,
                KnowledgeSource.source_id == KnowledgeDocument.source_id,
            )
            .outerjoin(
                KnowledgeEntity, KnowledgeEntity.entity_id == EntityEvidence.entity_id
            )
            .outerjoin(
                KnowledgeRelation,
                KnowledgeRelation.relation_id == EntityEvidence.relation_id,
            )
            .where(
                EntityEvidence.workspace_id == workspace_id,
                KnowledgeVersion.workspace_id == workspace_id,
                KnowledgeDocument.workspace_id == workspace_id,
                KnowledgeSource.workspace_id == workspace_id,
                KnowledgeVersion.status == "active",
                KnowledgeDocument.status == "active",
                KnowledgeSource.status == "active",
            )
        )
        if evidence_id is not None:
            statement = statement.where(EntityEvidence.evidence_id == evidence_id)
        if version_id is not None:
            statement = statement.where(EntityEvidence.version_id == version_id)
        return statement.order_by(
            EntityEvidence.created_at.desc(),
            EntityEvidence.evidence_id.asc(),
        )

    @staticmethod
    def _row(item: tuple[object, ...]) -> EvidenceRow:
        evidence, document, source, version, entity, relation, *score = item
        return EvidenceRow(
            evidence,
            document,
            source,
            version,
            entity,
            relation,
            score[0] if score else None,
        )

    async def get(self, *, workspace_id: str, evidence_id: str) -> EvidenceRow | None:
        result = await self._session.execute(
            self._statement(workspace_id=workspace_id, evidence_id=evidence_id)
        )
        item = result.one_or_none()
        return self._row(item) if item is not None else None

    async def get_many(
        self, *, workspace_id: str, evidence_ids: list[str]
    ) -> dict[str, EvidenceRow]:
        if not evidence_ids:
            return {}
        with self._telemetry.span(
            "postgres.hydration",
            {
                "input_candidate_count": len(evidence_ids),
            },
        ) as span:
            result = await self._session.execute(
                self._statement(workspace_id=workspace_id).where(
                    EntityEvidence.evidence_id.in_(evidence_ids)
                )
            )
            rows = {
                item.evidence.evidence_id: item
                for item in (self._row(row) for row in result.all())
            }
            span.set_attributes(
                {
                    "hydrated_count": len(rows),
                    "dropped_count": len(evidence_ids) - len(rows),
                }
            )
            return rows

    async def validate_graph_ids(
        self,
        *,
        workspace_id: str,
        entity_ids: list[str],
        relation_ids: list[str],
    ) -> GraphIdValidation:
        """Validate Neo4j candidates against current authoritative rows."""

        normalized_entities = tuple(dict.fromkeys(item for item in entity_ids if item))
        normalized_relations = tuple(
            dict.fromkeys(item for item in relation_ids if item)
        )
        valid_entities: frozenset[str] = frozenset()
        if normalized_entities:
            rows = await self._session.scalars(
                select(KnowledgeEntity.entity_id)
                .join(
                    EntityEvidence,
                    and_(
                        EntityEvidence.entity_id == KnowledgeEntity.entity_id,
                        EntityEvidence.workspace_id == KnowledgeEntity.workspace_id,
                    ),
                )
                .join(
                    KnowledgeVersion,
                    and_(
                        KnowledgeVersion.version_id == EntityEvidence.version_id,
                        KnowledgeVersion.workspace_id == EntityEvidence.workspace_id,
                    ),
                )
                .join(
                    KnowledgeDocument,
                    and_(
                        KnowledgeDocument.document_id == KnowledgeVersion.document_id,
                        KnowledgeDocument.workspace_id == KnowledgeVersion.workspace_id,
                    ),
                )
                .join(
                    KnowledgeSource,
                    and_(
                        KnowledgeSource.source_id == KnowledgeDocument.source_id,
                        KnowledgeSource.workspace_id == KnowledgeDocument.workspace_id,
                    ),
                )
                .where(
                    KnowledgeEntity.workspace_id == workspace_id,
                    KnowledgeEntity.status == "active",
                    KnowledgeEntity.entity_id.in_(normalized_entities),
                    KnowledgeVersion.status == "active",
                    KnowledgeDocument.status == "active",
                    KnowledgeSource.status == "active",
                )
                .distinct()
            )
            valid_entities = frozenset(rows.all())

        valid_relations: frozenset[str] = frozenset()
        if normalized_relations:
            source_entity = aliased(KnowledgeEntity)
            target_entity = aliased(KnowledgeEntity)
            result = await self._session.execute(
                select(
                    KnowledgeRelation.relation_id,
                    KnowledgeRelation.source_entity_id,
                    KnowledgeRelation.target_entity_id,
                )
                .join(
                    KnowledgeVersion,
                    and_(
                        KnowledgeVersion.version_id == KnowledgeRelation.version_id,
                        KnowledgeVersion.workspace_id == KnowledgeRelation.workspace_id,
                    ),
                )
                .join(
                    KnowledgeDocument,
                    and_(
                        KnowledgeDocument.document_id == KnowledgeVersion.document_id,
                        KnowledgeDocument.workspace_id
                        == KnowledgeRelation.workspace_id,
                    ),
                )
                .join(
                    KnowledgeSource,
                    and_(
                        KnowledgeSource.source_id == KnowledgeDocument.source_id,
                        KnowledgeSource.workspace_id == KnowledgeRelation.workspace_id,
                    ),
                )
                .join(
                    source_entity,
                    and_(
                        source_entity.entity_id == KnowledgeRelation.source_entity_id,
                        source_entity.workspace_id == KnowledgeRelation.workspace_id,
                    ),
                )
                .join(
                    target_entity,
                    and_(
                        target_entity.entity_id == KnowledgeRelation.target_entity_id,
                        target_entity.workspace_id == KnowledgeRelation.workspace_id,
                    ),
                )
                .where(
                    KnowledgeRelation.workspace_id == workspace_id,
                    KnowledgeRelation.relation_id.in_(normalized_relations),
                    KnowledgeRelation.relation_type.in_(
                        tuple(item.value for item in RelationType)
                    ),
                    KnowledgeRelation.valid_to.is_(None),
                    KnowledgeVersion.status == "active",
                    KnowledgeDocument.status == "active",
                    KnowledgeSource.status == "active",
                    source_entity.status == "active",
                    target_entity.status == "active",
                )
            )
            relation_rows = result.all()
            valid_relations = frozenset(row[0] for row in relation_rows)
            # A current, allowlisted relation is itself authoritative evidence
            # for its active endpoints.  This keeps relation-only graph nodes
            # while excluding active-but-orphaned stale projections.
            requested_entities = set(normalized_entities)
            relation_entity_ids = {
                entity_id
                for _, source_entity_id, target_entity_id in relation_rows
                for entity_id in (source_entity_id, target_entity_id)
                if entity_id in requested_entities
            }
            valid_entities = frozenset(set(valid_entities) | relation_entity_ids)
        return GraphIdValidation(valid_entities, valid_relations)


__all__ = ["EvidenceRetrievalRepository", "EvidenceRow", "GraphIdValidation"]
