"""Production adapters for the existing LLM and PostgreSQL boundaries.

This module deliberately owns orchestration only.  It does not create an LLM
client, SQLAlchemy engine, worker, Neo4j session, or second knowledge schema.
"""

from __future__ import annotations

import asyncio
from dataclasses import dataclass
from datetime import datetime
from hashlib import sha256
from time import perf_counter
from typing import Any, Mapping
from urllib.parse import urlsplit
from uuid import uuid4

from pydantic import BaseModel, ConfigDict, Field, field_validator

from artifex.core.outbox import emit_outbox_event
from artifex.llm import LLMUsageAccumulator, StructuredLLMRuntime
from artifex.llm.prompts import (
    DYNAMIC_KNOWLEDGE_EXTRACTION_INSTRUCTIONS,
    DYNAMIC_KNOWLEDGE_EXTRACTION_PROMPT_VERSION,
    render_dynamic_knowledge_extraction_prompt,
)
from artifex.models.knowledge_store import (
    EntityEvidence,
    KnowledgeDocument,
    KnowledgeDocumentStatus,
    KnowledgeEntity,
    KnowledgeEntityStatus,
    KnowledgeRelation,
    KnowledgeSource,
    KnowledgeSourceStatus,
    KnowledgeVersion,
)
from artifex.rag.contracts import (
    ClaimCandidate,
    EvidenceSpan,
    FetchedDocument,
    KnowledgeCandidate,
    KnowledgeStatus,
    RelationType,
    utc_now,
)
from artifex.rag.errors import DynamicKnowledgeError, KnowledgeStoreError
from artifex.storage.postgres.knowledge_store import KnowledgeStoreRepository


