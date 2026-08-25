"""Authoritative PostgreSQL models for dynamic knowledge ingestion."""

from __future__ import annotations

from datetime import datetime
from enum import StrEnum
from uuid import uuid4

from sqlalchemy import CheckConstraint, Computed, DateTime, ForeignKey, Index, Integer, JSON, Numeric, String, Text, UniqueConstraint, func, text
from sqlalchemy.dialects.postgresql import TSVECTOR
from sqlalchemy.orm import Mapped, mapped_column

from artifex.models.base import WorkspaceScoped
from artifex.models.data_source import Base


class KnowledgeSourceStatus(StrEnum):
    ACTIVE = "active"
    INACTIVE = "inactive"


class KnowledgeDocumentStatus(StrEnum):
    ACTIVE = "active"
    SUPERSEDED = "superseded"
    REVIEW = "review"
    DELETED = "deleted"
    FAILED = "failed"


class KnowledgeClass(StrEnum):
    FOUNDATIONAL = "foundational"
    DYNAMIC = "dynamic"


class KnowledgeEntityStatus(StrEnum):
    ACTIVE = "active"
    ARCHIVED = "archived"


class IngestionJobStatus(StrEnum):
    PENDING = "pending"
    RUNNING = "running"
    SUCCEEDED = "succeeded"
    FAILED = "failed"


class SkillCandidateStatus(StrEnum):
    NEW = "new"
    VERIFIED = "verified"
    REJECTED = "rejected"
    MERGED = "merged"


class KnowledgeSource(WorkspaceScoped, Base):
    __tablename__ = "knowledge_sources"
    __table_args__ = (
        UniqueConstraint("workspace_id", "source_id", name="uq_knowledge_sources_workspace_source"),
        CheckConstraint("trust_score >= 0 AND trust_score <= 1", name="ck_knowledge_sources_trust_score"),
        CheckConstraint("status IN ('active', 'inactive')", name="ck_knowledge_sources_status"),
    )

    source_id: Mapped[str] = mapped_column(String(100), primary_key=True)
    name: Mapped[str] = mapped_column(String(200), nullable=False)
    domains: Mapped[list[str]] = mapped_column(JSON, nullable=False, default=list)
    source_type: Mapped[str] = mapped_column(String(50), nullable=False)
    trust_score: Mapped[float] = mapped_column(Numeric(5, 4), nullable=False)
    knowledge_domains: Mapped[list[str]] = mapped_column(JSON, nullable=False, default=list)
    status: Mapped[str] = mapped_column(String(20), nullable=False, default=KnowledgeSourceStatus.ACTIVE.value)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, server_default=func.now(), onupdate=func.now())


class KnowledgeDocument(WorkspaceScoped, Base):
    __tablename__ = "dynamic_knowledge_documents"
    __table_args__ = (
        UniqueConstraint("workspace_id", "canonical_url", name="uq_dynamic_knowledge_documents_workspace_url"),
        Index("ix_dynamic_knowledge_documents_content_hash", "workspace_id", "content_hash"),
        CheckConstraint("status IN ('active', 'superseded', 'review', 'deleted', 'failed')", name="ck_dynamic_knowledge_documents_status"),
    )

    document_id: Mapped[str] = mapped_column(String(120), primary_key=True, default=lambda: f"kdoc_{uuid4().hex}")
    source_id: Mapped[str] = mapped_column(String(100), nullable=False)
    url: Mapped[str] = mapped_column(Text, nullable=False)
    canonical_url: Mapped[str] = mapped_column(Text, nullable=False)
    title: Mapped[str] = mapped_column(String(500), nullable=False)
    content_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    content_location: Mapped[str | None] = mapped_column(Text)
    published_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    updated_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    first_seen_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, server_default=func.now())
    fetched_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, server_default=func.now())
    status: Mapped[str] = mapped_column(String(20), nullable=False, default=KnowledgeDocumentStatus.ACTIVE.value)
    metadata_json: Mapped[dict] = mapped_column(JSON, nullable=False, default=dict)


