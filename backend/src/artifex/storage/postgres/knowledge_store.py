"""Repository primitives for the authoritative dynamic knowledge store."""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any

from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert as postgres_insert
from sqlalchemy.dialects.mysql import insert as mysql_insert
from sqlalchemy.ext.asyncio import AsyncSession
from uuid import uuid4

from artifex.models.knowledge_store import (
    EntityEvidence,
    ExtractionCache,
    IngestionJob,
    IngestionJobStatus,
    KnowledgeDocument,
    KnowledgeDocumentStatus,
    KnowledgeSource,
    KnowledgeSourceStatus,
    KnowledgeEntity,
    KnowledgeRelation,
    KnowledgeVersion,
)
from artifex.storage.postgres.sql_dialect import is_mysql
class KnowledgeStoreRepository:
    """Short database operations; transaction ownership remains with caller."""

    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def get_source(self, *, workspace_id: str, source_id: str) -> KnowledgeSource | None:
        return await self._session.scalar(
            select(KnowledgeSource).where(
                KnowledgeSource.workspace_id == workspace_id,
                KnowledgeSource.source_id == source_id,
            )
        )

    async def sync_sources(
        self,
        *,
        workspace_id: str,
        registry: Any,
    ) -> tuple[KnowledgeSource, ...]:
        """Bootstrap YAML into PostgreSQL without re-enabling DB-disabled sources."""

        synced: list[KnowledgeSource] = []
        definitions_by_id = {definition.source_id: definition for definition in registry.sources}
        existing_rows = (
            await self._session.scalars(
                select(KnowledgeSource).where(
                    KnowledgeSource.workspace_id == workspace_id
                )
            )
        ).all()
        existing_by_id = {source.source_id: source for source in existing_rows}
        for definition in registry.sources:
            current = existing_by_id.get(definition.source_id)
            if current is None:
                current = KnowledgeSource(
                    workspace_id=workspace_id,
                    source_id=definition.source_id,
                    name=definition.name,
                    domains=list(definition.domains),
                    source_type=definition.source_type,
                    trust_score=definition.trust_score,
                    knowledge_domains=list(definition.knowledge_domains),
                    status=(
                        KnowledgeSourceStatus.ACTIVE.value
                        if definition.enabled
                        else KnowledgeSourceStatus.INACTIVE.value
                    ),
                )
                self._session.add(current)
                existing_by_id[current.source_id] = current
            else:
                current.name = definition.name
                current.domains = list(definition.domains)
                current.source_type = definition.source_type
                current.trust_score = definition.trust_score
                current.knowledge_domains = list(definition.knowledge_domains)
                if not definition.enabled:
                    current.status = KnowledgeSourceStatus.INACTIVE.value
            synced.append(current)
        for current in existing_by_id.values():
            if current.source_id not in definitions_by_id:
                current.status = KnowledgeSourceStatus.INACTIVE.value
        await self._session.flush()
        return tuple(synced)

    async def reenable_source(self, *, workspace_id: str, source_id: str) -> KnowledgeSource:
        """Explicitly re-enable a manually disabled source."""

        source = await self.get_source(workspace_id=workspace_id, source_id=source_id)
        if source is None:
            raise ValueError(f"source is not registered: {source_id}")
        source.status = KnowledgeSourceStatus.ACTIVE.value
        await self._session.flush()
        return source

    async def load_runtime_registry(self, *, workspace_id: str) -> tuple[dict[str, object], ...]:
        rows = await self._session.scalars(
            select(KnowledgeSource).where(
                KnowledgeSource.workspace_id == workspace_id,
                KnowledgeSource.status == KnowledgeSourceStatus.ACTIVE.value,
            )
        )
        return tuple(
            {
                "source_id": row.source_id,
                "name": row.name,
                "domains": tuple(row.domains),
                "source_type": row.source_type,
                "trust_score": float(row.trust_score),
                "knowledge_domains": tuple(row.knowledge_domains),
                "enabled": True,
            }
            for row in rows
        )

    async def get_document_by_url(
        self,
        *,
        workspace_id: str,
        canonical_url: str,
        for_update: bool = False,
    ) -> KnowledgeDocument | None:
        statement = select(KnowledgeDocument).where(
            KnowledgeDocument.workspace_id == workspace_id,
            KnowledgeDocument.canonical_url == canonical_url,
        )
        if for_update:
            statement = statement.with_for_update()
        return await self._session.scalar(statement)

    async def get_document(self, *, workspace_id: str, document_id: str) -> KnowledgeDocument | None:
        return await self._session.scalar(
            select(KnowledgeDocument).where(
                KnowledgeDocument.workspace_id == workspace_id,
                KnowledgeDocument.document_id == document_id,
            )
        )

    async def get_version(self, *, workspace_id: str, version_id: str) -> KnowledgeVersion | None:
        return await self._session.scalar(
            select(KnowledgeVersion).where(
                KnowledgeVersion.workspace_id == workspace_id,
                KnowledgeVersion.version_id == version_id,
            )
        )

    async def lock_or_create_document(
        self,
        *,
        workspace_id: str,
        values: dict[str, object],
    ) -> tuple[KnowledgeDocument, bool]:
        """Atomically claim a canonical URL and lock the resulting row."""

        if is_mysql(self._session):
            result = await self._session.execute(
                mysql_insert(KnowledgeDocument)
                .prefix_with("IGNORE")
                .values(workspace_id=workspace_id, **values)
            )
            inserted = int(result.rowcount or 0) > 0
        else:
            statement = (
                postgres_insert(KnowledgeDocument)
                .values(workspace_id=workspace_id, **values)
                .on_conflict_do_nothing(
                    index_elements=[
                        KnowledgeDocument.workspace_id,
                        KnowledgeDocument.canonical_url,
                    ]
                )
                .returning(KnowledgeDocument.document_id)
            )
            result = await self._session.execute(statement)
            inserted = result.scalar_one_or_none() is not None
        document = await self.get_document_by_url(
            workspace_id=workspace_id,
            canonical_url=str(values["canonical_url"]),
            for_update=True,
        )
        if document is None:
            raise RuntimeError("document upsert did not produce a row")
        return document, inserted

    async def get_current_version(
        self,
        *,
        workspace_id: str,
        document_id: str,
        for_update: bool = False,
    ) -> KnowledgeVersion | None:
        statement = select(KnowledgeVersion).where(
            KnowledgeVersion.workspace_id == workspace_id,
            KnowledgeVersion.document_id == document_id,
            KnowledgeVersion.status == KnowledgeDocumentStatus.ACTIVE.value,
        ).order_by(KnowledgeVersion.version_no.desc())
        if for_update:
            statement = statement.with_for_update()
        return await self._session.scalar(statement)

    async def list_current_accepted_knowledge(self, *, workspace_id: str | None) -> list[dict[str, object]]:
        """Load only the current, accepted knowledge facts for projection.

        ``active`` is the persisted representation of an accepted/current
        version in the existing dynamic-knowledge write path.  The query is
        deliberately shaped as projection input rather than exposing ORM
        objects to the GraphRAG package.
        """
        filters = [
            KnowledgeVersion.status == KnowledgeDocumentStatus.ACTIVE.value,
            KnowledgeDocument.status == KnowledgeDocumentStatus.ACTIVE.value,
            KnowledgeRelation.valid_to.is_(None),
            KnowledgeEntity.status == "active",
        ]
        if workspace_id is not None:
            filters.append(KnowledgeVersion.workspace_id == workspace_id)
        statement = (
            select(KnowledgeVersion, KnowledgeDocument, KnowledgeRelation, KnowledgeEntity)
            .join(KnowledgeDocument, KnowledgeDocument.document_id == KnowledgeVersion.document_id)
            .join(KnowledgeRelation, KnowledgeRelation.version_id == KnowledgeVersion.version_id)
            .join(KnowledgeEntity, KnowledgeEntity.entity_id == KnowledgeRelation.source_entity_id)
            .where(*filters)
            .order_by(KnowledgeVersion.workspace_id, KnowledgeVersion.version_id, KnowledgeRelation.relation_id)
        )
        result = await self._session.execute(statement)
        grouped: dict[tuple[str, str], dict[str, object]] = {}
        for version, document, relation, source_entity in result.all():
            target_entity = await self._session.scalar(
                select(KnowledgeEntity).where(
                    KnowledgeEntity.workspace_id == version.workspace_id,
                    KnowledgeEntity.entity_id == relation.target_entity_id,
                    KnowledgeEntity.status == "active",
                )
            )
            if target_entity is None:
                continue
            evidences = await self._session.scalars(
                select(EntityEvidence).where(
                    EntityEvidence.workspace_id == version.workspace_id,
                    EntityEvidence.relation_id == relation.relation_id,
                    EntityEvidence.version_id == version.version_id,
                ).order_by(EntityEvidence.evidence_id)
            )
            evidence = tuple({
                "evidence_id": item.evidence_id, "evidence_text": item.evidence_text,
                "source_url": item.source_url, "source_id": document.source_id,
                "trust_score": float((document.metadata_json or {}).get("trust_score", 0)),
            } for item in evidences)
            if not evidence:
                continue
            key = (str(version.workspace_id), str(relation.relation_id))
            grouped[key] = {
                "workspace_id": version.workspace_id, "document_id": document.document_id,
                "version_id": version.version_id, "relation_id": relation.relation_id,
                "source_entity_id": source_entity.entity_id, "target_entity_id": target_entity.entity_id,
                "source_entity_name": source_entity.canonical_name, "target_entity_name": target_entity.canonical_name,
                "relation_type": relation.relation_type, "confidence": relation.confidence,
                "created_at": relation.created_at, "evidence": evidence,
            }
        return list(grouped.values())

    async def get_ingestion_job_for_version(
        self, *, workspace_id: str, version_id: str, for_update: bool = False
    ) -> IngestionJob | None:
        statement = select(IngestionJob).where(
            IngestionJob.workspace_id == workspace_id,
            IngestionJob.version_id == version_id,
        )
        if for_update:
            statement = statement.with_for_update()
        return await self._session.scalar(statement)

    async def requeue_ingestion_job(self, job: IngestionJob) -> None:
        """Make a non-successful current-version job eligible for retry."""
        job.status = IngestionJobStatus.PENDING.value
        job.locked_by = None
        job.locked_until = None
        job.finished_at = None
        job.next_attempt_at = datetime.now(UTC)
        job.error_message = None
        await self._session.flush()

    async def get_entity(
        self,
        *,
        workspace_id: str,
        canonical_name: str,
        entity_type: str,
        for_update: bool = False,
    ) -> KnowledgeEntity | None:
        statement = select(KnowledgeEntity).where(
            KnowledgeEntity.workspace_id == workspace_id,
            KnowledgeEntity.canonical_name == canonical_name,
            KnowledgeEntity.entity_type == entity_type,
        )
        if for_update:
            statement = statement.with_for_update()
        return await self._session.scalar(statement)

    async def get_current_relation(
        self,
        *,
        workspace_id: str,
        source_entity_id: str,
        target_entity_id: str,
        relation_type: str,
        for_update: bool = False,
    ) -> KnowledgeRelation | None:
        """Return the currently valid edge for an entity pair and relation type."""

        statement = select(KnowledgeRelation).where(
            KnowledgeRelation.workspace_id == workspace_id,
            KnowledgeRelation.source_entity_id == source_entity_id,
            KnowledgeRelation.target_entity_id == target_entity_id,
            KnowledgeRelation.relation_type == relation_type,
            KnowledgeRelation.valid_to.is_(None),
        )
        if for_update:
            statement = statement.with_for_update()
        return await self._session.scalar(statement)

    async def get_extraction_cache(
        self,
        *,
        workspace_id: str,
        content_hash: str,
        model: str,
        prompt_version: str,
        schema_version: str,
    ) -> ExtractionCache | None:
        return await self._session.scalar(
            select(ExtractionCache).where(
                ExtractionCache.workspace_id == workspace_id,
                ExtractionCache.content_hash == content_hash,
                ExtractionCache.model == model,
                ExtractionCache.prompt_version == prompt_version,
                ExtractionCache.schema_version == schema_version,
            )
        )

    async def put_extraction_cache(
        self,
        *,
        workspace_id: str,
        content_hash: str,
        model: str,
        prompt_version: str,
        schema_version: str,
        extraction_payload: dict,
    ) -> ExtractionCache:
        cache_id = f"kcache_{uuid4().hex}"
        cache_values = {
            "cache_id": cache_id,
            "workspace_id": workspace_id,
            "content_hash": content_hash,
            "model": model,
            "prompt_version": prompt_version,
            "schema_version": schema_version,
            "extraction_payload": extraction_payload,
        }
        if is_mysql(self._session):
            await self._session.execute(
                mysql_insert(ExtractionCache)
                .prefix_with("IGNORE")
                .values(**cache_values)
            )
        else:
            statement = (
                postgres_insert(ExtractionCache)
                .values(**cache_values)
                .on_conflict_do_nothing(
                    index_elements=[
                        ExtractionCache.workspace_id,
                        ExtractionCache.content_hash,
                        ExtractionCache.model,
                        ExtractionCache.prompt_version,
                        ExtractionCache.schema_version,
                    ]
                )
            )
            await self._session.execute(statement)
        await self._session.flush()
        cached = await self.get_extraction_cache(
            workspace_id=workspace_id,
            content_hash=content_hash,
            model=model,
            prompt_version=prompt_version,
            schema_version=schema_version,
        )
        if cached is None:
            raise RuntimeError("extraction cache upsert did not produce a row")
        return cached

    def add_source(self, source: KnowledgeSource) -> None:
        self._session.add(source)

    def add_document(self, document: KnowledgeDocument) -> None:
        self._session.add(document)

    def add_version(self, version: KnowledgeVersion) -> None:
        self._session.add(version)

    def add_entity(self, entity: KnowledgeEntity) -> None:
        self._session.add(entity)

    def add_extraction_cache(self, cache: ExtractionCache) -> None:
        self._session.add(cache)

    def add_relation(self, relation: KnowledgeRelation) -> None:
        self._session.add(relation)

    def add_evidence(self, evidence: EntityEvidence) -> None:
        self._session.add(evidence)

    def add_ingestion_job(self, job: IngestionJob) -> None:
        self._session.add(job)

    async def execute(self, statement: object) -> object:
        return await self._session.execute(statement)

    async def flush(self) -> None:
        await self._session.flush()


__all__ = ["KnowledgeStoreRepository"]