class DynamicKnowledgeClaim(BaseModel):
    model_config = ConfigDict(extra="forbid")
    subject: str = Field(min_length=1, max_length=300)
    subject_type: str = Field(default="OCCUPATION", min_length=1)
    predicate: RelationType
    object: str = Field(min_length=1, max_length=300)
    object_type: str = Field(default="SKILL", min_length=1)
    evidence_text: str = Field(min_length=1)
    confidence: float = Field(ge=0, le=1)

    @field_validator("subject", "object", "evidence_text")
    @classmethod
    def reject_blank(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("字段不能是空白字符串")
        return " ".join(value.split())


class DynamicKnowledgeExtraction(BaseModel):
    model_config = ConfigDict(extra="forbid")
    claims: list[DynamicKnowledgeClaim] = Field(default_factory=list, max_length=20)
    extraction_confidence: float = Field(ge=0, le=1)


@dataclass(frozen=True, slots=True)
class DynamicLLMExtractionResult:
    output: DynamicKnowledgeExtraction
    model_name: str
    prompt_version: str
    schema_version: str
    input_tokens: int
    output_tokens: int
    requests: int
    latency_ms: int

    def to_claim_candidates(
        self,
        evidence: tuple[EvidenceSpan, ...],
        claims: tuple[DynamicKnowledgeClaim, ...] | None = None,
    ) -> tuple[ClaimCandidate, ...]:
        selected_claims = claims if claims is not None else tuple(self.output.claims)

        def evidence_ids_for(quote: str) -> tuple[str, ...]:
            normalized = " ".join(quote.split())
            return tuple(
                item.evidence_id
                for item in evidence
                if normalized == " ".join(item.text.split())
                or normalized in " ".join(item.text.split())
            )

        return tuple(
            ClaimCandidate(
                claim_id=f"claim_{uuid4().hex}",
                subject=item.subject,
                predicate=item.predicate.value,
                object=item.object,
                evidence_ids=tuple(dict.fromkeys(evidence_ids_for(item.evidence_text))),
                extraction_confidence=item.confidence,
                metadata={
                    "subject_type": item.subject_type,
                    "object_type": item.object_type,
                    "model": self.model_name,
                    "prompt_version": self.prompt_version,
                    "schema_version": self.schema_version,
                },
            )
            for item in selected_claims
        )


class DynamicKnowledgeLLMExtractor:
    """Evidence-bound structured extractor over the existing LLM Runtime."""

    schema_version = "dynamic-knowledge/1.0.0"

    def __init__(
        self,
        runtime: StructuredLLMRuntime,
        *,
        model_settings: Mapping[str, Any] | None = None,
        retries: int | None = None,
        timeout_seconds: float | None = None,
    ) -> None:
        self._runtime = runtime
        self._model_settings = dict(model_settings or {})
        self._retries = retries
        effective_retries = (
            retries if retries is not None else getattr(runtime, "max_retries", 1)
        )
        runtime_timeout = getattr(runtime, "timeout_seconds", 60.0)
        self._timeout_seconds = (
            timeout_seconds
            if timeout_seconds is not None
            else runtime_timeout * max(effective_retries + 1, 1)
        )

    async def extract(
        self,
        document: FetchedDocument,
        evidence: tuple[EvidenceSpan, ...],
        *,
        task: object | None = None,
        context: object | None = None,
    ) -> DynamicLLMExtractionResult:
        if not evidence:
            raise DynamicKnowledgeError("LLM 抽取必须至少接收一条 EvidenceSpan")
        evidence_payload = [
            {"evidence_id": item.evidence_id, "text": item.text} for item in evidence
        ]
        # Extraction states current document facts only. Temporal relations
        # such as ADDED_SKILL are derived after cross-window aggregation.
        allowed = [
            item.value
            for item in RelationType
            if item
            in {
                RelationType.REQUIRES,
                RelationType.PREFERS,
                RelationType.MENTIONS,
                RelationType.USES,
            }
        ]
        usage = LLMUsageAccumulator()
        started = perf_counter()
        try:
            async with asyncio.timeout(self._timeout_seconds):
                result = await self._runtime.run(
                    output_type=DynamicKnowledgeExtraction,
                    instructions=DYNAMIC_KNOWLEDGE_EXTRACTION_INSTRUCTIONS,
                    prompt=render_dynamic_knowledge_extraction_prompt(
                        document_title=document.title,
                        evidence=evidence_payload,
                        allowed_relations=allowed,
                        task=task,
                    ),
                    validation_context={
                        "evidence_ids": frozenset(item.evidence_id for item in evidence)
                    },
                    retries=self._retries,
                    model_settings=self._model_settings,
                    usage=usage,
                )
        except TimeoutError as exc:
            raise DynamicKnowledgeError("动态知识 LLM 抽取超时") from exc
        except Exception as exc:
            raise DynamicKnowledgeError(
                f"动态知识 LLM 抽取失败: {type(exc).__name__}"
            ) from exc
        output = result.output
        invalid = [
            item
            for item in output.claims
            if not any(
                " ".join(item.evidence_text.split()) in " ".join(span.text.split())
                for span in evidence
            )
        ]
        if invalid:
            raise DynamicKnowledgeError("LLM claim 无法绑定到输入 Evidence")
        return DynamicLLMExtractionResult(
            output=output,
            model_name=result.model_name,
            prompt_version=DYNAMIC_KNOWLEDGE_EXTRACTION_PROMPT_VERSION,
            schema_version=self.schema_version,
            input_tokens=result.usage.input_tokens,
            output_tokens=result.usage.output_tokens,
            requests=result.usage.requests,
            latency_ms=round((perf_counter() - started) * 1000),
        )


@dataclass(frozen=True, slots=True)
class PersistedDynamicKnowledge:
    version: KnowledgeVersion
    entities: tuple[KnowledgeEntity, ...]
    relation: KnowledgeRelation
    evidence: tuple[EntityEvidence, ...]


class PostgresVersionedKnowledgeStore:
    """Accepted-only adapter over the repository's existing knowledge tables."""

    def __init__(
        self, repository: KnowledgeStoreRepository
    ) -> None:
        self._repository = repository

    async def persist(
        self,
        *,
        workspace_id: str,
        candidate: KnowledgeCandidate,
        evidence: tuple[EvidenceSpan, ...],
    ) -> PersistedDynamicKnowledge:
        if candidate.status is not KnowledgeStatus.ACCEPTED:
            raise KnowledgeStoreError("只有 ACCEPTED 知识可以写入 PostgreSQL")
        if not evidence or not candidate.evidence_ids:
            raise KnowledgeStoreError("Accepted 知识必须绑定 Evidence")
        selected = tuple(
            item for item in evidence if item.evidence_id in candidate.evidence_ids
        )
        if not selected:
            raise KnowledgeStoreError("candidate 的 evidence_ids 无法在输入中定位")
        now = utc_now()
        stable_key = "|".join(
            (candidate.subject, candidate.predicate, candidate.object)
        )
        source = await self._ensure_knowledge_source(
            workspace_id=workspace_id,
            evidence=selected,
        )
        knowledge_document = await self._get_or_create_knowledge_document(
            workspace_id=workspace_id,
            stable_key=stable_key,
            evidence=selected,
            candidate=candidate,
            now=now,
            source_id=source.source_id,
        )
        previous_version = await self._repository.get_current_version(
            workspace_id=workspace_id,
            document_id=knowledge_document.document_id,
            for_update=True,
        )
        version_no = previous_version.version_no + 1 if previous_version else 1
        if previous_version is not None:
            previous_version.status = KnowledgeDocumentStatus.SUPERSEDED.value
            previous_version.valid_to = now
        version = KnowledgeVersion(
            workspace_id=workspace_id,
            document_id=knowledge_document.document_id,
            version_id=f"kver_{uuid4().hex}",
            version_no=version_no,
            content_hash=knowledge_document.content_hash,
            quality_score=candidate.final_confidence,
            extraction_model=str(candidate.metadata.get("model", "dynamic-knowledge")),
            prompt_version=str(candidate.metadata.get("prompt_version", "unknown")),
            schema_version="dynamic-knowledge/1.0.0",
            valid_from=now,
            valid_to=None,
            status=KnowledgeDocumentStatus.ACTIVE.value,
        )
        self._repository.add_version(version)
        entities = (
            await self._get_or_create_entity(
                workspace_id=workspace_id,
                name=candidate.subject,
                entity_type="OCCUPATION",
                candidate=candidate,
                now=now,
            ),
            await self._get_or_create_entity(
                workspace_id=workspace_id,
                name=candidate.object,
                entity_type="SKILL",
                candidate=candidate,
                now=now,
            ),
        )
        previous_relation = await self._repository.get_current_relation(
            workspace_id=workspace_id,
            source_entity_id=entities[0].entity_id,
            target_entity_id=entities[1].entity_id,
            relation_type=candidate.predicate,
            for_update=True,
        )
        if previous_relation is not None:
            previous_relation.valid_to = now
        relation = KnowledgeRelation(
            workspace_id=workspace_id,
            relation_id=f"krel_{uuid4().hex}",
            source_entity_id=entities[0].entity_id,
            target_entity_id=entities[1].entity_id,
            relation_type=candidate.predicate,
            version_id=version.version_id,
            confidence=candidate.final_confidence,
            evidence_text="\n".join(dict.fromkeys(item.text for item in selected)),
            valid_from=now,
            valid_to=None,
        )
        self._repository.add_relation(relation)
        await self._repository.flush()
        evidence_rows = tuple(
            EntityEvidence(
                workspace_id=workspace_id,
                evidence_id=f"kev_{uuid4().hex}",
                entity_id=None,
                relation_id=relation.relation_id,
                version_id=version.version_id,
                evidence_text=item.text,
                source_url=item.source_url,
                content_hash=item.content_hash,
                extraction_model=version.extraction_model or "unknown",
                prompt_version=version.prompt_version or "unknown",
                schema_version=version.schema_version,
                locator_json={
                    "document_id": item.document_id,
                    "start_offset": item.start_offset,
                    "end_offset": item.end_offset,
                    "source_type": item.source_type.value,
                    "trust_score": item.trust_score,
                },
            )
            for item in selected
        )
        for item in evidence_rows:
            self._repository.add_evidence(item)
        await self._repository.flush()
        session = getattr(self._repository, "_session", None)
        if session is not None and hasattr(session, "execute"):
            await emit_outbox_event(
                session,
                workspace_id=workspace_id,
                topic="artifex.events.catalog",
                event_type="knowledge_document.upserted",
                aggregate_type="knowledge_document",
                aggregate_id=knowledge_document.document_id,
                payload={
                    "document_id": knowledge_document.document_id,
                    "version_id": version.version_id,
                    "evidence_count": len(evidence_rows),
                },
            )
        return PersistedDynamicKnowledge(
            version=version,
            entities=entities,
            relation=relation,
            evidence=evidence_rows,
        )

    async def _ensure_knowledge_source(
        self,
        *,
        workspace_id: str,
        evidence: tuple[EvidenceSpan, ...],
    ) -> KnowledgeSource:
        """Ensure the internal RAG source exists before its document is written.

        A persisted dynamic-knowledge document uses a workspace-stable RAG
        source identity because one accepted claim may be corroborated by
        several fetched URLs.  The individual URL remains on every
        ``EntityEvidence`` row; this catalog row is the stable source owner
        required by the document/version foreign-key chain.
        """

        source_id = self._rag_source_id(workspace_id)
        source = await self._repository.get_source(
            workspace_id=workspace_id,
            source_id=source_id,
        )
        domains = sorted(
            {
                urlsplit(item.source_url).hostname
                for item in evidence
                if urlsplit(item.source_url).hostname
            }
        )
        trust_score = max((item.trust_score for item in evidence), default=0.0)
        source_type = evidence[0].source_type.value if evidence else "unknown"
        if source is None:
            source = KnowledgeSource(
                workspace_id=workspace_id,
                source_id=source_id,
                name="ARTIFEX Dynamic Knowledge RAG",
                domains=domains,
                source_type=source_type,
                trust_score=trust_score,
                knowledge_domains=["dynamic_knowledge"],
                status=KnowledgeSourceStatus.ACTIVE.value,
            )
            self._repository.add_source(source)
        else:
            source.domains = sorted(set(source.domains or ()) | set(domains))
            source.trust_score = max(float(source.trust_score), trust_score)
            source.status = KnowledgeSourceStatus.ACTIVE.value
        await self._repository.flush()
        return source

    @staticmethod
    def _rag_source_id(workspace_id: str) -> str:
        return f"src_rag_{sha256(workspace_id.encode()).hexdigest()[:32]}"

    async def _get_or_create_knowledge_document(
        self,
        *,
        workspace_id: str,
        stable_key: str,
        evidence: tuple[EvidenceSpan, ...],
        candidate: KnowledgeCandidate,
        now: datetime,
        source_id: str,
    ) -> KnowledgeDocument:
        canonical_url = "rag://knowledge/" + sha256(stable_key.encode()).hexdigest()
        content = "\n".join(item.text for item in evidence)
        document = await self._repository.get_document_by_url(
            workspace_id=workspace_id, canonical_url=canonical_url, for_update=True
        )
        if document is None:
            document = KnowledgeDocument(
                workspace_id=workspace_id,
                document_id=f"kdoc_{uuid4().hex}",
                source_id=source_id,
                url=canonical_url,
                canonical_url=canonical_url,
                title=stable_key,
                content_hash=sha256(content.encode()).hexdigest(),
                content_location=None,
                published_at=None,
                updated_at=None,
                first_seen_at=now,
                fetched_at=now,
                status=KnowledgeDocumentStatus.ACTIVE.value,
                metadata_json={
                    "evidence_source_count": len(
                        {item.source_url for item in evidence}
                    ),
                    "gate_profile": str(
                        candidate.metadata.get("gate_profile", "production")
                    ),
                },
            )
            self._repository.add_document(document)
        else:
            document.source_id = source_id
            document.content_hash = sha256(content.encode()).hexdigest()
            document.fetched_at = now
            document.metadata_json = {
                **dict(document.metadata_json),
                "evidence_source_count": len({item.source_url for item in evidence}),
                "gate_profile": str(
                    candidate.metadata.get("gate_profile", "production")
                ),
            }
        await self._repository.flush()
        return document

    async def _get_or_create_entity(
        self,
        *,
        workspace_id: str,
        name: str,
        entity_type: str,
        candidate: KnowledgeCandidate,
        now: datetime,
    ) -> KnowledgeEntity:
        canonical = " ".join(name.split()).casefold()
        entity = await self._repository.get_entity(
            workspace_id=workspace_id,
            canonical_name=canonical,
            entity_type=entity_type,
            for_update=True,
        )
        if entity is None:
            entity = KnowledgeEntity(
                workspace_id=workspace_id,
                entity_id=f"kent_{uuid4().hex}",
                canonical_name=canonical,
                entity_type=entity_type,
                knowledge_class="dynamic",
                description=None,
                aliases=[name],
                confidence=candidate.final_confidence,
                trust_score=candidate.source_score,
                freshness_score=candidate.recency_score,
                quality_score=candidate.evidence_quality_score,
                first_seen_at=now,
                last_seen_at=now,
                status=KnowledgeEntityStatus.ACTIVE.value,
                metadata_json={},
            )
            self._repository.add_entity(entity)
        else:
            entity.last_seen_at = now
            entity.confidence = candidate.final_confidence
            entity.trust_score = candidate.source_score
            entity.freshness_score = candidate.recency_score
            entity.quality_score = candidate.evidence_quality_score
        await self._repository.flush()
        return entity


__all__ = [
    "DynamicKnowledgeClaim",
    "DynamicKnowledgeExtraction",
    "DynamicKnowledgeLLMExtractor",
    "DynamicLLMExtractionResult",
    "PersistedDynamicKnowledge",
    "PostgresVersionedKnowledgeStore",
]