class KnowledgeVersion(WorkspaceScoped, Base):
    __tablename__ = "dynamic_knowledge_versions"
    __table_args__ = (
        UniqueConstraint("workspace_id", "document_id", "version_no", name="uq_dynamic_knowledge_versions_document_version"),
        CheckConstraint("quality_score >= 0 AND quality_score <= 1", name="ck_dynamic_knowledge_versions_quality_score"),
        CheckConstraint("status IN ('active', 'superseded', 'review', 'deleted', 'failed')", name="ck_dynamic_knowledge_versions_status"),
        Index(
            "ix_dynamic_knowledge_versions_document_id",
            "workspace_id",
            "document_id",
        ),
        Index(
            "uq_dynamic_knowledge_versions_one_active",
            "workspace_id",
            "document_id",
            unique=True,
            postgresql_where=text("status = 'active'"),
        ),
    )

    version_id: Mapped[str] = mapped_column(String(120), primary_key=True, default=lambda: f"kver_{uuid4().hex}")
    document_id: Mapped[str] = mapped_column(
        String(120),
        ForeignKey("dynamic_knowledge_documents.document_id", ondelete="RESTRICT"),
        nullable=False,
    )
    version_no: Mapped[int] = mapped_column(Integer, nullable=False)
    content_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    quality_score: Mapped[float] = mapped_column(Numeric(5, 4), nullable=False)
    extraction_model: Mapped[str | None] = mapped_column(String(200))
    prompt_version: Mapped[str | None] = mapped_column(String(100))
    schema_version: Mapped[str] = mapped_column(String(100), nullable=False, default="dynamic-knowledge/1.0")
    valid_from: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, server_default=func.now())
    valid_to: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    status: Mapped[str] = mapped_column(String(20), nullable=False, default=KnowledgeDocumentStatus.ACTIVE.value)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, server_default=func.now())


class KnowledgeEntity(WorkspaceScoped, Base):
    __tablename__ = "dynamic_knowledge_entities"
    __table_args__ = (
        UniqueConstraint("workspace_id", "canonical_name", "entity_type", name="uq_dynamic_knowledge_entities_name_type"),
        CheckConstraint("confidence >= 0 AND confidence <= 1", name="ck_dynamic_knowledge_entities_confidence"),
        CheckConstraint("trust_score >= 0 AND trust_score <= 1", name="ck_dynamic_knowledge_entities_trust_score"),
        CheckConstraint("freshness_score >= 0 AND freshness_score <= 1", name="ck_dynamic_knowledge_entities_freshness_score"),
        CheckConstraint("quality_score >= 0 AND quality_score <= 1", name="ck_dynamic_knowledge_entities_quality_score"),
        CheckConstraint("knowledge_class IN ('foundational', 'dynamic')", name="ck_dynamic_knowledge_entities_class"),
    )

    entity_id: Mapped[str] = mapped_column(String(120), primary_key=True, default=lambda: f"kent_{uuid4().hex}")
    canonical_name: Mapped[str] = mapped_column(String(300), nullable=False)
    entity_type: Mapped[str] = mapped_column(String(50), nullable=False)
    knowledge_class: Mapped[str] = mapped_column(String(20), nullable=False, default=KnowledgeClass.DYNAMIC.value)
    description: Mapped[str | None] = mapped_column(Text)
    aliases: Mapped[list[str]] = mapped_column(JSON, nullable=False, default=list)
    confidence: Mapped[float] = mapped_column(Numeric(5, 4), nullable=False)
    trust_score: Mapped[float] = mapped_column(Numeric(5, 4), nullable=False)
    freshness_score: Mapped[float] = mapped_column(Numeric(5, 4), nullable=False)
    quality_score: Mapped[float] = mapped_column(Numeric(5, 4), nullable=False)
    first_seen_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, server_default=func.now())
    last_seen_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, server_default=func.now())
    status: Mapped[str] = mapped_column(String(20), nullable=False, default=KnowledgeEntityStatus.ACTIVE.value)
    metadata_json: Mapped[dict] = mapped_column(JSON, nullable=False, default=dict)


