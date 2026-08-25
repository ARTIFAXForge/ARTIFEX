"""Persist evidence-first open-world ecosystem topic discovery.

Revision ID: 20260825_0072
Revises: 20260825_0071
Create Date: 2026-08-25
"""

from __future__ import annotations

from collections.abc import Sequence

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql


revision: str = "20260825_0072"
down_revision: str | Sequence[str] | None = "20260825_0071"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


_LIFECYCLE = (
    "lifecycle_state IN ('discovered', 'emerging', 'rising', "
    "'established', 'stable', 'declining', 'dormant', 'obsolete')"
)
_LEGACY_LIFECYCLE = (
    "lifecycle_state IN ('emerging', 'rising', 'established', 'declining', 'obsolete')"
)
_SCAN_METRICS = (
    "evidence_count >= 0 AND matched_evidence_count >= 0 "
    "AND novel_evidence_count >= 0 AND ambiguous_evidence_count >= 0 "
    "AND noise_evidence_count >= 0 AND discovered_topic_count >= 0 "
    "AND topic_count >= 0 AND fetch_request_count >= 0 "
    "AND web_request_count >= 0 "
    "AND cache_hit_count >= 0 AND llm_request_count >= 0 "
    "AND llm_tokens >= 0 AND duration_ms >= 0"
)
_LEGACY_SCAN_METRICS = (
    "evidence_count >= 0 AND matched_evidence_count >= 0 "
    "AND topic_count >= 0 AND fetch_request_count >= 0 "
    "AND web_request_count >= 0 "
    "AND cache_hit_count >= 0 AND llm_request_count >= 0 "
    "AND llm_tokens >= 0 AND duration_ms >= 0"
)


def _json_array(name: str) -> sa.Column:
    return sa.Column(
        name,
        postgresql.JSONB(astext_type=sa.Text()),
        server_default=sa.text("'[]'::jsonb"),
        nullable=False,
    )


