"""Global developer-ecosystem trend evidence and cache models.

The scanner runs once for the installation and its immutable evidence pool is
reused by every workspace and Job.  These tables are intentionally not
``WorkspaceScoped``: public-source observations do not belong to one tenant,
while workspace-owned profile decisions remain in the role-capability tables.
"""

from __future__ import annotations

from datetime import datetime
from typing import Any

from sqlalchemy import (
    CheckConstraint,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    LargeBinary,
    Numeric,
    String,
    Text,
    UniqueConstraint,
    func,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from artifex.models.base import Base


class EcosystemTrendScanRun(Base):
    """One bounded, auditable global source collection and clustering run."""

    __tablename__ = "ecosystem_trend_scan_runs"
    __table_args__ = (
        CheckConstraint(
            "status IN ('running', 'succeeded', 'partial', 'failed')",
            name="ck_ecosystem_trend_scan_runs_status",
        ),
        CheckConstraint(
            "evidence_count >= 0 AND matched_evidence_count >= 0 "
            "AND topic_count >= 0 AND fetch_request_count >= 0 "
            "AND web_request_count >= 0 "
            "AND cache_hit_count >= 0 AND llm_request_count >= 0 "
            "AND llm_tokens >= 0 AND duration_ms >= 0",
            name="ck_ecosystem_trend_scan_runs_metrics",
        ),
        Index(
            "ix_ecosystem_trend_scan_runs_status_finished",
            "status",
            "finished_at",
        ),
    )

    scan_run_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    previous_scan_run_id: Mapped[str | None] = mapped_column(
        ForeignKey(
            "ecosystem_trend_scan_runs.scan_run_id",
            ondelete="SET NULL",
        )
    )
    status: Mapped[str] = mapped_column(String(20), nullable=False)
    taxonomy_version: Mapped[str] = mapped_column(String(100), nullable=False)
    source_policy_version: Mapped[str] = mapped_column(String(100), nullable=False)
    requested_sources: Mapped[list[str]] = mapped_column(
        JSONB, nullable=False, default=list, server_default=text("'[]'::jsonb")
    )
    source_results: Mapped[list[dict[str, Any]]] = mapped_column(
        JSONB, nullable=False, default=list, server_default=text("'[]'::jsonb")
    )
    evidence_count: Mapped[int] = mapped_column(
        Integer, nullable=False, default=0, server_default=text("0")
    )
    matched_evidence_count: Mapped[int] = mapped_column(
        Integer, nullable=False, default=0, server_default=text("0")
    )
    topic_count: Mapped[int] = mapped_column(
        Integer, nullable=False, default=0, server_default=text("0")
    )
    fetch_request_count: Mapped[int] = mapped_column(
        Integer, nullable=False, default=0, server_default=text("0")
    )
    web_request_count: Mapped[int] = mapped_column(
        Integer, nullable=False, default=0, server_default=text("0")
    )
    cache_hit_count: Mapped[int] = mapped_column(
        Integer, nullable=False, default=0, server_default=text("0")
    )
    llm_request_count: Mapped[int] = mapped_column(
        Integer, nullable=False, default=0, server_default=text("0")
    )
    llm_tokens: Mapped[int] = mapped_column(
        Integer, nullable=False, default=0, server_default=text("0")
    )
    duration_ms: Mapped[int] = mapped_column(
        Integer, nullable=False, default=0, server_default=text("0")
    )
    stage_timings_ms: Mapped[dict[str, Any]] = mapped_column(
        JSONB, nullable=False, default=dict, server_default=text("'{}'::jsonb")
    )
    error_code: Mapped[str | None] = mapped_column(String(100))
    error_message: Mapped[str | None] = mapped_column(Text)
    started_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False
    )
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )


class EcosystemTrendEvidence(Base):
    """Content-addressed raw evidence retained independently of topic labels."""

    __tablename__ = "ecosystem_trend_evidence"
    __table_args__ = (
        CheckConstraint("rank IS NULL OR rank > 0", name="ck_ecosystem_evidence_rank"),
        CheckConstraint(
            "source_weight > 0 AND source_weight <= 1",
            name="ck_ecosystem_evidence_source_weight",
        ),
        CheckConstraint(
            "char_length(content_digest) = 64",
            name="ck_ecosystem_evidence_content_digest",
        ),
        Index("ix_ecosystem_evidence_source_published", "source_type", "published_at"),
        Index("ix_ecosystem_evidence_entity", "canonical_entity"),
    )

    evidence_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    source_type: Mapped[str] = mapped_column(String(30), nullable=False)
    source_role: Mapped[str] = mapped_column(String(40), nullable=False)
    source_item_id: Mapped[str] = mapped_column(String(500), nullable=False)
    url: Mapped[str] = mapped_column(Text, nullable=False)
    canonical_url: Mapped[str] = mapped_column(Text, nullable=False)
    title: Mapped[str] = mapped_column(Text, nullable=False)
    raw_text: Mapped[str] = mapped_column(Text, nullable=False)
    published_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    collected_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False
    )
    time_window: Mapped[str] = mapped_column(String(20), nullable=False)
    rank: Mapped[int | None] = mapped_column(Integer)
    metrics: Mapped[dict[str, Any]] = mapped_column(
        JSONB, nullable=False, default=dict, server_default=text("'{}'::jsonb")
    )
    canonical_entity: Mapped[str | None] = mapped_column(Text)
    entity_type: Mapped[str | None] = mapped_column(String(50))
    tags: Mapped[list[str]] = mapped_column(
        JSONB, nullable=False, default=list, server_default=text("'[]'::jsonb")
    )
    language: Mapped[str | None] = mapped_column(String(100))
    source_weight: Mapped[float] = mapped_column(Numeric(7, 6), nullable=False)
    content_digest: Mapped[str] = mapped_column(String(64), nullable=False)
    first_seen_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False
    )
    last_seen_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False
    )


