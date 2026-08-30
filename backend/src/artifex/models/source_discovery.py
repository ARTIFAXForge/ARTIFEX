from __future__ import annotations

from datetime import datetime
from decimal import Decimal
from enum import StrEnum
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


class EndpointType(StrEnum):
    AUTO = "auto"
    LISTING = "listing"
    SITEMAP = "sitemap"
    API = "api"
    RSS = "rss"
    SEARCH = "search"
    DETAIL_SEED = "detail_seed"


class FetchMode(StrEnum):
    AUTO = "auto"
    HTTP = "http"
    BROWSER = "browser"


class EndpointStatus(StrEnum):
    PENDING = "pending"
    ACTIVE = "active"
    DEGRADED = "degraded"
    DISABLED = "disabled"


class CrawlProfileStatus(StrEnum):
    DRAFT = "draft"
    TESTING = "testing"
    ACTIVE = "active"
    FAILED = "failed"
    SUPERSEDED = "superseded"


class CrawlRunType(StrEnum):
    INCREMENTAL = "incremental"
    EXTENDED = "extended"
    FULL = "full"
    REPAIR = "repair"
    PROBE = "probe"
    REPROFILE = "reprofile"


class CrawlTriggerType(StrEnum):
    MANUAL = "manual"
    SCHEDULED = "scheduled"
    LOCATOR_REPAIR = "locator_repair"
    SYSTEM = "system"


class CrawlRunStatus(StrEnum):
    PENDING = "pending"
    RUNNING = "running"
    SUCCEEDED = "succeeded"
    FAILED = "failed"
    CANCELLED = "cancelled"


class CandidateStatus(StrEnum):
    DISCOVERED = "discovered"
    PENDING_REVIEW = "pending_review"
    APPROVED = "approved"
    QUEUED = "queued"
    FETCHING = "fetching"
    INGESTED = "ingested"
    KNOWN = "known"
    DISMISSED = "dismissed"
    RETRYABLE_FAILED = "retryable_failed"
    PERMANENT_FAILED = "permanent_failed"


class LocatorType(StrEnum):
    DETAIL_URL = "detail_url"
    CANONICAL_URL = "canonical_url"
    API_RESOURCE = "api_resource"
    LISTING_POSITION = "listing_position"
    CATEGORY_PATH = "category_path"
    SITE_SEARCH = "site_search"
    SITEMAP_ENTRY = "sitemap_entry"


class LocatorStatus(StrEnum):
    HEALTHY = "healthy"
    DEGRADED = "degraded"
    INVALID = "invalid"
    SUPERSEDED = "superseded"