class KnowledgeRelation(WorkspaceScoped, Base):
    __tablename__ = "dynamic_knowledge_relations"
    __table_args__ = (
        UniqueConstraint("workspace_id", "source_entity_id", "target_entity_id", "relation_type", "version_id", name="uq_dynamic_knowledge_relations_version_edge"),
        CheckConstraint("confidence >= 0 AND confidence <= 1", name="ck_dynamic_knowledge_relations_confidence"),
        Index(
            "ix_dynamic_knowledge_relations_source_entity",
            "workspace_id",
            "source_entity_id",
        ),
        Index(
            "ix_dynamic_knowledge_relations_target_entity",
            "workspace_id",
            "target_entity_id",
        ),
        Index(
            "ix_dynamic_knowledge_relations_version",
            "workspace_id",
            "version_id",
        ),
    )

    relation_id: Mapped[str] = mapped_column(String(120), primary_key=True, default=lambda: f"krel_{uuid4().hex}")
    source_entity_id: Mapped[str] = mapped_column(String(120), ForeignKey("dynamic_knowledge_entities.entity_id", ondelete="RESTRICT"), nullable=False)
    target_entity_id: Mapped[str] = mapped_column(String(120), ForeignKey("dynamic_knowledge_entities.entity_id", ondelete="RESTRICT"), nullable=False)
    relation_type: Mapped[str] = mapped_column(String(50), nullable=False)
    version_id: Mapped[str] = mapped_column(String(120), ForeignKey("dynamic_knowledge_versions.version_id", ondelete="RESTRICT"), nullable=False)
    confidence: Mapped[float] = mapped_column(Numeric(5, 4), nullable=False)
    evidence_text: Mapped[str] = mapped_column(Text, nullable=False)
    valid_from: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, server_default=func.now())
    valid_to: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, server_default=func.now())


class EntityEvidence(WorkspaceScoped, Base):
    __tablename__ = "dynamic_knowledge_entity_evidence"
    __table_args__ = (
        CheckConstraint(
            "(entity_id IS NOT NULL AND relation_id IS NULL) OR "
            "(entity_id IS NULL AND relation_id IS NOT NULL)",
            name="ck_dynamic_knowledge_evidence_one_subject",
        ),
        Index(
            "ix_dynamic_knowledge_entity_evidence_entity",
            "workspace_id",
            "entity_id",
        ),
        Index(
            "ix_dynamic_knowledge_entity_evidence_relation",
            "workspace_id",
            "relation_id",
        ),
        Index(
            "ix_dynamic_knowledge_entity_evidence_version",
            "workspace_id",
            "version_id",
        ),
        Index(
            "ix_dynamic_knowledge_entity_evidence_search_vector",
            "search_vector",
            postgresql_using="gin",
        ),
    )

    evidence_id: Mapped[str] = mapped_column(String(120), primary_key=True, default=lambda: f"kev_{uuid4().hex}")
    entity_id: Mapped[str | None] = mapped_column(String(120), ForeignKey("dynamic_knowledge_entities.entity_id", ondelete="RESTRICT"))
    relation_id: Mapped[str | None] = mapped_column(String(120), ForeignKey("dynamic_knowledge_relations.relation_id", ondelete="RESTRICT"))
    version_id: Mapped[str] = mapped_column(String(120), ForeignKey("dynamic_knowledge_versions.version_id", ondelete="RESTRICT"), nullable=False)
    evidence_text: Mapped[str] = mapped_column(Text, nullable=False)
    source_url: Mapped[str] = mapped_column(Text, nullable=False)
    content_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    extraction_model: Mapped[str] = mapped_column(String(200), nullable=False)
    prompt_version: Mapped[str] = mapped_column(String(100), nullable=False)
    schema_version: Mapped[str] = mapped_column(String(100), nullable=False)
    locator_json: Mapped[dict] = mapped_column(JSON, nullable=False, default=dict)
    search_text: Mapped[str] = mapped_column(
        Text,
        Computed("coalesce(evidence_text, '') || ' ' || coalesce(source_url, '')", persisted=True),
        nullable=False,
    )
    search_vector: Mapped[str] = mapped_column(
        TSVECTOR,
        # PostgreSQL generated columns cannot reference another generated
        # column, so this expression intentionally mirrors ``search_text``.
        Computed(
            "to_tsvector('simple', coalesce(evidence_text, '') || ' ' || "
            "coalesce(source_url, ''))",
            persisted=True,
        ),
        nullable=False,
    )
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, server_default=func.now())


