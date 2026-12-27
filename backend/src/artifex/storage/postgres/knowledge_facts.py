"""Evidence-first persistence for extracted dynamic knowledge facts."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any
from uuid import uuid4

from sqlalchemy.dialects.postgresql import insert as postgres_insert
from sqlalchemy.dialects.mysql import insert as mysql_insert

from artifex.models.knowledge_store import (
    EntityEvidence,
    KnowledgeEntity,
    KnowledgeRelation,
    KnowledgeVersion,
    KnowledgeClass,
    KnowledgeEntityStatus,
)
from artifex.storage.postgres.knowledge_store import KnowledgeStoreRepository
from artifex.storage.postgres.sql_dialect import is_mysql


class EvidenceFirstValidationError(ValueError):
    """Raised when a model conclusion cannot be traced to source evidence."""


# Phase 5 deliberately keeps the 0044 schema unchanged.  The score columns on
# the canonical entity row are therefore a materialized first-observation
# snapshot, not an aggregate of all source assertions.  Per-document evidence
# remains append-only; a later phase can add assertion-level score columns and
# a documented aggregation model without silently changing historical scores.
ENTITY_SCORE_MERGE_POLICY = "first_observation_snapshot"
RELATION_ASSERTION_POLICY = "one_edge_assertion_per_version"


@dataclass(frozen=True, slots=True)
class PersistedKnowledgeFacts:
    entities: tuple[KnowledgeEntity, ...]
    relations: tuple[KnowledgeRelation, ...]
    evidence: tuple[EntityEvidence, ...]


@dataclass(frozen=True, slots=True)
class EvidenceLocator:
    text: str
    start_offset: int
    end_offset: int


@dataclass(frozen=True, slots=True)
class EvidenceValidationIssue:
    kind: str
    index: int
    subject: str
    evidence_text: str
    reason: str


@dataclass(frozen=True, slots=True)
class NormalizedExtractionEvidence:
    extracted: Any
    issues: tuple[EvidenceValidationIssue, ...]
    locators: dict[tuple[str, int], EvidenceLocator]


def normalize_entity_name(value: str) -> str:
    return " ".join(value.split()).casefold()


def locate_evidence(content: str, quote: str) -> EvidenceLocator | None:
    """Locate a quote and return offsets into the original cleaned content."""
    if not quote.strip():
        return None
    start = content.find(quote)
    if start >= 0:
        return EvidenceLocator(quote, start, start + len(quote))

    normalized_quote = " ".join(quote.split())
    normalized_content: list[str] = []
    offsets: list[int] = []
    previous_space = False
    for index, char in enumerate(content):
        if char.isspace():
            if previous_space:
                continue
            normalized_content.append(" ")
            offsets.append(index)
            previous_space = True
        else:
            normalized_content.append(char)
            offsets.append(index)
            previous_space = False
    start = "".join(normalized_content).find(normalized_quote)
    if start < 0:
        return None
    original_start = offsets[start]
    original_end = offsets[start + len(normalized_quote) - 1] + 1
    return EvidenceLocator(content[original_start:original_end], original_start, original_end)


def normalize_extraction_evidence(
    document: Any,
    extracted: Any,
    *,
    drop_invalid: bool = False,
) -> NormalizedExtractionEvidence:
    """Rebind exact source substrings and optionally drop unrepairable facts."""
    issues: list[EvidenceValidationIssue] = []
    locators: dict[tuple[str, int], EvidenceLocator] = {}
    entities = list(extracted.entities)
    relationships = list(extracted.relationships)
    for index, item in enumerate(entities):
        locator = locate_evidence(document.content, item.evidence_text)
        if locator is None:
            issues.append(EvidenceValidationIssue("entity", index, item.name, item.evidence_text, "evidence_not_found"))
        else:
            locators[("entity", index)] = locator
            entities[index] = item.model_copy(update={"evidence_text": locator.text})

    entity_names = {
        normalize_entity_name(item.name)
        for index, item in enumerate(entities)
        if ("entity", index) in locators
    }
    valid_relationships: list[KnowledgeRelation] = []
    for index, item in enumerate(relationships):
        locator = locate_evidence(document.content, item.evidence_text)
        reason = None
        if locator is None:
            reason = "evidence_not_found"
        elif normalize_entity_name(item.source) not in entity_names:
            reason = "source_entity_not_retained"
        elif normalize_entity_name(item.target) not in entity_names:
            reason = "target_entity_not_retained"
        if reason is not None:
            issues.append(EvidenceValidationIssue("relation", index, f"{item.source}->{item.target}", item.evidence_text, reason))
        else:
            locators[("relation", index)] = locator
            valid_relationships.append(item.model_copy(update={"evidence_text": locator.text}))

    if drop_invalid:
        invalid_entities = {issue.index for issue in issues if issue.kind == "entity"}
        entities = [item for index, item in enumerate(entities) if index not in invalid_entities]
        relationships = valid_relationships
    else:
        relationships = [
            item.model_copy(update={"evidence_text": locators[("relation", index)].text})
            if ("relation", index) in locators else item
            for index, item in enumerate(relationships)
        ]
    return NormalizedExtractionEvidence(
        extracted=extracted.model_copy(update={"entities": entities, "relationships": relationships}),
        issues=tuple(issues),
        locators=locators,
    )


class KnowledgeFactsRepository:
    """Persist extracted facts only when every conclusion carries evidence."""

    def __init__(self, repository: KnowledgeStoreRepository) -> None:
        self._repository = repository

    async def persist_extraction(
        self,
        *,
        workspace_id: str,
        document: Any,
        version: KnowledgeVersion,
        extracted: Any,
        trust_score: float,
    ) -> PersistedKnowledgeFacts:
        self._validate_provenance(document, version, extracted)
        self._validate_extracted_shape(extracted)
        self._validate_evidence_locators(document, extracted)
        entity_rows: dict[tuple[str, str], KnowledgeEntity] = {}
        now = datetime.now(UTC)

        for item in extracted.entities:
            key = (normalize_entity_name(item.name), item.type.value)
            if key in entity_rows:
                continue
            entity = await self._get_or_create_entity(
                workspace_id=workspace_id,
                canonical_name=key[0],
                entity_type=item.type.value,
                description=item.description or None,
                aliases=item.aliases,
                confidence=item.confidence,
                trust_score=trust_score,
                quality_score=extracted.extraction_confidence,
                now=now,
            )
            entity_rows[key] = entity

        relation_by_key: dict[tuple[str, str, str], KnowledgeRelation] = {}
        for item in extracted.relationships:
            source_key = self._find_entity(entity_rows, item.source)
            target_key = self._find_entity(entity_rows, item.target)
            if source_key is None or target_key is None:
                raise EvidenceFirstValidationError(
                    "关系端点必须先作为当前文档中的实体出现"
                )
            relation_key = (
                entity_rows[source_key].entity_id,
                entity_rows[target_key].entity_id,
                item.type.value,
            )
            relation = relation_by_key.get(relation_key)
            if relation is None:
                relation = KnowledgeRelation(
                    workspace_id=workspace_id,
                    relation_id=f"krel_{uuid4().hex}",
                    source_entity_id=relation_key[0],
                    target_entity_id=relation_key[1],
                    relation_type=relation_key[2],
                    version_id=version.version_id,
                    confidence=item.confidence,
                    evidence_text=item.evidence_text,
                    valid_from=now,
                )
                relation_by_key[relation_key] = relation
                self._repository.add_relation(relation)
            else:
                # Multiple mentions in one extraction are one relation
                # assertion for this version. Preserve the strongest model
                # confidence and retain distinct source quotes.
                relation.confidence = max(relation.confidence, item.confidence)
                if item.evidence_text not in relation.evidence_text.split("\n"):
                    relation.evidence_text = f"{relation.evidence_text}\n{item.evidence_text}"

        relations = list(relation_by_key.values())

        await self._repository.flush()
        evidence: list[EntityEvidence] = []
        for item in extracted.entities:
            entity = entity_rows[(normalize_entity_name(item.name), item.type.value)]
            evidence.append(self._new_evidence(
                workspace_id=workspace_id,
                entity_id=entity.entity_id,
                relation_id=None,
                version=version,
                document=document,
                text=item.evidence_text,
            ))
        for relation in relations:
            evidence.append(self._new_evidence(
                workspace_id=workspace_id,
                entity_id=None,
                relation_id=relation.relation_id,
                version=version,
                document=document,
                text=relation.evidence_text,
            ))
        for row in evidence:
            self._repository.add_evidence(row)
        await self._repository.flush()
        return PersistedKnowledgeFacts(tuple(entity_rows.values()), tuple(relations), tuple(evidence))

    async def _get_or_create_entity(
        self,
        *,
        workspace_id: str,
        canonical_name: str,
        entity_type: str,
        description: str | None,
        aliases: list[str],
        confidence: float,
        trust_score: float,
        quality_score: float,
        now: datetime,
    ) -> KnowledgeEntity:
        entity = await self._repository.get_entity(
            workspace_id=workspace_id,
            canonical_name=canonical_name,
            entity_type=entity_type,
            for_update=True,
        )
        if entity is not None:
            entity.last_seen_at = now
            return entity
        entity = KnowledgeEntity(
            workspace_id=workspace_id,
            entity_id=f"kent_{uuid4().hex}",
            canonical_name=canonical_name,
            entity_type=entity_type,
            knowledge_class=KnowledgeClass.DYNAMIC.value,
            description=description,
            aliases=aliases,
            confidence=confidence,
            trust_score=trust_score,
            freshness_score=1,
            quality_score=quality_score,
            first_seen_at=now,
            last_seen_at=now,
            status=KnowledgeEntityStatus.ACTIVE.value,
            metadata_json={},
        )
        entity_values = {
            column.name: getattr(entity, column.name)
            for column in KnowledgeEntity.__table__.columns
        }
        if is_mysql(getattr(self._repository, "_session", self._repository)):
            await self._repository.execute(
                mysql_insert(KnowledgeEntity)
                .prefix_with("IGNORE")
                .values(**entity_values)
            )
        else:
            statement = (
                postgres_insert(KnowledgeEntity)
                .values(**entity_values)
                .on_conflict_do_nothing(
                    index_elements=[
                        KnowledgeEntity.workspace_id,
                        KnowledgeEntity.canonical_name,
                        KnowledgeEntity.entity_type,
                    ]
                )
            )
            await self._repository.execute(statement)
        await self._repository.flush()
        existing = await self._repository.get_entity(
            workspace_id=workspace_id,
            canonical_name=canonical_name,
            entity_type=entity_type,
            for_update=True,
        )
        if existing is None:
            raise RuntimeError("entity upsert did not produce a row")
        return existing

    @staticmethod
    def _validate_extracted_shape(extracted: Any) -> None:
        entity_keys = {
            (normalize_entity_name(item.name), item.type.value)
            for item in extracted.entities
        }
        if any(not item.evidence_text.strip() for item in extracted.entities):
            raise EvidenceFirstValidationError("每个实体都必须有非空 evidence")
        if any(not item.evidence_text.strip() for item in extracted.relationships):
            raise EvidenceFirstValidationError("每个关系都必须有非空 evidence")
        for item in extracted.relationships:
            source_name = normalize_entity_name(item.source)
            target_name = normalize_entity_name(item.target)
            if not any(key[0] == source_name for key in entity_keys):
                raise EvidenceFirstValidationError("关系 source 必须属于当前抽取实体")
            if not any(key[0] == target_name for key in entity_keys):
                raise EvidenceFirstValidationError("关系 target 必须属于当前抽取实体")

    @staticmethod
    def _validate_evidence_locators(
        document: Any,
        extracted: Any,
    ) -> None:
        quotes = [
            *(item.evidence_text for item in extracted.entities),
            *(item.evidence_text for item in extracted.relationships),
        ]
        if any(locate_evidence(document.content, quote) is None for quote in quotes):
            raise EvidenceFirstValidationError(
                "evidence 必须能在 cleaned Markdown 原文中定位"
            )

    @staticmethod
    def _find_entity(
        entities: dict[tuple[str, str], KnowledgeEntity], name: str
    ) -> tuple[str, str] | None:
        normalized = normalize_entity_name(name)
        matches = [key for key in entities if key[0] == normalized]
        return matches[0] if len(matches) == 1 else None

    @staticmethod
    def _validate_provenance(
        document: Any,
        version: KnowledgeVersion,
        extracted: Any,
    ) -> None:
        if extracted.source_document_id != document.source_document_id:
            raise EvidenceFirstValidationError("抽取结果必须属于当前 source document")
        if version.content_hash != document.content_hash:
            raise EvidenceFirstValidationError("version content_hash 与 document 不一致")
        hashes = {extracted.extraction_content_hash, extracted.validation_content_hash}
        if hashes != {None} and hashes != {document.content_hash}:
            raise EvidenceFirstValidationError(
                "extraction_content_hash must equal validation_content_hash and document content_hash"
            )
        if version.extraction_model != extracted.model:
            raise EvidenceFirstValidationError("extraction model provenance 不一致")
        if version.prompt_version != extracted.prompt_version:
            raise EvidenceFirstValidationError("prompt version provenance 不一致")
        if version.schema_version != extracted.schema_version:
            raise EvidenceFirstValidationError("schema version provenance 不一致")

    @staticmethod
    def _new_evidence(
        *, workspace_id: str, entity_id: str | None, relation_id: str | None,
        version: KnowledgeVersion, document: Any, text: str,
    ) -> EntityEvidence:
        if not text.strip():
            raise EvidenceFirstValidationError("每个实体和关系都必须有非空 evidence")
        locator = locate_evidence(document.content, text)
        if locator is None:
            raise EvidenceFirstValidationError("evidence locator failed")
        return EntityEvidence(
            workspace_id=workspace_id,
            evidence_id=f"kev_{uuid4().hex}",
            entity_id=entity_id,
            relation_id=relation_id,
            version_id=version.version_id,
            evidence_text=text,
            source_url=document.canonical_url,
            content_hash=version.content_hash,
            extraction_model=version.extraction_model or "unknown",
            prompt_version=version.prompt_version or "unknown",
            schema_version=version.schema_version,
            locator_json={
                "source_document_id": document.source_document_id,
                "kind": "document_quote",
                "start_offset": locator.start_offset,
                "end_offset": locator.end_offset,
                "extraction_content_hash": document.content_hash,
                "validation_content_hash": document.content_hash,
            },
        )


__all__ = [
    "ENTITY_SCORE_MERGE_POLICY",
    "RELATION_ASSERTION_POLICY",
    "EvidenceFirstValidationError",
    "EvidenceLocator",
    "EvidenceValidationIssue",
    "KnowledgeFactsRepository",
    "NormalizedExtractionEvidence",
    "PersistedKnowledgeFacts",
    "locate_evidence",
    "normalize_extraction_evidence",
    "normalize_entity_name",
]
