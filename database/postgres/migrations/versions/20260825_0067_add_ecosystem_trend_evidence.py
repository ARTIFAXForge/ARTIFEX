"""add global developer-ecosystem trend evidence and caches

Revision ID: 20260825_0067
Revises: 20260824_0066
Create Date: 2026-08-25
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "20260825_0067"
down_revision: str | Sequence[str] | None = "20260824_0066"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    for table_name, constraint_name in (
        ("role_capability_candidates", "ck_role_capability_candidates_trend_state"),
        (
            "role_capability_profile_items",
            "ck_role_capability_profile_items_trend_state",
        ),
    ):
        op.drop_constraint(constraint_name, table_name, type_="check")
        op.create_check_constraint(
            constraint_name,
            table_name,
            "trend_state IN ('emerging', 'rising', 'established', 'stable', "
            "'declining', 'obsolete')",
        )

    op.create_table(
        "ecosystem_trend_scan_runs",
        sa.Column("scan_run_id", sa.String(length=64), nullable=False),
        sa.Column("previous_scan_run_id", sa.String(length=64), nullable=True),
        sa.Column("status", sa.String(length=20), nullable=False),
        sa.Column("taxonomy_version", sa.String(length=100), nullable=False),
        sa.Column("source_policy_version", sa.String(length=100), nullable=False),
        sa.Column(
            "requested_sources",
            postgresql.JSONB(astext_type=sa.Text()),
            server_default=sa.text("'[]'::jsonb"),
            nullable=False,
        ),
        sa.Column(
            "source_results",
            postgresql.JSONB(astext_type=sa.Text()),
            server_default=sa.text("'[]'::jsonb"),
            nullable=False,
        ),
        sa.Column("evidence_count", sa.Integer(), server_default="0", nullable=False),
        sa.Column(
            "matched_evidence_count", sa.Integer(), server_default="0", nullable=False
        ),
        sa.Column("topic_count", sa.Integer(), server_default="0", nullable=False),
        sa.Column(
            "fetch_request_count", sa.Integer(), server_default="0", nullable=False
        ),
        sa.Column(
            "web_request_count", sa.Integer(), server_default="0", nullable=False
        ),
        sa.Column("cache_hit_count", sa.Integer(), server_default="0", nullable=False),
        sa.Column(
            "llm_request_count", sa.Integer(), server_default="0", nullable=False
        ),
        sa.Column("llm_tokens", sa.Integer(), server_default="0", nullable=False),
        sa.Column("duration_ms", sa.Integer(), server_default="0", nullable=False),
        sa.Column(
            "stage_timings_ms",
            postgresql.JSONB(astext_type=sa.Text()),
            server_default=sa.text("'{}'::jsonb"),
            nullable=False,
        ),
        sa.Column("error_code", sa.String(length=100), nullable=True),
        sa.Column("error_message", sa.Text(), nullable=True),
        sa.Column("started_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("finished_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.now(),
            nullable=False,
        ),
        sa.CheckConstraint(
            "status IN ('running', 'succeeded', 'partial', 'failed')",
            name="ck_ecosystem_trend_scan_runs_status",
        ),
        sa.CheckConstraint(
            "evidence_count >= 0 AND matched_evidence_count >= 0 "
            "AND topic_count >= 0 AND fetch_request_count >= 0 "
            "AND web_request_count >= 0 "
            "AND cache_hit_count >= 0 AND llm_request_count >= 0 "
            "AND llm_tokens >= 0 AND duration_ms >= 0",
            name="ck_ecosystem_trend_scan_runs_metrics",
        ),
        sa.ForeignKeyConstraint(
            ["previous_scan_run_id"],
            ["ecosystem_trend_scan_runs.scan_run_id"],
            ondelete="SET NULL",
        ),
        sa.PrimaryKeyConstraint("scan_run_id"),
    )
    op.create_index(
        "ix_ecosystem_trend_scan_runs_status_finished",
        "ecosystem_trend_scan_runs",
        ["status", "finished_at"],
    )

    op.create_table(
        "ecosystem_trend_evidence",
        sa.Column("evidence_id", sa.String(length=64), nullable=False),
        sa.Column("source_type", sa.String(length=30), nullable=False),
        sa.Column("source_role", sa.String(length=40), nullable=False),
        sa.Column("source_item_id", sa.String(length=500), nullable=False),
        sa.Column("url", sa.Text(), nullable=False),
        sa.Column("canonical_url", sa.Text(), nullable=False),
        sa.Column("title", sa.Text(), nullable=False),
        sa.Column("raw_text", sa.Text(), nullable=False),
        sa.Column("published_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("collected_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("time_window", sa.String(length=20), nullable=False),
        sa.Column("rank", sa.Integer(), nullable=True),
        sa.Column(
            "metrics",
            postgresql.JSONB(astext_type=sa.Text()),
            server_default=sa.text("'{}'::jsonb"),
            nullable=False,
        ),
        sa.Column("canonical_entity", sa.Text(), nullable=True),
        sa.Column("entity_type", sa.String(length=50), nullable=True),
        sa.Column(
            "tags",
            postgresql.JSONB(astext_type=sa.Text()),
            server_default=sa.text("'[]'::jsonb"),
            nullable=False,
        ),
        sa.Column("language", sa.String(length=100), nullable=True),
        sa.Column("source_weight", sa.Numeric(7, 6), nullable=False),
        sa.Column("content_digest", sa.String(length=64), nullable=False),
        sa.Column("first_seen_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("last_seen_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint("rank IS NULL OR rank > 0", name="ck_ecosystem_evidence_rank"),
        sa.CheckConstraint(
            "source_weight > 0 AND source_weight <= 1",
            name="ck_ecosystem_evidence_source_weight",
        ),
        sa.CheckConstraint(
            "char_length(content_digest) = 64",
            name="ck_ecosystem_evidence_content_digest",
        ),
        sa.PrimaryKeyConstraint("evidence_id"),
    )
    op.create_index(
        "ix_ecosystem_evidence_source_published",
        "ecosystem_trend_evidence",
        ["source_type", "published_at"],
    )
    op.create_index(
        "ix_ecosystem_evidence_entity",
        "ecosystem_trend_evidence",
        ["canonical_entity"],
    )

    op.create_table(
        "ecosystem_trend_scan_evidence",
        sa.Column("scan_run_id", sa.String(length=64), nullable=False),
        sa.Column("evidence_id", sa.String(length=64), nullable=False),
        sa.ForeignKeyConstraint(
            ["scan_run_id"],
            ["ecosystem_trend_scan_runs.scan_run_id"],
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["evidence_id"],
            ["ecosystem_trend_evidence.evidence_id"],
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("scan_run_id", "evidence_id"),
    )
    op.create_index(
        "ix_ecosystem_scan_evidence_evidence",
        "ecosystem_trend_scan_evidence",
        ["evidence_id"],
    )

    op.create_table(
        "ecosystem_trend_topic_snapshots",
        sa.Column("topic_snapshot_id", sa.String(length=64), nullable=False),
        sa.Column("scan_run_id", sa.String(length=64), nullable=False),
        sa.Column("topic_id", sa.String(length=100), nullable=False),
        sa.Column("lifecycle_state", sa.String(length=20), nullable=False),
        sa.Column("confidence", sa.Numeric(7, 6), nullable=False),
        sa.Column(
            "signal_payload",
            postgresql.JSONB(astext_type=sa.Text()),
            nullable=False,
        ),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.now(),
            nullable=False,
        ),
        sa.CheckConstraint(
            "lifecycle_state IN ('emerging', 'rising', 'established', "
            "'declining', 'obsolete')",
            name="ck_ecosystem_topic_snapshots_lifecycle",
        ),
        sa.CheckConstraint(
            "confidence >= 0 AND confidence <= 1",
            name="ck_ecosystem_topic_snapshots_confidence",
        ),
        sa.ForeignKeyConstraint(
            ["scan_run_id"],
            ["ecosystem_trend_scan_runs.scan_run_id"],
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("topic_snapshot_id"),
        sa.UniqueConstraint(
            "scan_run_id",
            "topic_id",
            name="uq_ecosystem_topic_snapshots_run_topic",
        ),
    )
    op.create_index(
        "ix_ecosystem_topic_snapshots_topic_created",
        "ecosystem_trend_topic_snapshots",
        ["topic_id", "created_at"],
    )

    op.create_table(
        "ecosystem_trend_topic_evidence",
        sa.Column("topic_snapshot_id", sa.String(length=64), nullable=False),
        sa.Column("evidence_id", sa.String(length=64), nullable=False),
        sa.ForeignKeyConstraint(
            ["topic_snapshot_id"],
            ["ecosystem_trend_topic_snapshots.topic_snapshot_id"],
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["evidence_id"],
            ["ecosystem_trend_evidence.evidence_id"],
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("topic_snapshot_id", "evidence_id"),
    )
    op.create_index(
        "ix_ecosystem_topic_evidence_evidence",
        "ecosystem_trend_topic_evidence",
        ["evidence_id"],
    )

    op.create_table(
        "ecosystem_source_response_cache",
        sa.Column("cache_key", sa.String(length=64), nullable=False),
        sa.Column("source_type", sa.String(length=30), nullable=False),
        sa.Column("request_url", sa.Text(), nullable=False),
        sa.Column("final_url", sa.Text(), nullable=False),
        sa.Column("status_code", sa.Integer(), nullable=False),
        sa.Column("content_type", sa.String(length=200), nullable=False),
        sa.Column("body", sa.LargeBinary(), nullable=False),
        sa.Column(
            "body_encoding",
            sa.String(length=20),
            server_default="zlib",
            nullable=False,
        ),
        sa.Column("content_digest", sa.String(length=64), nullable=False),
        sa.Column("fetched_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.now(),
            nullable=False,
        ),
        sa.CheckConstraint(
            "status_code >= 100 AND status_code <= 599",
            name="ck_ecosystem_source_cache_status",
        ),
        sa.CheckConstraint(
            "char_length(content_digest) = 64",
            name="ck_ecosystem_source_cache_digest",
        ),
        sa.PrimaryKeyConstraint("cache_key"),
    )
    op.create_index(
        "ix_ecosystem_source_cache_expires",
        "ecosystem_source_response_cache",
        ["expires_at"],
    )

    op.create_table(
        "ecosystem_semantic_cache",
        sa.Column("cache_key", sa.String(length=64), nullable=False),
        sa.Column("purpose", sa.String(length=100), nullable=False),
        sa.Column("input_digest", sa.String(length=64), nullable=False),
        sa.Column("prompt_version", sa.String(length=100), nullable=False),
        sa.Column("model_name", sa.String(length=300), nullable=False),
        sa.Column(
            "result_payload",
            postgresql.JSONB(astext_type=sa.Text()),
            nullable=False,
        ),
        sa.Column("input_tokens", sa.Integer(), server_default="0", nullable=False),
        sa.Column("output_tokens", sa.Integer(), server_default="0", nullable=False),
        sa.Column("latency_ms", sa.Integer(), server_default="0", nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.now(),
            nullable=False,
        ),
        sa.CheckConstraint(
            "input_tokens >= 0 AND output_tokens >= 0 AND latency_ms >= 0",
            name="ck_ecosystem_semantic_cache_metrics",
        ),
        sa.PrimaryKeyConstraint("cache_key"),
        sa.UniqueConstraint(
            "purpose",
            "input_digest",
            "prompt_version",
            "model_name",
            name="uq_ecosystem_semantic_cache_identity",
        ),
    )


def downgrade() -> None:
    op.drop_table("ecosystem_semantic_cache")
    op.drop_index(
        "ix_ecosystem_source_cache_expires",
        table_name="ecosystem_source_response_cache",
    )
    op.drop_table("ecosystem_source_response_cache")
    op.drop_index(
        "ix_ecosystem_topic_evidence_evidence",
        table_name="ecosystem_trend_topic_evidence",
    )
    op.drop_table("ecosystem_trend_topic_evidence")
    op.drop_index(
        "ix_ecosystem_topic_snapshots_topic_created",
        table_name="ecosystem_trend_topic_snapshots",
    )
    op.drop_table("ecosystem_trend_topic_snapshots")
    op.drop_index(
        "ix_ecosystem_scan_evidence_evidence",
        table_name="ecosystem_trend_scan_evidence",
    )
    op.drop_table("ecosystem_trend_scan_evidence")
    op.drop_index(
        "ix_ecosystem_evidence_entity", table_name="ecosystem_trend_evidence"
    )
    op.drop_index(
        "ix_ecosystem_evidence_source_published",
        table_name="ecosystem_trend_evidence",
    )
    op.drop_table("ecosystem_trend_evidence")
    op.drop_index(
        "ix_ecosystem_trend_scan_runs_status_finished",
        table_name="ecosystem_trend_scan_runs",
    )
    op.drop_table("ecosystem_trend_scan_runs")

    for table_name, constraint_name in (
        ("role_capability_candidates", "ck_role_capability_candidates_trend_state"),
        (
            "role_capability_profile_items",
            "ck_role_capability_profile_items_trend_state",
        ),
    ):
        op.drop_constraint(constraint_name, table_name, type_="check")
        op.create_check_constraint(
            constraint_name,
            table_name,
            "trend_state IN ('emerging', 'stable', 'declining')",
        )
