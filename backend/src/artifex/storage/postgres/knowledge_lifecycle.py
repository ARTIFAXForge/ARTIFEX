"""Persistent dynamic document/version lifecycle without LLM orchestration."""

from __future__ import annotations

from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any
from uuid import uuid4

from artifex.storage.postgres.knowledge_store import KnowledgeStoreRepository
from artifex.models.knowledge_store import IngestionJob, KnowledgeDocument, KnowledgeDocumentStatus, KnowledgeVersion


@dataclass(frozen=True, slots=True)
class DocumentIngestResult:
    document: KnowledgeDocument
    version: KnowledgeVersion | None
    changed: bool
    llm_required: bool
    status: str


@dataclass(frozen=True, slots=True)
class ExtractionCacheResult:
    payload: dict
    hit: bool


class DynamicDocumentLifecycle:
    """Upsert documents by canonical URL and append immutable content versions."""

    def __init__(self, repository: KnowledgeStoreRepository) -> None:
        self._repository = repository

    async def ingest(
        self,
        *,
        workspace_id: str,
        document: Any,
        schema_version: str = "dynamic-knowledge-v1",
    ) -> DocumentIngestResult:
        current, created = await self._repository.lock_or_create_document(
            workspace_id=workspace_id,
            values={
                "document_id": f"kdoc_{uuid4().hex}",
                "source_id": document.source_id,
                "url": document.url,
                "canonical_url": document.canonical_url,
                "title": document.title,
                "content_hash": document.content_hash,
                "content_location": None,
                "published_at": document.published_at,
                "updated_at": document.updated_at,
                "first_seen_at": document.first_seen_at or datetime.now(UTC),
                "fetched_at": document.fetched_at,
                "status": KnowledgeDocumentStatus.ACTIVE.value,
                "metadata_json": dict(document.metadata),
            },
        )
        if not created and current.content_hash == document.content_hash:
            current.fetched_at = document.fetched_at
            current.metadata_json = dict(document.metadata)
            current_version = await self._repository.get_current_version(
                workspace_id=workspace_id,
                document_id=current.document_id,
                for_update=True,
            )
            if isinstance(current_version, KnowledgeVersion):
                job = await self._repository.get_ingestion_job_for_version(
                    workspace_id=workspace_id,
                    version_id=current_version.version_id,
                    for_update=True,
                )
                if job is not None and job.status != "succeeded":
                    await self._repository.requeue_ingestion_job(job)
                    current_version.schema_version = schema_version
                    await self._repository.flush()
                    return DocumentIngestResult(
                        current, current_version, True, True, "RETRY"
                    )
            await self._repository.flush()
            return DocumentIngestResult(current, None, False, False, "SKIPPED")

        now = datetime.now(UTC)
        if created:
            version_no = 1
        else:
            previous = await self._repository.get_current_version(
                workspace_id=workspace_id,
                document_id=current.document_id,
                for_update=True,
            )
            if previous is not None:
                previous.status = KnowledgeDocumentStatus.SUPERSEDED.value
                previous.valid_to = now
            version_no = (previous.version_no + 1) if previous is not None else 1
            current.source_id = document.source_id
            current.url = document.url
            current.title = document.title
            current.content_hash = document.content_hash
            current.published_at = document.published_at
            current.updated_at = document.updated_at
            current.fetched_at = document.fetched_at
            current.status = KnowledgeDocumentStatus.ACTIVE.value
            current.metadata_json = dict(document.metadata)

        version = KnowledgeVersion(
            workspace_id=workspace_id,
            document_id=current.document_id,
            version_id=f"kver_{uuid4().hex}",
            version_no=version_no,
            content_hash=document.content_hash,
            quality_score=0,
            extraction_model=None,
            prompt_version=None,
            schema_version=schema_version,
            valid_from=now,
            valid_to=None,
            status=KnowledgeDocumentStatus.ACTIVE.value,
        )
        self._repository.add_version(version)
        await self._repository.flush()
        self._repository.add_ingestion_job(
            IngestionJob(
                workspace_id=workspace_id,
                job_id=f"king_{uuid4().hex}",
                document_id=current.document_id,
                version_id=version.version_id,
                status="pending",
                metrics={},
            )
        )
        await self._repository.flush()
        return DocumentIngestResult(current, version, True, True, "CREATED" if created else "UPDATED")


class PersistentExtractionCache:
    """Get/put wrapper proving cache reuse is independent of document URL."""

    def __init__(self, repository: KnowledgeStoreRepository) -> None:
        self._repository = repository

    async def get_or_extract(
        self,
        *,
        workspace_id: str,
        content_hash: str,
        model: str,
        prompt_version: str,
        schema_version: str,
        extractor: Callable[[], Awaitable[dict]],
    ) -> ExtractionCacheResult:
        cached = await self._repository.get_extraction_cache(
            workspace_id=workspace_id,
            content_hash=content_hash,
            model=model,
            prompt_version=prompt_version,
            schema_version=schema_version,
        )
        if cached is not None:
            return ExtractionCacheResult(dict(cached.extraction_payload), True)
        payload = await extractor()
        cached = await self._repository.put_extraction_cache(
            workspace_id=workspace_id,
            content_hash=content_hash,
            model=model,
            prompt_version=prompt_version,
            schema_version=schema_version,
            extraction_payload=payload,
        )
        return ExtractionCacheResult(dict(cached.extraction_payload), False)


__all__ = ["DocumentIngestResult", "DynamicDocumentLifecycle", "ExtractionCacheResult", "PersistentExtractionCache"]