class EcosystemTrendScanEvidence(Base):
    """Audit link preserving every evidence item seen by a scan."""

    __tablename__ = "ecosystem_trend_scan_evidence"
    __table_args__ = (Index("ix_ecosystem_scan_evidence_evidence", "evidence_id"),)

    scan_run_id: Mapped[str] = mapped_column(
        ForeignKey("ecosystem_trend_scan_runs.scan_run_id", ondelete="CASCADE"),
        primary_key=True,
    )
    evidence_id: Mapped[str] = mapped_column(
        ForeignKey("ecosystem_trend_evidence.evidence_id", ondelete="RESTRICT"),
        primary_key=True,
    )


class EcosystemTrendTopicSnapshot(Base):
    """Versioned lifecycle score for one stable capability topic."""

    __tablename__ = "ecosystem_trend_topic_snapshots"
    __table_args__ = (
        UniqueConstraint(
            "scan_run_id",
            "topic_id",
            name="uq_ecosystem_topic_snapshots_run_topic",
        ),
        CheckConstraint(
            "lifecycle_state IN ('emerging', 'rising', 'established', "
            "'declining', 'obsolete')",
            name="ck_ecosystem_topic_snapshots_lifecycle",
        ),
        CheckConstraint(
            "confidence >= 0 AND confidence <= 1",
            name="ck_ecosystem_topic_snapshots_confidence",
        ),
        Index(
            "ix_ecosystem_topic_snapshots_topic_created",
            "topic_id",
            "created_at",
        ),
    )

    topic_snapshot_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    scan_run_id: Mapped[str] = mapped_column(
        ForeignKey("ecosystem_trend_scan_runs.scan_run_id", ondelete="CASCADE"),
        nullable=False,
    )
    topic_id: Mapped[str] = mapped_column(String(100), nullable=False)
    lifecycle_state: Mapped[str] = mapped_column(String(20), nullable=False)
    confidence: Mapped[float] = mapped_column(Numeric(7, 6), nullable=False)
    signal_payload: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )


class EcosystemTrendTopicEvidence(Base):
    """Exact evidence lineage for a versioned topic snapshot."""

    __tablename__ = "ecosystem_trend_topic_evidence"
    __table_args__ = (Index("ix_ecosystem_topic_evidence_evidence", "evidence_id"),)

    topic_snapshot_id: Mapped[str] = mapped_column(
        ForeignKey(
            "ecosystem_trend_topic_snapshots.topic_snapshot_id",
            ondelete="CASCADE",
        ),
        primary_key=True,
    )
    evidence_id: Mapped[str] = mapped_column(
        ForeignKey("ecosystem_trend_evidence.evidence_id", ondelete="RESTRICT"),
        primary_key=True,
    )


class EcosystemSourceResponseCache(Base):
    """Bounded HTTP response cache shared by repeated global scans."""

    __tablename__ = "ecosystem_source_response_cache"
    __table_args__ = (
        CheckConstraint(
            "status_code >= 100 AND status_code <= 599",
            name="ck_ecosystem_source_cache_status",
        ),
        CheckConstraint(
            "char_length(content_digest) = 64",
            name="ck_ecosystem_source_cache_digest",
        ),
        Index("ix_ecosystem_source_cache_expires", "expires_at"),
    )

    cache_key: Mapped[str] = mapped_column(String(64), primary_key=True)
    source_type: Mapped[str] = mapped_column(String(30), nullable=False)
    request_url: Mapped[str] = mapped_column(Text, nullable=False)
    final_url: Mapped[str] = mapped_column(Text, nullable=False)
    status_code: Mapped[int] = mapped_column(Integer, nullable=False)
    content_type: Mapped[str] = mapped_column(String(200), nullable=False)
    body: Mapped[bytes] = mapped_column(LargeBinary, nullable=False)
    body_encoding: Mapped[str] = mapped_column(
        String(20), nullable=False, default="zlib", server_default="zlib"
    )
    content_digest: Mapped[str] = mapped_column(String(64), nullable=False)
    fetched_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False
    )
    expires_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        server_default=func.now(),
        onupdate=func.now(),
    )


class EcosystemSemanticCache(Base):
    """Optional bounded LLM adjudication cache; deterministic paths use none."""

    __tablename__ = "ecosystem_semantic_cache"
    __table_args__ = (
        CheckConstraint(
            "input_tokens >= 0 AND output_tokens >= 0 AND latency_ms >= 0",
            name="ck_ecosystem_semantic_cache_metrics",
        ),
        UniqueConstraint(
            "purpose",
            "input_digest",
            "prompt_version",
            "model_name",
            name="uq_ecosystem_semantic_cache_identity",
        ),
    )

    cache_key: Mapped[str] = mapped_column(String(64), primary_key=True)
    purpose: Mapped[str] = mapped_column(String(100), nullable=False)
    input_digest: Mapped[str] = mapped_column(String(64), nullable=False)
    prompt_version: Mapped[str] = mapped_column(String(100), nullable=False)
    model_name: Mapped[str] = mapped_column(String(300), nullable=False)
    result_payload: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False)
    input_tokens: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    output_tokens: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    latency_ms: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )


__all__ = [
    "EcosystemSemanticCache",
    "EcosystemSourceResponseCache",
    "EcosystemTrendEvidence",
    "EcosystemTrendScanEvidence",
    "EcosystemTrendScanRun",
    "EcosystemTrendTopicEvidence",
    "EcosystemTrendTopicSnapshot",
]