def upgrade() -> None:
    for name in (
        "novel_evidence_count",
        "ambiguous_evidence_count",
        "noise_evidence_count",
        "discovered_topic_count",
    ):
        op.add_column(
            "ecosystem_trend_scan_runs",
            sa.Column(name, sa.Integer(), server_default="0", nullable=False),
        )
    op.drop_constraint(
        "ck_ecosystem_trend_scan_runs_metrics",
        "ecosystem_trend_scan_runs",
        type_="check",
    )
    op.create_check_constraint(
        "ck_ecosystem_trend_scan_runs_metrics",
        "ecosystem_trend_scan_runs",
        _SCAN_METRICS,
    )

    op.create_table(
        "ecosystem_trend_topics",
        sa.Column("topic_id", sa.String(length=100), nullable=False),
        sa.Column("canonical_name", sa.String(length=300), nullable=False),
        sa.Column("normalized_name", sa.String(length=300), nullable=False),
        sa.Column("display_name", sa.String(length=300), nullable=False),
        sa.Column("description", sa.Text(), nullable=False),
        sa.Column("topic_type", sa.String(length=60), nullable=False),
        sa.Column("parent_topic_id", sa.String(length=100), nullable=True),
        _json_array("embedding"),
        _json_array("ecosystems"),
        _json_array("categories"),
        _json_array("concepts"),
        _json_array("use_cases"),
        sa.Column("lifecycle_state", sa.String(length=20), nullable=False),
        sa.Column("confidence", sa.Numeric(7, 6), nullable=False),
        sa.Column("created_by", sa.String(length=60), nullable=False),
        sa.Column("discovery_method", sa.String(length=40), nullable=False),
        sa.Column("first_seen_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("last_seen_at", sa.DateTime(timezone=True), nullable=False),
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
        sa.CheckConstraint(_LIFECYCLE, name="ck_ecosystem_topics_lifecycle"),
        sa.CheckConstraint(
            "confidence >= 0 AND confidence <= 1",
            name="ck_ecosystem_topics_confidence",
        ),
        sa.ForeignKeyConstraint(
            ["parent_topic_id"],
            ["ecosystem_trend_topics.topic_id"],
            ondelete="SET NULL",
        ),
        sa.PrimaryKeyConstraint("topic_id"),
        sa.UniqueConstraint(
            "normalized_name",
            "parent_topic_id",
            name="uq_ecosystem_topics_parent_normalized_name",
        ),
    )
    op.create_index(
        "ix_ecosystem_topics_normalized_name",
        "ecosystem_trend_topics",
        ["normalized_name"],
    )
    op.create_index(
        "ix_ecosystem_topics_parent",
        "ecosystem_trend_topics",
        ["parent_topic_id"],
    )
    op.create_index(
        "ix_ecosystem_topics_lifecycle_last_seen",
        "ecosystem_trend_topics",
        ["lifecycle_state", "last_seen_at"],
    )

    op.create_table(
        "ecosystem_trend_topic_aliases",
        sa.Column("alias_id", sa.String(length=64), nullable=False),
        sa.Column("topic_id", sa.String(length=100), nullable=False),
        sa.Column("alias", sa.String(length=300), nullable=False),
        sa.Column("normalized_alias", sa.String(length=300), nullable=False),
        sa.Column("alias_type", sa.String(length=40), nullable=False),
        sa.Column("source", sa.String(length=60), nullable=False),
        sa.Column("confidence", sa.Numeric(7, 6), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.now(),
            nullable=False,
        ),
        sa.CheckConstraint(
            "confidence >= 0 AND confidence <= 1",
            name="ck_ecosystem_topic_aliases_confidence",
        ),
        sa.ForeignKeyConstraint(
            ["topic_id"], ["ecosystem_trend_topics.topic_id"], ondelete="CASCADE"
        ),
        sa.PrimaryKeyConstraint("alias_id"),
        sa.UniqueConstraint(
            "topic_id",
            "normalized_alias",
            name="uq_ecosystem_topic_aliases_topic_alias",
        ),
    )
    op.create_index(
        "ix_ecosystem_topic_aliases_normalized",
        "ecosystem_trend_topic_aliases",
        ["normalized_alias"],
    )

    op.execute(
        """
        INSERT INTO ecosystem_trend_topics (
            topic_id, canonical_name, normalized_name, display_name, description,
            topic_type, parent_topic_id, embedding, ecosystems, categories,
            concepts, use_cases, lifecycle_state, confidence, created_by,
            discovery_method, first_seen_at, last_seen_at
        )
        SELECT DISTINCT ON (topic_id)
            topic_id,
            COALESCE(signal_payload->>'topic_name', topic_id),
            lower(COALESCE(signal_payload->>'topic_name', topic_id)),
            COALESCE(signal_payload->>'topic_name', topic_id),
            COALESCE(signal_payload->>'capability_name', ''),
            'technology', NULL, '[]'::jsonb, '[]'::jsonb, '[]'::jsonb,
            '[]'::jsonb, '[]'::jsonb, lifecycle_state, confidence,
            'seed', 'seed',
            COALESCE((signal_payload->>'first_seen_at')::timestamptz, created_at),
            COALESCE((signal_payload->>'last_seen_at')::timestamptz, created_at)
        FROM ecosystem_trend_topic_snapshots
        ORDER BY topic_id, created_at DESC
        """
    )
    op.execute(
        """
        INSERT INTO ecosystem_trend_topic_aliases (
            alias_id, topic_id, alias, normalized_alias, alias_type, source, confidence
        )
        SELECT
            'eco_alias_' || md5(topic_id || ':' || normalized_name),
            topic_id, display_name, normalized_name, 'seed', 'migration', confidence
        FROM ecosystem_trend_topics
        """
    )

    op.drop_constraint(
        "ck_ecosystem_topic_snapshots_lifecycle",
        "ecosystem_trend_topic_snapshots",
        type_="check",
    )
    op.create_check_constraint(
        "ck_ecosystem_topic_snapshots_lifecycle",
        "ecosystem_trend_topic_snapshots",
        _LIFECYCLE,
    )
    op.create_foreign_key(
        "fk_ecosystem_topic_snapshots_topic",
        "ecosystem_trend_topic_snapshots",
        "ecosystem_trend_topics",
        ["topic_id"],
        ["topic_id"],
        ondelete="RESTRICT",
    )

    op.create_table(
        "ecosystem_trend_evidence_semantics",
        sa.Column("evidence_id", sa.String(length=64), nullable=False),
        sa.Column("schema_version", sa.String(length=100), nullable=False),
        _json_array("entities"),
        _json_array("concepts"),
        _json_array("ecosystems"),
        _json_array("categories"),
        _json_array("use_cases"),
        _json_array("embedding"),
        sa.Column("embedding_model", sa.String(length=200), nullable=False),
        sa.Column("resolution_state", sa.String(length=30), nullable=False),
        sa.Column("novelty_hint", sa.Numeric(7, 6), nullable=False),
        sa.Column("quality_score", sa.Numeric(7, 6), nullable=False),
        sa.Column("source_quality_score", sa.Numeric(7, 6), nullable=False),
        _json_array("matched_topic_ids"),
        sa.Column(
            "strong_singleton",
            sa.Boolean(),
            server_default=sa.text("false"),
            nullable=False,
        ),
        _json_array("reason_codes"),
        sa.Column(
            "analyzed_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.now(),
            nullable=False,
        ),
        sa.CheckConstraint(
            "resolution_state IN ('existing_topic', 'ambiguous', "
            "'novel_candidate', 'noise')",
            name="ck_ecosystem_evidence_semantics_resolution",
        ),
        sa.CheckConstraint(
            "novelty_hint >= 0 AND novelty_hint <= 1 "
            "AND quality_score >= 0 AND quality_score <= 1 "
            "AND source_quality_score >= 0 AND source_quality_score <= 1",
            name="ck_ecosystem_evidence_semantics_scores",
        ),
        sa.ForeignKeyConstraint(
            ["evidence_id"],
            ["ecosystem_trend_evidence.evidence_id"],
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("evidence_id"),
    )
    op.create_index(
        "ix_ecosystem_evidence_semantics_resolution",
        "ecosystem_trend_evidence_semantics",
        ["resolution_state"],
    )

    op.create_table(
        "ecosystem_trend_novelty_candidates",
        sa.Column("candidate_id", sa.String(length=64), nullable=False),
        sa.Column("scan_run_id", sa.String(length=64), nullable=False),
        sa.Column("evidence_id", sa.String(length=64), nullable=False),
        sa.Column("cluster_id", sa.String(length=64), nullable=True),
        sa.Column("status", sa.String(length=20), nullable=False),
        sa.Column("proposed_topic_id", sa.String(length=100), nullable=True),
        sa.Column("confidence", sa.Numeric(7, 6), nullable=False),
        sa.Column("discovery_method", sa.String(length=40), nullable=True),
        _json_array("reason_codes"),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.now(),
            nullable=False,
        ),
        sa.CheckConstraint(
            "status IN ('pending', 'promoted', 'noise', 'ambiguous')",
            name="ck_ecosystem_novelty_candidates_status",
        ),
        sa.CheckConstraint(
            "confidence >= 0 AND confidence <= 1",
            name="ck_ecosystem_novelty_candidates_confidence",
        ),
        sa.ForeignKeyConstraint(
            ["scan_run_id"],
            ["ecosystem_trend_scan_runs.scan_run_id"],
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["evidence_id"],
            ["ecosystem_trend_evidence.evidence_id"],
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["proposed_topic_id"],
            ["ecosystem_trend_topics.topic_id"],
            ondelete="SET NULL",
        ),
        sa.PrimaryKeyConstraint("candidate_id"),
        sa.UniqueConstraint(
            "scan_run_id",
            "evidence_id",
            name="uq_ecosystem_novelty_scan_evidence",
        ),
    )
    op.create_index(
        "ix_ecosystem_novelty_status_created",
        "ecosystem_trend_novelty_candidates",
        ["status", "created_at"],
    )
    op.create_index(
        "ix_ecosystem_novelty_cluster",
        "ecosystem_trend_novelty_candidates",
        ["cluster_id"],
    )


def downgrade() -> None:
    op.drop_index(
        "ix_ecosystem_novelty_cluster",
        table_name="ecosystem_trend_novelty_candidates",
    )
    op.drop_index(
        "ix_ecosystem_novelty_status_created",
        table_name="ecosystem_trend_novelty_candidates",
    )
    op.drop_table("ecosystem_trend_novelty_candidates")
    op.drop_index(
        "ix_ecosystem_evidence_semantics_resolution",
        table_name="ecosystem_trend_evidence_semantics",
    )
    op.drop_table("ecosystem_trend_evidence_semantics")
    op.drop_constraint(
        "fk_ecosystem_topic_snapshots_topic",
        "ecosystem_trend_topic_snapshots",
        type_="foreignkey",
    )
    op.execute(
        """
        UPDATE ecosystem_trend_topic_snapshots
        SET lifecycle_state = CASE lifecycle_state
            WHEN 'discovered' THEN 'emerging'
            WHEN 'stable' THEN 'established'
            WHEN 'dormant' THEN 'obsolete'
            ELSE lifecycle_state
        END,
        signal_payload = jsonb_set(
            signal_payload,
            '{lifecycle_state}',
            to_jsonb(CASE lifecycle_state
                WHEN 'discovered' THEN 'emerging'
                WHEN 'stable' THEN 'established'
                WHEN 'dormant' THEN 'obsolete'
                ELSE lifecycle_state
            END)
        )
        WHERE lifecycle_state IN ('discovered', 'stable', 'dormant')
        """
    )
    op.drop_constraint(
        "ck_ecosystem_topic_snapshots_lifecycle",
        "ecosystem_trend_topic_snapshots",
        type_="check",
    )
    op.create_check_constraint(
        "ck_ecosystem_topic_snapshots_lifecycle",
        "ecosystem_trend_topic_snapshots",
        _LEGACY_LIFECYCLE,
    )
    op.drop_index(
        "ix_ecosystem_topic_aliases_normalized",
        table_name="ecosystem_trend_topic_aliases",
    )
    op.drop_table("ecosystem_trend_topic_aliases")
    op.drop_index(
        "ix_ecosystem_topics_lifecycle_last_seen",
        table_name="ecosystem_trend_topics",
    )
    op.drop_index("ix_ecosystem_topics_parent", table_name="ecosystem_trend_topics")
    op.drop_index(
        "ix_ecosystem_topics_normalized_name", table_name="ecosystem_trend_topics"
    )
    op.drop_table("ecosystem_trend_topics")
    op.drop_constraint(
        "ck_ecosystem_trend_scan_runs_metrics",
        "ecosystem_trend_scan_runs",
        type_="check",
    )
    for name in (
        "discovered_topic_count",
        "noise_evidence_count",
        "ambiguous_evidence_count",
        "novel_evidence_count",
    ):
        op.drop_column("ecosystem_trend_scan_runs", name)
    op.create_check_constraint(
        "ck_ecosystem_trend_scan_runs_metrics",
        "ecosystem_trend_scan_runs",
        _LEGACY_SCAN_METRICS,
    )
