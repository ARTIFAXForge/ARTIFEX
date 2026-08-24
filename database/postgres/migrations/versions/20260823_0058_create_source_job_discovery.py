"""create source job discovery and locator persistence

Revision ID: 20260823_0058
Revises: 20260822_0056
Create Date: 2026-08-23
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "20260823_0058"
down_revision: str | Sequence[str] | None = "20260822_0056"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def _workspace_column() -> sa.Column:
    return sa.Column("workspace_id", sa.String(), nullable=False)


def _workspace_fk(table_name: str) -> sa.ForeignKeyConstraint:
    return sa.ForeignKeyConstraint(
        ["workspace_id"],
        ["workspaces.workspace_id"],
        name=f"fk_{table_name}_workspace_id_workspaces",
        ondelete="RESTRICT",
    )


def _timestamps() -> tuple[sa.Column, sa.Column]:
    return (
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.now(),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.now(),
            nullable=False,
        ),
    )


def upgrade() -> None:
    op.drop_constraint("ck_data_sources_status", "data_sources", type_="check")
    op.create_check_constraint(
        "ck_data_sources_status",
        "data_sources",
        "status IN ('pending_probe', 'active', 'degraded', 'paused', "
        "'authorization_required', 'unsupported', 'inactive')",
    )
    op.add_column(
        "data_sources",
        sa.Column(
            "allowed_domains",
            postgresql.JSONB(astext_type=sa.Text()),
            server_default=sa.text("'[]'::jsonb"),
            nullable=False,
        ),
    )
    op.add_column(
        "data_sources",
        sa.Column(
            "crawl_enabled",
            sa.Boolean(),
            server_default=sa.text("false"),
            nullable=False,
        ),
    )
    op.add_column(
        "data_sources",
        sa.Column(
            "crawl_interval_seconds",
            sa.Integer(),
            server_default=sa.text("3600"),
            nullable=False,
        ),
    )
    op.add_column(
        "data_sources",
        sa.Column(
            "health_score",
            sa.Numeric(5, 4),
            server_default=sa.text("1"),
            nullable=False,
        ),
    )
    op.add_column(
        "data_sources",
        sa.Column(
            "consecutive_failures",
            sa.Integer(),
            server_default=sa.text("0"),
            nullable=False,
        ),
    )
    op.add_column(
        "data_sources",
        sa.Column("last_probe_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.add_column(
        "data_sources",
        sa.Column("last_discovery_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.add_column(
        "data_sources",
        sa.Column("last_success_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.add_column(
        "data_sources",
        sa.Column("next_discovery_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.create_check_constraint(
        "ck_data_sources_crawl_interval",
        "data_sources",
        "crawl_interval_seconds >= 300 AND crawl_interval_seconds <= 604800",
    )
    op.create_check_constraint(
        "ck_data_sources_health_score",
        "data_sources",
        "health_score >= 0 AND health_score <= 1",
    )
    op.create_check_constraint(
        "ck_data_sources_consecutive_failures",
        "data_sources",
        "consecutive_failures >= 0",
    )
    op.create_index(
        "ix_data_sources_next_discovery",
        "data_sources",
        ["workspace_id", "crawl_enabled", "next_discovery_at"],
    )

    op.create_table(
        "data_source_endpoints",
        _workspace_column(),
        sa.Column("endpoint_id", sa.String(), nullable=False),
        sa.Column("source_id", sa.String(), nullable=False),
        sa.Column("name", sa.String(length=200), nullable=False),
        sa.Column("url", sa.Text(), nullable=False),
        sa.Column("endpoint_type", sa.String(length=30), nullable=False),
        sa.Column("fetch_mode", sa.String(length=20), nullable=False),
        sa.Column(
            "scope_json",
            postgresql.JSONB(astext_type=sa.Text()),
            server_default=sa.text("'{}'::jsonb"),
            nullable=False,
        ),
        sa.Column("priority", sa.Integer(), server_default="100", nullable=False),
        sa.Column(
            "enabled", sa.Boolean(), server_default=sa.text("true"), nullable=False
        ),
        sa.Column(
            "endpoint_status",
            sa.String(length=20),
            server_default="pending",
            nullable=False,
        ),
        *_timestamps(),
        sa.CheckConstraint(
            "endpoint_type IN ('auto', 'listing', 'sitemap', 'api', 'rss', "
            "'search', 'detail_seed')",
            name="ck_data_source_endpoints_type",
        ),
        sa.CheckConstraint(
            "fetch_mode IN ('auto', 'http', 'browser')",
            name="ck_data_source_endpoints_fetch_mode",
        ),
        sa.CheckConstraint(
            "endpoint_status IN ('pending', 'active', 'degraded', 'disabled')",
            name="ck_data_source_endpoints_status",
        ),
        sa.CheckConstraint("priority >= 0", name="ck_data_source_endpoints_priority"),
        sa.ForeignKeyConstraint(
            ["source_id"],
            ["data_sources.source_id"],
            name="fk_data_source_endpoints_source_id_data_sources",
            ondelete="CASCADE",
        ),
        _workspace_fk("data_source_endpoints"),
        sa.PrimaryKeyConstraint("endpoint_id"),
        sa.UniqueConstraint(
            "workspace_id",
            "source_id",
            "url",
            name="uq_data_source_endpoints_source_url",
        ),
    )
    op.create_index(
        "ix_data_source_endpoints_source_enabled_priority",
        "data_source_endpoints",
        ["workspace_id", "source_id", "enabled", "priority"],
    )
    op.create_index(
        "ix_data_source_endpoints_workspace_id",
        "data_source_endpoints",
        ["workspace_id"],
    )

    op.create_table(
        "crawl_profiles",
        _workspace_column(),
        sa.Column("profile_id", sa.String(), nullable=False),
        sa.Column("source_id", sa.String(), nullable=False),
        sa.Column("version", sa.Integer(), nullable=False),
        sa.Column(
            "profile_json", postgresql.JSONB(astext_type=sa.Text()), nullable=False
        ),
        sa.Column("confidence", sa.Numeric(5, 4), nullable=False),
        sa.Column(
            "test_report_json",
            postgresql.JSONB(astext_type=sa.Text()),
            server_default=sa.text("'{}'::jsonb"),
            nullable=False,
        ),
        sa.Column("profile_status", sa.String(length=20), nullable=False),
        sa.Column("created_by", sa.String(length=50), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.now(),
            nullable=False,
        ),
        sa.Column("activated_at", sa.DateTime(timezone=True), nullable=True),
        sa.CheckConstraint("version > 0", name="ck_crawl_profiles_version"),
        sa.CheckConstraint(
            "confidence >= 0 AND confidence <= 1",
            name="ck_crawl_profiles_confidence",
        ),
        sa.CheckConstraint(
            "profile_status IN ('draft', 'testing', 'active', 'failed', 'superseded')",
            name="ck_crawl_profiles_status",
        ),
        sa.ForeignKeyConstraint(
            ["source_id"],
            ["data_sources.source_id"],
            name="fk_crawl_profiles_source_id_data_sources",
            ondelete="CASCADE",
        ),
        _workspace_fk("crawl_profiles"),
        sa.PrimaryKeyConstraint("profile_id"),
        sa.UniqueConstraint(
            "workspace_id",
            "source_id",
            "version",
            name="uq_crawl_profiles_source_version",
        ),
    )
    op.create_index(
        "ix_crawl_profiles_source_status_version",
        "crawl_profiles",
        ["workspace_id", "source_id", "profile_status", "version"],
    )
    op.create_index(
        "ix_crawl_profiles_workspace_id", "crawl_profiles", ["workspace_id"]
    )
    op.add_column(
        "data_sources", sa.Column("active_profile_id", sa.String(), nullable=True)
    )
    op.create_foreign_key(
        "fk_data_sources_active_profile_id_crawl_profiles",
        "data_sources",
        "crawl_profiles",
        ["active_profile_id"],
        ["profile_id"],
        ondelete="SET NULL",
    )
    op.create_index(
        "ix_data_sources_active_profile_id",
        "data_sources",
        ["active_profile_id"],
    )

    op.create_table(
        "crawl_runs",
        _workspace_column(),
        sa.Column("run_id", sa.String(), nullable=False),
        sa.Column("source_id", sa.String(), nullable=False),
        sa.Column("endpoint_id", sa.String(), nullable=True),
        sa.Column("profile_id", sa.String(), nullable=True),
        sa.Column("run_type", sa.String(length=20), nullable=False),
        sa.Column("trigger_type", sa.String(length=30), nullable=False),
        sa.Column("status", sa.String(length=20), nullable=False),
        sa.Column(
            "requested_endpoint_ids",
            postgresql.JSONB(astext_type=sa.Text()),
            nullable=True,
        ),
        sa.Column("reason", sa.String(length=500), nullable=True),
        sa.Column("dedupe_key", sa.String(length=300), nullable=True),
        sa.Column("started_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("finished_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("pages_fetched", sa.Integer(), server_default="0", nullable=False),
        sa.Column("items_discovered", sa.Integer(), server_default="0", nullable=False),
        sa.Column("known_items", sa.Integer(), server_default="0", nullable=False),
        sa.Column("new_candidates", sa.Integer(), server_default="0", nullable=False),
        sa.Column("new_jobs_created", sa.Integer(), server_default="0", nullable=False),
        sa.Column("locator_updates", sa.Integer(), server_default="0", nullable=False),
        sa.Column("failed_items", sa.Integer(), server_default="0", nullable=False),
        sa.Column("error_summary", sa.Text(), nullable=True),
        sa.Column(
            "stats_json",
            postgresql.JSONB(astext_type=sa.Text()),
            server_default=sa.text("'{}'::jsonb"),
            nullable=False,
        ),
        sa.Column("locked_by", sa.String(length=200), nullable=True),
        sa.Column("locked_until", sa.DateTime(timezone=True), nullable=True),
        sa.Column("attempt_count", sa.Integer(), server_default="0", nullable=False),
        *_timestamps(),
        sa.CheckConstraint(
            "run_type IN ('incremental', 'extended', 'full', 'repair', "
            "'probe', 'reprofile')",
            name="ck_crawl_runs_type",
        ),
        sa.CheckConstraint(
            "trigger_type IN ('manual', 'scheduled', 'locator_repair', 'system')",
            name="ck_crawl_runs_trigger_type",
        ),
        sa.CheckConstraint(
            "status IN ('pending', 'running', 'succeeded', 'failed', 'cancelled')",
            name="ck_crawl_runs_status",
        ),
        sa.CheckConstraint(
            "pages_fetched >= 0 AND items_discovered >= 0 AND known_items >= 0 "
            "AND new_candidates >= 0 AND new_jobs_created >= 0 "
            "AND locator_updates >= 0 AND failed_items >= 0",
            name="ck_crawl_runs_counts",
        ),
        sa.CheckConstraint("attempt_count >= 0", name="ck_crawl_runs_attempt_count"),
        sa.CheckConstraint(
            "(locked_by IS NULL) = (locked_until IS NULL)",
            name="ck_crawl_runs_lease_pair",
        ),
        sa.ForeignKeyConstraint(
            ["source_id"],
            ["data_sources.source_id"],
            name="fk_crawl_runs_source_id_data_sources",
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["endpoint_id"],
            ["data_source_endpoints.endpoint_id"],
            name="fk_crawl_runs_endpoint_id_data_source_endpoints",
            ondelete="SET NULL",
        ),
        sa.ForeignKeyConstraint(
            ["profile_id"],
            ["crawl_profiles.profile_id"],
            name="fk_crawl_runs_profile_id_crawl_profiles",
            ondelete="SET NULL",
        ),
        _workspace_fk("crawl_runs"),
        sa.PrimaryKeyConstraint("run_id"),
        sa.UniqueConstraint(
            "workspace_id", "dedupe_key", name="uq_crawl_runs_dedupe_key"
        ),
    )
    op.create_index(
        "ix_crawl_runs_claim",
        "crawl_runs",
        ["status", "locked_until", "created_at"],
    )
    op.create_index(
        "ix_crawl_runs_source_created",
        "crawl_runs",
        ["workspace_id", "source_id", "created_at"],
    )
    op.create_index("ix_crawl_runs_workspace_id", "crawl_runs", ["workspace_id"])

    op.create_table(
        "discovery_checkpoints",
        _workspace_column(),
        sa.Column("checkpoint_id", sa.String(), nullable=False),
        sa.Column("endpoint_id", sa.String(), nullable=False),
        sa.Column("profile_id", sa.String(), nullable=False),
        sa.Column("checkpoint_type", sa.String(length=20), nullable=False),
        sa.Column(
            "checkpoint_json",
            postgresql.JSONB(astext_type=sa.Text()),
            server_default=sa.text("'{}'::jsonb"),
            nullable=False,
        ),
        sa.Column("last_successful_run_id", sa.String(), nullable=True),
        sa.Column("last_full_scan_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.now(),
            nullable=False,
        ),
        sa.CheckConstraint(
            "checkpoint_type IN ('cursor', 'page', 'sitemap', 'none')",
            name="ck_discovery_checkpoints_type",
        ),
        sa.ForeignKeyConstraint(
            ["endpoint_id"],
            ["data_source_endpoints.endpoint_id"],
            name="fk_discovery_checkpoints_endpoint_id_data_source_endpoints",
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["profile_id"],
            ["crawl_profiles.profile_id"],
            name="fk_discovery_checkpoints_profile_id_crawl_profiles",
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["last_successful_run_id"],
            ["crawl_runs.run_id"],
            name="fk_discovery_checkpoints_last_run_crawl_runs",
            ondelete="SET NULL",
        ),
        _workspace_fk("discovery_checkpoints"),
        sa.PrimaryKeyConstraint("checkpoint_id"),
        sa.UniqueConstraint(
            "workspace_id",
            "endpoint_id",
            name="uq_discovery_checkpoints_endpoint",
        ),
    )
    op.create_index(
        "ix_discovery_checkpoints_workspace_id",
        "discovery_checkpoints",
        ["workspace_id"],
    )

    op.create_table(
        "job_candidates",
        _workspace_column(),
        sa.Column("candidate_id", sa.String(), nullable=False),
        sa.Column("source_id", sa.String(), nullable=False),
        sa.Column("endpoint_id", sa.String(), nullable=False),
        sa.Column("crawl_run_id", sa.String(), nullable=False),
        sa.Column("source_job_key", sa.Text(), nullable=False),
        sa.Column("identity_kind", sa.String(length=30), nullable=False),
        sa.Column("external_job_id", sa.Text(), nullable=True),
        sa.Column("observed_detail_url", sa.Text(), nullable=True),
        sa.Column("observed_title", sa.String(length=300), nullable=True),
        sa.Column("observed_location", sa.String(length=200), nullable=True),
        sa.Column("observed_date_posted", sa.DateTime(timezone=True), nullable=True),
        sa.Column(
            "discovery_context_json",
            postgresql.JSONB(astext_type=sa.Text()),
            server_default=sa.text("'{}'::jsonb"),
            nullable=False,
        ),
        sa.Column("candidate_status", sa.String(length=30), nullable=False),
        sa.Column("import_task_id", sa.String(), nullable=True),
        sa.Column("attempt_count", sa.Integer(), server_default="0", nullable=False),
        sa.Column("next_retry_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("last_error", sa.Text(), nullable=True),
        sa.Column("locked_by", sa.String(length=200), nullable=True),
        sa.Column("locked_until", sa.DateTime(timezone=True), nullable=True),
        sa.Column(
            "first_discovered_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.now(),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.now(),
            nullable=False,
        ),
        sa.CheckConstraint(
            "candidate_status IN ('discovered', 'queued', 'fetching', 'ingested', "
            "'known', 'retryable_failed', 'permanent_failed')",
            name="ck_job_candidates_status",
        ),
        sa.CheckConstraint(
            "attempt_count >= 0", name="ck_job_candidates_attempt_count"
        ),
        sa.CheckConstraint(
            "(locked_by IS NULL) = (locked_until IS NULL)",
            name="ck_job_candidates_lease_pair",
        ),
        sa.ForeignKeyConstraint(
            ["source_id"],
            ["data_sources.source_id"],
            name="fk_job_candidates_source_id_data_sources",
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["endpoint_id"],
            ["data_source_endpoints.endpoint_id"],
            name="fk_job_candidates_endpoint_id_data_source_endpoints",
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["crawl_run_id"],
            ["crawl_runs.run_id"],
            name="fk_job_candidates_crawl_run_id_crawl_runs",
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["import_task_id"],
            ["import_tasks.task_id"],
            name="fk_job_candidates_import_task_id_import_tasks",
            ondelete="SET NULL",
        ),
        _workspace_fk("job_candidates"),
        sa.PrimaryKeyConstraint("candidate_id"),
        sa.UniqueConstraint(
            "workspace_id",
            "source_id",
            "source_job_key",
            name="uq_job_candidates_source_key",
        ),
    )
    op.create_index(
        "ix_job_candidates_claim",
        "job_candidates",
        [
            "candidate_status",
            "next_retry_at",
            "locked_until",
            "first_discovered_at",
        ],
    )
    op.create_index(
        "ix_job_candidates_workspace_id", "job_candidates", ["workspace_id"]
    )

    op.create_table(
        "job_source_bindings",
        _workspace_column(),
        sa.Column("binding_id", sa.String(), nullable=False),
        sa.Column("job_id", sa.String(), nullable=False),
        sa.Column("source_id", sa.String(), nullable=False),
        sa.Column("source_job_key", sa.Text(), nullable=False),
        sa.Column("external_job_id", sa.Text(), nullable=True),
        sa.Column("first_discovered_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column(
            "last_observed_in_listing_at", sa.DateTime(timezone=True), nullable=True
        ),
        sa.Column(
            "last_locator_verified_at", sa.DateTime(timezone=True), nullable=True
        ),
        *_timestamps(),
        sa.ForeignKeyConstraint(
            ["job_id"],
            ["jobs.job_id"],
            name="fk_job_source_bindings_job_id_jobs",
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["source_id"],
            ["data_sources.source_id"],
            name="fk_job_source_bindings_source_id_data_sources",
            ondelete="RESTRICT",
        ),
        _workspace_fk("job_source_bindings"),
        sa.PrimaryKeyConstraint("binding_id"),
        sa.UniqueConstraint(
            "workspace_id",
            "source_id",
            "source_job_key",
            name="uq_job_source_bindings_source_key",
        ),
    )
    op.create_index(
        "ix_job_source_bindings_job",
        "job_source_bindings",
        ["workspace_id", "job_id"],
    )
    op.create_index(
        "ix_job_source_bindings_workspace_id",
        "job_source_bindings",
        ["workspace_id"],
    )

    op.create_table(
        "job_locators",
        _workspace_column(),
        sa.Column("locator_id", sa.String(), nullable=False),
        sa.Column("binding_id", sa.String(), nullable=False),
        sa.Column("locator_type", sa.String(length=30), nullable=False),
        sa.Column(
            "locator_json", postgresql.JSONB(astext_type=sa.Text()), nullable=False
        ),
        sa.Column("locator_fingerprint", sa.String(length=64), nullable=False),
        sa.Column("priority", sa.Integer(), nullable=False),
        sa.Column("health_score", sa.Numeric(5, 4), nullable=False),
        sa.Column("locator_status", sa.String(length=20), nullable=False),
        sa.Column("profile_id", sa.String(), nullable=True),
        sa.Column("last_success_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("last_failure_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column(
            "consecutive_failures", sa.Integer(), server_default="0", nullable=False
        ),
        *_timestamps(),
        sa.CheckConstraint(
            "locator_type IN ('detail_url', 'canonical_url', 'api_resource', "
            "'listing_position', 'category_path', 'site_search', 'sitemap_entry')",
            name="ck_job_locators_type",
        ),
        sa.CheckConstraint(
            "locator_status IN ('healthy', 'degraded', 'invalid', 'superseded')",
            name="ck_job_locators_status",
        ),
        sa.CheckConstraint(
            "health_score >= 0 AND health_score <= 1",
            name="ck_job_locators_health_score",
        ),
        sa.CheckConstraint("priority >= 0", name="ck_job_locators_priority"),
        sa.CheckConstraint(
            "consecutive_failures >= 0",
            name="ck_job_locators_consecutive_failures",
        ),
        sa.ForeignKeyConstraint(
            ["binding_id"],
            ["job_source_bindings.binding_id"],
            name="fk_job_locators_binding_id_job_source_bindings",
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["profile_id"],
            ["crawl_profiles.profile_id"],
            name="fk_job_locators_profile_id_crawl_profiles",
            ondelete="SET NULL",
        ),
        _workspace_fk("job_locators"),
        sa.PrimaryKeyConstraint("locator_id"),
        sa.UniqueConstraint(
            "workspace_id",
            "binding_id",
            "locator_type",
            "locator_fingerprint",
            name="uq_job_locators_binding_fingerprint",
        ),
    )
    op.create_index(
        "ix_job_locators_binding_rank",
        "job_locators",
        [
            "workspace_id",
            "binding_id",
            "locator_status",
            "priority",
            "health_score",
        ],
    )
    op.create_index("ix_job_locators_workspace_id", "job_locators", ["workspace_id"])
    op.add_column(
        "job_source_bindings",
        sa.Column("current_locator_id", sa.String(), nullable=True),
    )
    op.create_foreign_key(
        "fk_job_source_bindings_current_locator_id_job_locators",
        "job_source_bindings",
        "job_locators",
        ["current_locator_id"],
        ["locator_id"],
        ondelete="SET NULL",
    )

    op.create_table(
        "job_discovery_occurrences",
        _workspace_column(),
        sa.Column("occurrence_id", sa.BigInteger(), autoincrement=True, nullable=False),
        sa.Column("binding_id", sa.String(), nullable=False),
        sa.Column("crawl_run_id", sa.String(), nullable=False),
        sa.Column("endpoint_id", sa.String(), nullable=False),
        sa.Column("listing_url", sa.Text(), nullable=False),
        sa.Column("page_no", sa.Integer(), nullable=True),
        sa.Column("cursor_token", sa.Text(), nullable=True),
        sa.Column("item_index", sa.Integer(), nullable=True),
        sa.Column("observed_detail_url", sa.Text(), nullable=True),
        sa.Column(
            "observed_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.now(),
            nullable=False,
        ),
        sa.ForeignKeyConstraint(
            ["binding_id"],
            ["job_source_bindings.binding_id"],
            name="fk_job_discovery_occurrences_binding_id_job_source_bindings",
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["crawl_run_id"],
            ["crawl_runs.run_id"],
            name="fk_job_discovery_occurrences_crawl_run_id_crawl_runs",
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["endpoint_id"],
            ["data_source_endpoints.endpoint_id"],
            name="fk_job_discovery_occurrences_endpoint_id_data_source_endpoints",
            ondelete="RESTRICT",
        ),
        _workspace_fk("job_discovery_occurrences"),
        sa.PrimaryKeyConstraint("occurrence_id"),
    )
    op.create_index(
        "ix_job_discovery_occurrences_binding_observed",
        "job_discovery_occurrences",
        ["workspace_id", "binding_id", "observed_at"],
    )
    op.create_index(
        "ix_job_discovery_occurrences_retention",
        "job_discovery_occurrences",
        ["observed_at"],
    )
    op.create_index(
        "ix_job_discovery_occurrences_workspace_id",
        "job_discovery_occurrences",
        ["workspace_id"],
    )


def downgrade() -> None:
    op.drop_index(
        "ix_job_discovery_occurrences_workspace_id",
        table_name="job_discovery_occurrences",
    )
    op.drop_index(
        "ix_job_discovery_occurrences_retention",
        table_name="job_discovery_occurrences",
    )
    op.drop_index(
        "ix_job_discovery_occurrences_binding_observed",
        table_name="job_discovery_occurrences",
    )
    op.drop_table("job_discovery_occurrences")
    op.drop_constraint(
        "fk_job_source_bindings_current_locator_id_job_locators",
        "job_source_bindings",
        type_="foreignkey",
    )
    op.drop_column("job_source_bindings", "current_locator_id")
    op.drop_index("ix_job_locators_workspace_id", table_name="job_locators")
    op.drop_index("ix_job_locators_binding_rank", table_name="job_locators")
    op.drop_table("job_locators")
    op.drop_index(
        "ix_job_source_bindings_workspace_id", table_name="job_source_bindings"
    )
    op.drop_index("ix_job_source_bindings_job", table_name="job_source_bindings")
    op.drop_table("job_source_bindings")
    op.drop_index("ix_job_candidates_workspace_id", table_name="job_candidates")
    op.drop_index("ix_job_candidates_claim", table_name="job_candidates")
    op.drop_table("job_candidates")
    op.drop_index(
        "ix_discovery_checkpoints_workspace_id",
        table_name="discovery_checkpoints",
    )
    op.drop_table("discovery_checkpoints")
    op.drop_index("ix_crawl_runs_workspace_id", table_name="crawl_runs")
    op.drop_index("ix_crawl_runs_source_created", table_name="crawl_runs")
    op.drop_index("ix_crawl_runs_claim", table_name="crawl_runs")
    op.drop_table("crawl_runs")
    op.drop_index("ix_data_sources_active_profile_id", table_name="data_sources")
    op.drop_constraint(
        "fk_data_sources_active_profile_id_crawl_profiles",
        "data_sources",
        type_="foreignkey",
    )
    op.drop_column("data_sources", "active_profile_id")
    op.drop_index("ix_crawl_profiles_workspace_id", table_name="crawl_profiles")
    op.drop_index(
        "ix_crawl_profiles_source_status_version", table_name="crawl_profiles"
    )
    op.drop_table("crawl_profiles")
    op.drop_index(
        "ix_data_source_endpoints_workspace_id", table_name="data_source_endpoints"
    )
    op.drop_index(
        "ix_data_source_endpoints_source_enabled_priority",
        table_name="data_source_endpoints",
    )
    op.drop_table("data_source_endpoints")
    op.drop_index("ix_data_sources_next_discovery", table_name="data_sources")
    op.drop_constraint(
        "ck_data_sources_consecutive_failures", "data_sources", type_="check"
    )
    op.drop_constraint("ck_data_sources_health_score", "data_sources", type_="check")
    op.drop_constraint("ck_data_sources_crawl_interval", "data_sources", type_="check")
    op.execute(
        sa.text(
            "UPDATE data_sources SET status = 'inactive' "
            "WHERE status NOT IN ('active', 'inactive')"
        )
    )
    op.drop_constraint("ck_data_sources_status", "data_sources", type_="check")
    op.create_check_constraint(
        "ck_data_sources_status",
        "data_sources",
        "status IN ('active', 'inactive')",
    )
    for column_name in (
        "next_discovery_at",
        "last_success_at",
        "last_discovery_at",
        "last_probe_at",
        "consecutive_failures",
        "health_score",
        "crawl_interval_seconds",
        "crawl_enabled",
        "allowed_domains",
    ):
        op.drop_column("data_sources", column_name)