class DataSourceEndpoint(WorkspaceScoped, Base):
    __tablename__ = "data_source_endpoints"
    __table_args__ = (
        UniqueConstraint(
            "workspace_id",
            "source_id",
            "url",
            name="uq_data_source_endpoints_source_url",
        ),
        CheckConstraint(
            "endpoint_type IN ('auto', 'listing', 'sitemap', 'api', 'rss', "
            "'search', 'detail_seed')",
            name="ck_data_source_endpoints_type",
        ),
        CheckConstraint(
            "fetch_mode IN ('auto', 'http', 'browser')",
            name="ck_data_source_endpoints_fetch_mode",
        ),
        CheckConstraint(
            "endpoint_status IN ('pending', 'active', 'degraded', 'disabled')",
            name="ck_data_source_endpoints_status",
        ),
        CheckConstraint("priority >= 0", name="ck_data_source_endpoints_priority"),
        Index(
            "ix_data_source_endpoints_source_enabled_priority",
            "workspace_id",
            "source_id",
            "enabled",
            "priority",
        ),
    )

    endpoint_id: Mapped[str] = mapped_column(String, primary_key=True)
    source_id: Mapped[str] = mapped_column(
        ForeignKey("data_sources.source_id", ondelete="CASCADE"),
        nullable=False,
    )
    name: Mapped[str] = mapped_column(String(200), nullable=False)
    url: Mapped[str] = mapped_column(Text, nullable=False)
    endpoint_type: Mapped[str] = mapped_column(String(30), nullable=False)
    fetch_mode: Mapped[str] = mapped_column(String(20), nullable=False)
    scope_json: Mapped[dict[str, Any]] = mapped_column(
        JSONB,
        nullable=False,
        default=dict,
        server_default=text("'{}'::jsonb"),
    )
    priority: Mapped[int] = mapped_column(
        Integer, nullable=False, default=100, server_default=text("100")
    )
    enabled: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=True, server_default=text("true")
    )
    endpoint_status: Mapped[str] = mapped_column(
        String(20),
        nullable=False,
        default=EndpointStatus.PENDING.value,
        server_default=EndpointStatus.PENDING.value,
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


class CrawlProfile(WorkspaceScoped, Base):
    __tablename__ = "crawl_profiles"
    __table_args__ = (
        UniqueConstraint(
            "workspace_id",
            "source_id",
            "version",
            name="uq_crawl_profiles_source_version",
        ),
        CheckConstraint("version > 0", name="ck_crawl_profiles_version"),
        CheckConstraint(
            "confidence >= 0 AND confidence <= 1",
            name="ck_crawl_profiles_confidence",
        ),
        CheckConstraint(
            "profile_status IN ('draft', 'testing', 'active', 'failed', "
            "'superseded')",
            name="ck_crawl_profiles_status",
        ),
        Index(
            "ix_crawl_profiles_source_status_version",
            "workspace_id",
            "source_id",
            "profile_status",
            "version",
        ),
    )

    profile_id: Mapped[str] = mapped_column(String, primary_key=True)
    source_id: Mapped[str] = mapped_column(
        ForeignKey("data_sources.source_id", ondelete="CASCADE"),
        nullable=False,
    )
    version: Mapped[int] = mapped_column(Integer, nullable=False)
    profile_json: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False)
    confidence: Mapped[Decimal] = mapped_column(Numeric(5, 4), nullable=False)
    test_report_json: Mapped[dict[str, Any]] = mapped_column(
        JSONB,
        nullable=False,
        default=dict,
        server_default=text("'{}'::jsonb"),
    )
    profile_status: Mapped[str] = mapped_column(String(20), nullable=False)
    created_by: Mapped[str] = mapped_column(String(50), nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
    activated_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class CrawlRun(WorkspaceScoped, Base):
    __tablename__ = "crawl_runs"
    __table_args__ = (
        CheckConstraint(
            "run_type IN ('incremental', 'extended', 'full', 'repair', "
            "'probe', 'reprofile')",
            name="ck_crawl_runs_type",
        ),
        CheckConstraint(
            "trigger_type IN ('manual', 'scheduled', 'locator_repair', 'system')",
            name="ck_crawl_runs_trigger_type",
        ),
        CheckConstraint(
            "status IN ('pending', 'running', 'succeeded', 'failed', 'cancelled')",
            name="ck_crawl_runs_status",
        ),
        CheckConstraint(
            "pages_fetched >= 0 AND items_discovered >= 0 AND known_items >= 0 "
            "AND new_candidates >= 0 AND new_jobs_created >= 0 "
            "AND locator_updates >= 0 AND failed_items >= 0",
            name="ck_crawl_runs_counts",
        ),
        CheckConstraint("attempt_count >= 0", name="ck_crawl_runs_attempt_count"),
        CheckConstraint(
            "(locked_by IS NULL) = (locked_until IS NULL)",
            name="ck_crawl_runs_lease_pair",
        ),
        UniqueConstraint(
            "workspace_id", "dedupe_key", name="uq_crawl_runs_dedupe_key"
        ),
        Index(
            "ix_crawl_runs_claim",
            "status",
            "locked_until",
            "created_at",
        ),
        Index(
            "ix_crawl_runs_source_created",
            "workspace_id",
            "source_id",
            "created_at",
        ),
    )

    run_id: Mapped[str] = mapped_column(String, primary_key=True)
    source_id: Mapped[str] = mapped_column(
        ForeignKey("data_sources.source_id", ondelete="CASCADE"), nullable=False
    )
    endpoint_id: Mapped[str | None] = mapped_column(
        ForeignKey("data_source_endpoints.endpoint_id", ondelete="SET NULL")
    )
    profile_id: Mapped[str | None] = mapped_column(
        ForeignKey("crawl_profiles.profile_id", ondelete="SET NULL")
    )
    run_type: Mapped[str] = mapped_column(String(20), nullable=False)
    trigger_type: Mapped[str] = mapped_column(String(30), nullable=False)
    status: Mapped[str] = mapped_column(String(20), nullable=False)
    requested_endpoint_ids: Mapped[list[str] | None] = mapped_column(JSONB)
    reason: Mapped[str | None] = mapped_column(String(500))
    dedupe_key: Mapped[str | None] = mapped_column(String(300))
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    pages_fetched: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    items_discovered: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    known_items: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    new_candidates: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    new_jobs_created: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    locator_updates: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    failed_items: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    error_summary: Mapped[str | None] = mapped_column(Text)
    stats_json: Mapped[dict[str, Any]] = mapped_column(
        JSONB,
        nullable=False,
        default=dict,
        server_default=text("'{}'::jsonb"),
    )
    locked_by: Mapped[str | None] = mapped_column(String(200))
    locked_until: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    attempt_count: Mapped[int] = mapped_column(
        Integer, nullable=False, default=0, server_default=text("0")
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


class DiscoveryCheckpoint(WorkspaceScoped, Base):
    __tablename__ = "discovery_checkpoints"
    __table_args__ = (
        UniqueConstraint(
            "workspace_id",
            "endpoint_id",
            name="uq_discovery_checkpoints_endpoint",
        ),
        CheckConstraint(
            "checkpoint_type IN ('cursor', 'page', 'sitemap', 'none')",
            name="ck_discovery_checkpoints_type",
        ),
    )

    checkpoint_id: Mapped[str] = mapped_column(String, primary_key=True)
    endpoint_id: Mapped[str] = mapped_column(
        ForeignKey("data_source_endpoints.endpoint_id", ondelete="CASCADE"),
        nullable=False,
    )
    profile_id: Mapped[str] = mapped_column(
        ForeignKey("crawl_profiles.profile_id", ondelete="CASCADE"),
        nullable=False,
    )
    checkpoint_type: Mapped[str] = mapped_column(String(20), nullable=False)
    checkpoint_json: Mapped[dict[str, Any]] = mapped_column(
        JSONB,
        nullable=False,
        default=dict,
        server_default=text("'{}'::jsonb"),
    )
    last_successful_run_id: Mapped[str | None] = mapped_column(
        ForeignKey("crawl_runs.run_id", ondelete="SET NULL")
    )
    last_full_scan_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        server_default=func.now(),
        onupdate=func.now(),
    )


class JobCandidate(WorkspaceScoped, Base):
    __tablename__ = "job_candidates"
    __table_args__ = (
        UniqueConstraint(
            "workspace_id",
            "source_id",
            "source_job_key",
            name="uq_job_candidates_source_key",
        ),
        CheckConstraint(
            "candidate_status IN ('discovered', 'pending_review', 'approved', "
            "'queued', 'fetching', 'ingested', 'known', 'dismissed', "
            "'retryable_failed', 'permanent_failed')",
            name="ck_job_candidates_status",
        ),
        CheckConstraint("attempt_count >= 0", name="ck_job_candidates_attempt_count"),
        CheckConstraint(
            "(locked_by IS NULL) = (locked_until IS NULL)",
            name="ck_job_candidates_lease_pair",
        ),
        Index(
            "ix_job_candidates_claim",
            "candidate_status",
            "next_retry_at",
            "locked_until",
            "first_discovered_at",
        ),
        Index(
            "ix_job_candidates_workspace_run_first",
            "workspace_id",
            "crawl_run_id",
            "first_discovered_at",
            "candidate_id",
        ),
        # 上面那条在 workspace 之后先按 crawl_run_id 排，所以「本工作区、这个时间
        # 段内的候选」这种纯时间范围用不上它。Dashboard 的按日发现桶正是这种查询。
        Index(
            "ix_job_candidates_workspace_first_discovered",
            "workspace_id",
            "first_discovered_at",
            "candidate_id",
        ),
        Index(
            "ix_job_candidates_unassigned_review_source",
            "workspace_id",
            "source_id",
            "crawl_run_id",
            postgresql_where=text(
                "import_task_id IS NULL AND candidate_status IN "
                "('discovered', 'retryable_failed')"
            ),
        ),
    )

    candidate_id: Mapped[str] = mapped_column(String, primary_key=True)
    source_id: Mapped[str] = mapped_column(
        ForeignKey("data_sources.source_id", ondelete="CASCADE"), nullable=False
    )
    endpoint_id: Mapped[str] = mapped_column(
        ForeignKey("data_source_endpoints.endpoint_id", ondelete="RESTRICT"),
        nullable=False,
    )
    crawl_run_id: Mapped[str] = mapped_column(
        ForeignKey("crawl_runs.run_id", ondelete="RESTRICT"), nullable=False
    )
    source_job_key: Mapped[str] = mapped_column(Text, nullable=False)
    identity_kind: Mapped[str] = mapped_column(String(30), nullable=False)
    external_job_id: Mapped[str | None] = mapped_column(Text)
    observed_detail_url: Mapped[str | None] = mapped_column(Text)
    observed_title: Mapped[str | None] = mapped_column(String(300))
    observed_location: Mapped[str | None] = mapped_column(String(200))
    observed_date_posted: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True)
    )
    discovery_context_json: Mapped[dict[str, Any]] = mapped_column(
        JSONB,
        nullable=False,
        default=dict,
        server_default=text("'{}'::jsonb"),
    )
    candidate_status: Mapped[str] = mapped_column(String(30), nullable=False)
    import_task_id: Mapped[str | None] = mapped_column(
        ForeignKey("import_tasks.task_id", ondelete="SET NULL")
    )
    attempt_count: Mapped[int] = mapped_column(
        Integer, nullable=False, default=0, server_default=text("0")
    )
    next_retry_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    last_error: Mapped[str | None] = mapped_column(Text)
    locked_by: Mapped[str | None] = mapped_column(String(200))
    locked_until: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    first_discovered_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        server_default=func.now(),
        onupdate=func.now(),
    )


