from __future__ import annotations

from datetime import datetime
from decimal import Decimal
from typing import Any

from sqlalchemy import (
    BigInteger,
    Boolean,
    CheckConstraint,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    Numeric,
    String,
    Text,
    UniqueConstraint,
    func,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from artifex.models.base import Base, WorkspaceScoped


class JobStatusObservation(WorkspaceScoped, Base):
    __tablename__ = "job_status_observations"
    __table_args__ = (
        UniqueConstraint(
            "workspace_id",
            "refresh_attempt_id",
            name="uq_job_status_observations_refresh_attempt",
        ),
        CheckConstraint(
            "observed_status IN ('active', 'inactive', 'closed', 'unknown')",
            name="ck_job_status_observations_status",
        ),
        CheckConstraint(
            "evidence_type IN ('source_api', 'page_marker', 'http_state', "
            "'partner_feed', 'manual_review', 'imported_metadata')",
            name="ck_job_status_observations_evidence_type",
        ),
        CheckConstraint(
            "observation_origin IN ('realtime', 'partner', 'manual', 'backfill')",
            name="ck_job_status_observations_origin",
        ),
        CheckConstraint(
            "confidence IS NULL OR (confidence >= 0 AND confidence <= 1)",
            name="ck_job_status_observations_confidence",
        ),
        CheckConstraint(
            "evidence_payload IS NULL OR "
            "octet_length(evidence_payload::text) <= 8192",
            name="ck_job_status_observations_evidence_payload_size",
        ),
        Index(
            "ix_job_status_observations_posting_observed",
            "workspace_id",
            "raw_posting_id",
            "observed_at",
        ),
        Index(
            "ix_job_status_observations_status_observed",
            "workspace_id",
            "observed_status",
            "observed_at",
        ),
    )

    observation_id: Mapped[str] = mapped_column(String, primary_key=True)
    refresh_attempt_id: Mapped[str | None] = mapped_column(String(100))
    raw_posting_id: Mapped[str] = mapped_column(
        ForeignKey("raw_job_postings.raw_posting_id", ondelete="CASCADE"),
        nullable=False,
    )
    observed_status: Mapped[str] = mapped_column(String(20), nullable=False)
    observed_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False
    )
    evidence_type: Mapped[str] = mapped_column(String(30), nullable=False)
    evidence_digest: Mapped[str] = mapped_column(String(64), nullable=False)
    evidence_payload: Mapped[dict[str, Any] | None] = mapped_column(JSONB)
    source_snapshot_ref: Mapped[str | None] = mapped_column(Text)
    classification_policy_version: Mapped[str] = mapped_column(
        String(255), nullable=False
    )
    confidence: Mapped[Decimal | None] = mapped_column(Numeric(5, 4))
    observation_origin: Mapped[str] = mapped_column(String(30), nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )


class JobStatusRefreshState(WorkspaceScoped, Base):
    __tablename__ = "job_status_refresh_states"
    __table_args__ = (
        UniqueConstraint(
            "workspace_id",
            "raw_posting_id",
            name="uq_job_status_refresh_states_posting",
        ),
        CheckConstraint(
            "refreshability IN "
            "('eligible', 'unrefreshable', 'paused', 'disabled')",
            name="ck_job_status_refresh_states_refreshability",
        ),
        CheckConstraint(
            "status IN ('pending', 'running', 'waiting', 'suspended')",
            name="ck_job_status_refresh_states_status",
        ),
        CheckConstraint(
            "attempt_count >= 0 AND consecutive_failures >= 0 "
            "AND pending_status_count >= 0",
            name="ck_job_status_refresh_states_counts",
        ),
        CheckConstraint(
            "pending_status IS NULL OR "
            "pending_status IN ('active', 'inactive', 'closed', 'unknown')",
            name="ck_job_status_refresh_states_pending_status",
        ),
        CheckConstraint(
            "last_http_status IS NULL OR "
            "(last_http_status >= 100 AND last_http_status <= 599)",
            name="ck_job_status_refresh_states_http_status",
        ),
        CheckConstraint(
            "(locked_by IS NULL AND locked_until IS NULL) OR "
            "(locked_by IS NOT NULL AND locked_until IS NOT NULL)",
            name="ck_job_status_refresh_states_lease_pair",
        ),
        CheckConstraint(
            "(status = 'running' AND locked_by IS NOT NULL "
            "AND locked_until IS NOT NULL AND refresh_attempt_id IS NOT NULL) "
            "OR (status <> 'running' AND locked_by IS NULL "
            "AND locked_until IS NULL)",
            name="ck_job_status_refresh_states_running_lease",
        ),
        CheckConstraint(
            "refreshability <> 'eligible' OR "
            "normalized_source_url IS NOT NULL",
            name="ck_job_status_refresh_states_eligible_identity",
        ),
        CheckConstraint(
            "(pending_status IS NULL AND pending_status_count = 0 "
            "AND pending_status_first_seen_at IS NULL) OR "
            "(pending_status IS NOT NULL AND pending_status_count > 0 "
            "AND pending_status_first_seen_at IS NOT NULL)",
            name="ck_job_status_refresh_states_pending_confirmation",
        ),
        Index(
            "ix_job_status_refresh_states_due",
            "status",
            "next_refresh_at",
            "locked_until",
        ),
    )

    raw_posting_id: Mapped[str] = mapped_column(
        ForeignKey("raw_job_postings.raw_posting_id", ondelete="CASCADE"),
        primary_key=True,
    )
    refreshability: Mapped[str] = mapped_column(String(30), nullable=False)
    normalized_source_url: Mapped[str | None] = mapped_column(Text)
    status: Mapped[str] = mapped_column(String(20), nullable=False)
    next_refresh_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    last_attempt_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    last_success_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    last_http_status: Mapped[int | None] = mapped_column(Integer)
    consecutive_failures: Mapped[int] = mapped_column(
        Integer,
        nullable=False,
        default=0,
    )
    last_error_code: Mapped[str | None] = mapped_column(String(100))
    pending_status: Mapped[str | None] = mapped_column(String(20))
    pending_status_count: Mapped[int] = mapped_column(
        Integer,
        nullable=False,
        default=0,
    )
    pending_status_first_seen_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True)
    )
    etag: Mapped[str | None] = mapped_column(Text)
    last_modified: Mapped[str | None] = mapped_column(Text)
    locked_by: Mapped[str | None] = mapped_column(String(200))
    locked_until: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    attempt_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    refresh_attempt_id: Mapped[str | None] = mapped_column(String(100))
    disabled_reason: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        server_default=func.now(),
        onupdate=func.now(),
    )