class ExtractionCache(WorkspaceScoped, Base):
    __tablename__ = "dynamic_knowledge_extraction_cache"
    __table_args__ = (
        UniqueConstraint("workspace_id", "content_hash", "model", "prompt_version", "schema_version", name="uq_dynamic_knowledge_extraction_cache_fingerprint"),
    )

    cache_id: Mapped[str] = mapped_column(String(120), primary_key=True, default=lambda: f"kcache_{uuid4().hex}")
    content_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    model: Mapped[str] = mapped_column(String(200), nullable=False)
    prompt_version: Mapped[str] = mapped_column(String(100), nullable=False)
    schema_version: Mapped[str] = mapped_column(String(100), nullable=False)
    extraction_payload: Mapped[dict] = mapped_column(JSON, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, server_default=func.now())


class SkillCandidate(WorkspaceScoped, Base):
    __tablename__ = "knowledge_skill_candidates"
    __table_args__ = (
        UniqueConstraint("workspace_id", "normalized_name", name="uq_knowledge_skill_candidates_name"),
        CheckConstraint("status IN ('new', 'verified', 'rejected', 'merged')", name="ck_knowledge_skill_candidates_status"),
        CheckConstraint("corroboration_score >= 0 AND corroboration_score <= 1", name="ck_knowledge_skill_candidates_corroboration"),
    )

    candidate_id: Mapped[str] = mapped_column(String(120), primary_key=True, default=lambda: f"kcand_{uuid4().hex}")
    normalized_name: Mapped[str] = mapped_column(String(300), nullable=False)
    entity_id: Mapped[str | None] = mapped_column(String(120))
    first_seen_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, server_default=func.now())
    mention_count: Mapped[int] = mapped_column(Integer, nullable=False, default=1, server_default="1")
    corroboration_score: Mapped[float] = mapped_column(Numeric(5, 4), nullable=False, default=0, server_default="0")
    status: Mapped[str] = mapped_column(String(20), nullable=False, default=SkillCandidateStatus.NEW.value)


class IngestionJob(WorkspaceScoped, Base):
    __tablename__ = "dynamic_knowledge_ingestion_jobs"
    __table_args__ = (
        UniqueConstraint("workspace_id", "version_id", name="uq_dynamic_knowledge_ingestion_jobs_version"),
        Index("ix_dynamic_knowledge_ingestion_jobs_claim", "status", "next_attempt_at", "locked_until"),
        CheckConstraint("status IN ('pending', 'running', 'succeeded', 'failed')", name="ck_dynamic_knowledge_ingestion_jobs_status"),
    )

    job_id: Mapped[str] = mapped_column(String(120), primary_key=True, default=lambda: f"king_{uuid4().hex}")
    document_id: Mapped[str | None] = mapped_column(String(120), ForeignKey("dynamic_knowledge_documents.document_id", ondelete="RESTRICT"), index=True)
    version_id: Mapped[str | None] = mapped_column(String(120), ForeignKey("dynamic_knowledge_versions.version_id", ondelete="RESTRICT"), index=True)
    status: Mapped[str] = mapped_column(String(20), nullable=False, default=IngestionJobStatus.PENDING.value)
    attempt_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0, server_default="0")
    locked_by: Mapped[str | None] = mapped_column(String(200))
    locked_until: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    next_attempt_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, server_default=func.now())
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    metrics: Mapped[dict] = mapped_column(JSON, nullable=False, default=dict)
    error_message: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, server_default=func.now())


__all__ = [
    "EntityEvidence", "ExtractionCache", "IngestionJob", "IngestionJobStatus",
    "KnowledgeClass", "KnowledgeDocument", "KnowledgeDocumentStatus", "KnowledgeEntity",
    "KnowledgeEntityStatus", "KnowledgeRelation", "KnowledgeSource", "KnowledgeSourceStatus",
    "KnowledgeVersion", "SkillCandidate", "SkillCandidateStatus",
]