class JobSourceBinding(WorkspaceScoped, Base):
    __tablename__ = "job_source_bindings"
    __table_args__ = (
        UniqueConstraint(
            "workspace_id",
            "source_id",
            "source_job_key",
            name="uq_job_source_bindings_source_key",
        ),
        Index(
            "ix_job_source_bindings_job",
            "workspace_id",
            "job_id",
        ),
    )

    binding_id: Mapped[str] = mapped_column(String, primary_key=True)
    job_id: Mapped[str] = mapped_column(
        ForeignKey("jobs.job_id", ondelete="CASCADE"), nullable=False
    )
    source_id: Mapped[str] = mapped_column(
        ForeignKey("data_sources.source_id", ondelete="RESTRICT"), nullable=False
    )
    source_job_key: Mapped[str] = mapped_column(Text, nullable=False)
    external_job_id: Mapped[str | None] = mapped_column(Text)
    current_locator_id: Mapped[str | None] = mapped_column(
        ForeignKey("job_locators.locator_id", ondelete="SET NULL", use_alter=True),
        nullable=True,
    )
    first_discovered_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False
    )
    last_observed_in_listing_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True)
    )
    last_locator_verified_at: Mapped[datetime | None] = mapped_column(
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


class JobLocator(WorkspaceScoped, Base):
    __tablename__ = "job_locators"
    __table_args__ = (
        UniqueConstraint(
            "workspace_id",
            "binding_id",
            "locator_type",
            "locator_fingerprint",
            name="uq_job_locators_binding_fingerprint",
        ),
        CheckConstraint(
            "locator_type IN ('detail_url', 'canonical_url', 'api_resource', "
            "'listing_position', 'category_path', 'site_search', 'sitemap_entry')",
            name="ck_job_locators_type",
        ),
        CheckConstraint(
            "locator_status IN ('healthy', 'degraded', 'invalid', 'superseded')",
            name="ck_job_locators_status",
        ),
        CheckConstraint(
            "health_score >= 0 AND health_score <= 1",
            name="ck_job_locators_health_score",
        ),
        CheckConstraint("priority >= 0", name="ck_job_locators_priority"),
        CheckConstraint(
            "consecutive_failures >= 0",
            name="ck_job_locators_consecutive_failures",
        ),
        Index(
            "ix_job_locators_binding_rank",
            "workspace_id",
            "binding_id",
            "locator_status",
            "priority",
            "health_score",
        ),
    )

    locator_id: Mapped[str] = mapped_column(String, primary_key=True)
    binding_id: Mapped[str] = mapped_column(
        ForeignKey("job_source_bindings.binding_id", ondelete="CASCADE"),
        nullable=False,
    )
    locator_type: Mapped[str] = mapped_column(String(30), nullable=False)
    locator_json: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False)
    locator_fingerprint: Mapped[str] = mapped_column(String(64), nullable=False)
    priority: Mapped[int] = mapped_column(Integer, nullable=False)
    health_score: Mapped[Decimal] = mapped_column(
        Numeric(5, 4), nullable=False, default=Decimal("1")
    )
    locator_status: Mapped[str] = mapped_column(String(20), nullable=False)
    profile_id: Mapped[str | None] = mapped_column(
        ForeignKey("crawl_profiles.profile_id", ondelete="SET NULL")
    )
    last_success_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    last_failure_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    consecutive_failures: Mapped[int] = mapped_column(
        Integer, nullable=False, default=0, server_default=text("0")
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


class JobDiscoveryOccurrence(WorkspaceScoped, Base):
    __tablename__ = "job_discovery_occurrences"
    __table_args__ = (
        Index(
            "ix_job_discovery_occurrences_binding_observed",
            "workspace_id",
            "binding_id",
            "observed_at",
        ),
        Index(
            "ix_job_discovery_occurrences_retention",
            "observed_at",
        ),
    )

    occurrence_id: Mapped[int] = mapped_column(
        BigInteger, primary_key=True, autoincrement=True
    )
    binding_id: Mapped[str] = mapped_column(
        ForeignKey("job_source_bindings.binding_id", ondelete="CASCADE"),
        nullable=False,
    )
    crawl_run_id: Mapped[str] = mapped_column(
        ForeignKey("crawl_runs.run_id", ondelete="CASCADE"), nullable=False
    )
    endpoint_id: Mapped[str] = mapped_column(
        ForeignKey("data_source_endpoints.endpoint_id", ondelete="RESTRICT"),
        nullable=False,
    )
    listing_url: Mapped[str] = mapped_column(Text, nullable=False)
    page_no: Mapped[int | None] = mapped_column(Integer)
    cursor_token: Mapped[str | None] = mapped_column(Text)
    item_index: Mapped[int | None] = mapped_column(Integer)
    observed_detail_url: Mapped[str | None] = mapped_column(Text)
    observed_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )


__all__ = [
    "CandidateStatus",
    "CrawlProfile",
    "CrawlProfileStatus",
    "CrawlRun",
    "CrawlRunStatus",
    "CrawlRunType",
    "CrawlTriggerType",
    "DataSourceEndpoint",
    "DiscoveryCheckpoint",
    "EndpointStatus",
    "EndpointType",
    "FetchMode",
    "JobCandidate",
    "JobDiscoveryOccurrence",
    "JobLocator",
    "JobSourceBinding",
    "LocatorStatus",
    "LocatorType",
]