class JobContentCorpusSnapshot(WorkspaceScoped, Base):
    __tablename__ = "job_content_corpus_snapshots"
    __table_args__ = (
        CheckConstraint(
            "record_count >= 0",
            name="ck_job_content_corpus_snapshots_record_count",
        ),
        UniqueConstraint(
            "workspace_id",
            "filter_digest",
            "detector_policy_version",
            name="uq_job_content_corpus_snapshots_filter_policy",
        ),
    )

    corpus_snapshot_id: Mapped[str] = mapped_column(String, primary_key=True)
    corpus_scope: Mapped[str] = mapped_column(String(50), nullable=False)
    filter_definition: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False)
    filter_digest: Mapped[str] = mapped_column(String(64), nullable=False)
    record_count: Mapped[int] = mapped_column(Integer, nullable=False)
    minimum_source_time: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True)
    )
    maximum_source_time: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True)
    )
    detector_policy_version: Mapped[str] = mapped_column(
        String(100), nullable=False
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )


class JobContentCorpusMember(WorkspaceScoped, Base):
    __tablename__ = "job_content_corpus_members"
    __table_args__ = (
        Index(
            "ix_job_content_corpus_members_posting",
            "workspace_id",
            "raw_posting_id",
            "corpus_snapshot_id",
        ),
    )

    corpus_snapshot_id: Mapped[str] = mapped_column(
        ForeignKey(
            "job_content_corpus_snapshots.corpus_snapshot_id",
            ondelete="CASCADE",
        ),
        primary_key=True,
    )
    raw_posting_id: Mapped[str] = mapped_column(
        ForeignKey("raw_job_postings.raw_posting_id", ondelete="CASCADE"),
        primary_key=True,
    )
    cleaned_content_hash: Mapped[str] = mapped_column(
        String(64), nullable=False
    )
    projection_hash: Mapped[str] = mapped_column(String(64), nullable=False)


class JobContentLexicalIndexState(WorkspaceScoped, Base):
    __tablename__ = "job_content_lexical_index_states"
    __table_args__ = (
        UniqueConstraint(
            "workspace_id",
            "projection_version",
            name="uq_job_content_lexical_index_states_version",
        ),
        CheckConstraint(
            "index_revision >= 0 AND record_count >= 0",
            name="ck_job_content_lexical_index_states_counts",
        ),
    )

    lexical_index_state_id: Mapped[str] = mapped_column(String, primary_key=True)
    projection_version: Mapped[str] = mapped_column(String(100), nullable=False)
    index_revision: Mapped[int] = mapped_column(
        BigInteger, nullable=False, default=0, server_default=text("0")
    )
    record_count: Mapped[int] = mapped_column(
        Integer, nullable=False, default=0, server_default=text("0")
    )
    minimum_source_time: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True)
    )
    maximum_source_time: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True)
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        server_default=func.now(),
        onupdate=func.now(),
    )


