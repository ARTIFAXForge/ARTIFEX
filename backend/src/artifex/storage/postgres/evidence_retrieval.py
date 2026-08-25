"""Sparse retrieval over authoritative dynamic-knowledge evidence."""

from __future__ import annotations

from dataclasses import dataclass

from sqlalchemy import func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from artifex.models.knowledge_store import (
    EntityEvidence,
    KnowledgeDocument,
    KnowledgeEntity,
    KnowledgeRelation,
    KnowledgeSource,
    KnowledgeVersion,
)


@dataclass(frozen=True)
class EvidenceRow:
    evidence: EntityEvidence
    document: KnowledgeDocument
    source: KnowledgeSource
    version: KnowledgeVersion
    entity: KnowledgeEntity | None
    relation: KnowledgeRelation | None


class EvidenceRetrievalRepository:
    """Repository for retrieval reads; transaction ownership remains external."""

    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    def _statement(
        self,
        *,
        workspace_id: str,
        evidence_id: str | None = None,
        version_id: str | None = None,
        query: str | None = None,
        limit: int | None = None,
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
            .join(KnowledgeVersion, KnowledgeVersion.version_id == EntityEvidence.version_id)
            .join(KnowledgeDocument, KnowledgeDocument.document_id == KnowledgeVersion.document_id)
            .join(KnowledgeSource, KnowledgeSource.source_id == KnowledgeDocument.source_id)
            .outerjoin(KnowledgeEntity, KnowledgeEntity.entity_id == EntityEvidence.entity_id)
            .outerjoin(KnowledgeRelation, KnowledgeRelation.relation_id == EntityEvidence.relation_id)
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
        if query is not None:
            term = f"%{query.strip()}%"
            lexical = EntityEvidence.search_vector.op("@@")(
                func.plainto_tsquery("simple", query)
            )
            # simple configuration does not tokenize Chinese reliably, so keep
            # a deterministic substring fallback for Chinese and mixed queries.
            metadata_match = or_(
                EntityEvidence.evidence_text.ilike(term),
                KnowledgeDocument.title.ilike(term),
                KnowledgeEntity.canonical_name.ilike(term),
                KnowledgeSource.name.ilike(term),
            )
            statement = statement.where(or_(lexical, metadata_match)).order_by(
                func.ts_rank(
                    EntityEvidence.search_vector,
                    func.plainto_tsquery("simple", query),
                ).desc(),
                EntityEvidence.created_at.desc(),
                EntityEvidence.evidence_id.asc(),
            )
        else:
            statement = statement.order_by(
                EntityEvidence.created_at.desc(),
                EntityEvidence.evidence_id.asc(),
            )
        return statement.limit(limit) if limit is not None else statement

    @staticmethod
    def _row(item: tuple[object, ...]) -> EvidenceRow:
        evidence, document, source, version, entity, relation = item
        return EvidenceRow(evidence, document, source, version, entity, relation)

    async def get(self, *, workspace_id: str, evidence_id: str) -> EvidenceRow | None:
        result = await self._session.execute(
            self._statement(workspace_id=workspace_id, evidence_id=evidence_id)
        )
        item = result.one_or_none()
        return self._row(item) if item is not None else None

    async def get_many(self, *, workspace_id: str, evidence_ids: list[str]) -> dict[str, EvidenceRow]:
        if not evidence_ids:
            return {}
        result = await self._session.execute(
            self._statement(workspace_id=workspace_id).where(EntityEvidence.evidence_id.in_(evidence_ids))
        )
        return {
            item.evidence.evidence_id: item
            for item in (self._row(row) for row in result.all())
        }

    async def search(
        self,
        *,
        workspace_id: str,
        query: str,
        top_k: int,
        version_id: str | None = None,
    ) -> list[EvidenceRow]:
        result = await self._session.execute(
            self._statement(
                workspace_id=workspace_id,
                query=query,
                version_id=version_id,
                limit=top_k,
            )
        )
        return [self._row(item) for item in result.all()]


__all__ = ["EvidenceRetrievalRepository", "EvidenceRow"]