class JobContentLexicalProjection(WorkspaceScoped, Base):
    __tablename__ = "job_content_lexical_projections"
    __table_args__ = (
        UniqueConstraint(
            "workspace_id",
            "raw_posting_id",
            "projection_version",
            name="uq_job_content_lexical_projections_posting_version",
        ),
        CheckConstraint(
            "index_revision > 0",
            name="ck_job_content_lexical_projections_revision",
        ),
        Index(
            "ix_job_content_lexical_projections_lookup",
            "workspace_id",
            "projection_version",
            "index_revision",
        ),
        Index(
            "ix_job_content_lexical_projections_projection_hash",
            "workspace_id",
            "projection_version",
            "projection_hash",
        ),
        Index(
            "ix_job_content_lexical_projections_content_hash",
            "workspace_id",
            "projection_version",
            "cleaned_content_hash",
        ),
        Index(
            "ix_job_content_lexical_projections_trgm_gist",
            "workspace_id",
            "projection_version",
            "projection_text",
            postgresql_using="gist",
            postgresql_ops={
                "projection_text": "public.gist_trgm_ops(siglen=64)"
            },
        ),
    )

    lexical_projection_id: Mapped[str] = mapped_column(String, primary_key=True)
    raw_posting_id: Mapped[str] = mapped_column(
        ForeignKey("raw_job_postings.raw_posting_id", ondelete="CASCADE"),
        nullable=False,
    )
    cleaned_content_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    projection_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    projection_version: Mapped[str] = mapped_column(String(100), nullable=False)
    projection_text: Mapped[str] = mapped_column(Text, nullable=False)
    index_revision: Mapped[int] = mapped_column(BigInteger, nullable=False)
    indexed_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        server_default=func.now(),
        onupdate=func.now(),
    )


class JobContentRelation(WorkspaceScoped, Base):
    __tablename__ = "job_content_relations"
    __table_args__ = (
        UniqueConstraint(
            "workspace_id",
            "left_raw_posting_id",
            "right_raw_posting_id",
            "detector_version",
            "corpus_snapshot_id",
            name="uq_job_content_relations_pair_detector_corpus",
        ),
        CheckConstraint(
            "left_raw_posting_id < right_raw_posting_id",
            name="ck_job_content_relations_ordered_pair",
        ),
        CheckConstraint(
            "relation_type IN ('UNIQUE_WITHIN_CORPUS', "
            "'EXACT_CONTENT_DUPLICATE', 'SAME_POSTING_REPOST', 'REVISION_OF', "
            "'TEMPLATE_SIMILAR_TO', 'CONTENT_DERIVED_FROM_CANDIDATE', "
            "'UNRELATED', 'INCONCLUSIVE')",
            name="ck_job_content_relations_type",
        ),
        CheckConstraint(
            "relation_direction IN ('left_to_right', 'right_to_left', 'undirected')",
            name="ck_job_content_relations_direction",
        ),
        CheckConstraint(
            "candidate_recall_mode IN ('lexical_only', 'lexical_and_embedding')",
            name="ck_job_content_relations_recall_mode",
        ),
        CheckConstraint(
            "review_status IN ('candidate', 'auto_supported')",
            name="ck_job_content_relations_review_status",
        ),
        CheckConstraint(
            "decision_source = 'rule'",
            name="ck_job_content_relations_decision_source",
        ),
        CheckConstraint(
            "copied_span_ratio >= 0 AND copied_span_ratio <= 1 "
            "AND ngram_jaccard >= 0 AND ngram_jaccard <= 1 "
            "AND template_overlap_ratio >= 0 AND template_overlap_ratio <= 1 "
            "AND metadata_consistency >= 0 AND metadata_consistency <= 1 "
            "AND chronology_confidence >= 0 AND chronology_confidence <= 1",
            name="ck_job_content_relations_metrics",
        ),
        CheckConstraint(
            "semantic_similarity IS NULL OR "
            "(semantic_similarity >= 0 AND semantic_similarity <= 1)",
            name="ck_job_content_relations_semantic_similarity",
        ),
        CheckConstraint(
            "directional_derivation_risk_score IS NULL OR "
            "(directional_derivation_risk_score >= 0 "
            "AND directional_derivation_risk_score <= 100)",
            name="ck_job_content_relations_risk_score",
        ),
        Index(
            "ix_job_content_relations_left_assessed",
            "workspace_id",
            "left_raw_posting_id",
            "assessed_at",
        ),
        Index(
            "ix_job_content_relations_right_assessed",
            "workspace_id",
            "right_raw_posting_id",
            "assessed_at",
        ),
    )

    relation_id: Mapped[str] = mapped_column(String, primary_key=True)
    left_raw_posting_id: Mapped[str] = mapped_column(
        ForeignKey("raw_job_postings.raw_posting_id", ondelete="CASCADE"),
        nullable=False,
    )
    right_raw_posting_id: Mapped[str] = mapped_column(
        ForeignKey("raw_job_postings.raw_posting_id", ondelete="CASCADE"),
        nullable=False,
    )
    relation_type: Mapped[str] = mapped_column(String(50), nullable=False)
    relation_direction: Mapped[str] = mapped_column(String(30), nullable=False)
    candidate_source_raw_posting_id: Mapped[str | None] = mapped_column(
        ForeignKey("raw_job_postings.raw_posting_id", ondelete="SET NULL")
    )
    lineage_root_id: Mapped[str | None] = mapped_column(
        ForeignKey("raw_job_postings.raw_posting_id", ondelete="SET NULL")
    )
    exact_hash_match: Mapped[bool] = mapped_column(Boolean, nullable=False)
    copied_span_ratio: Mapped[Decimal] = mapped_column(Numeric(5, 4), nullable=False)
    ngram_jaccard: Mapped[Decimal] = mapped_column(Numeric(5, 4), nullable=False)
    semantic_similarity: Mapped[Decimal | None] = mapped_column(Numeric(5, 4))
    template_overlap_ratio: Mapped[Decimal] = mapped_column(
        Numeric(5, 4), nullable=False
    )
    metadata_consistency: Mapped[Decimal] = mapped_column(
        Numeric(5, 4), nullable=False
    )
    chronology_confidence: Mapped[Decimal] = mapped_column(
        Numeric(5, 4), nullable=False
    )
    directional_derivation_risk_score: Mapped[Decimal | None] = mapped_column(
        Numeric(5, 2)
    )
    left_evidence_segment_ids: Mapped[list[str]] = mapped_column(
        JSONB, nullable=False
    )
    right_evidence_segment_ids: Mapped[list[str]] = mapped_column(
        JSONB, nullable=False
    )
    corpus_snapshot_id: Mapped[str] = mapped_column(
        ForeignKey(
            "job_content_corpus_snapshots.corpus_snapshot_id",
            ondelete="RESTRICT",
        ),
        nullable=False,
    )
    candidate_recall_mode: Mapped[str] = mapped_column(String(40), nullable=False)
    detector_version: Mapped[str] = mapped_column(String(100), nullable=False)
    embedding_model_version: Mapped[str | None] = mapped_column(String(200))
    decision_source: Mapped[str] = mapped_column(String(30), nullable=False)
    review_status: Mapped[str] = mapped_column(String(30), nullable=False)
    assessed_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )


class JobEmbeddingProjectionState(WorkspaceScoped, Base):
    __tablename__ = "job_embedding_projection_states"
    __table_args__ = (
        UniqueConstraint(
            "workspace_id",
            "raw_posting_id",
            "projection_version",
            "embedding_model",
            "embedding_dimension",
            name="uq_job_embedding_projection_states_projection",
        ),
        CheckConstraint(
            "projection_status IN ('pending', 'indexed', 'failed')",
            name="ck_job_embedding_projection_states_status",
        ),
        CheckConstraint(
            "embedding_dimension > 0 AND retry_count >= 0",
            name="ck_job_embedding_projection_states_dimensions_retry",
        ),
        Index(
            "ix_job_embedding_projection_states_status",
            "workspace_id",
            "projection_status",
            "created_at",
        ),
    )

    projection_state_id: Mapped[str] = mapped_column(String, primary_key=True)
    raw_posting_id: Mapped[str] = mapped_column(
        ForeignKey("raw_job_postings.raw_posting_id", ondelete="CASCADE"),
        nullable=False,
    )
    projection_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    projection_version: Mapped[str] = mapped_column(String(100), nullable=False)
    embedding_model: Mapped[str] = mapped_column(String(200), nullable=False)
    embedding_dimension: Mapped[int] = mapped_column(Integer, nullable=False)
    qdrant_collection: Mapped[str] = mapped_column(String(200), nullable=False)
    qdrant_point_id: Mapped[str] = mapped_column(String(100), nullable=False)
    projection_status: Mapped[str] = mapped_column(String(20), nullable=False)
    indexed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    last_error_code: Mapped[str | None] = mapped_column(String(100))
    retry_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        server_default=func.now(),
        onupdate=func.now(),
    )


__all__ = [
    "JobContentCorpusMember",
    "JobContentCorpusSnapshot",
    "JobContentLexicalIndexState",
    "JobContentLexicalProjection",
    "JobContentRelation",
    "JobEmbeddingProjectionState",
    "JobStatusRefreshState",
    "JobStatusObservation",
]
