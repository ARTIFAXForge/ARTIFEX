"""upgrade the existing JD quality evaluation to v3

Revision ID: 20260822_0053
Revises: 20260822_0051
Create Date: 2026-08-22
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "20260822_0053"
down_revision: str | Sequence[str] | None = "20260822_0051"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "job_status_observations",
        sa.Column("workspace_id", sa.String(), nullable=False),
        sa.Column("observation_id", sa.String(), nullable=False),
        sa.Column("refresh_attempt_id", sa.String(length=100), nullable=True),
        sa.Column("raw_posting_id", sa.String(), nullable=False),
        sa.Column("observed_status", sa.String(length=20), nullable=False),
        sa.Column("observed_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("evidence_type", sa.String(length=30), nullable=False),
        sa.Column("evidence_digest", sa.String(length=64), nullable=False),
        sa.Column(
            "evidence_payload",
            postgresql.JSONB(astext_type=sa.Text()),
            nullable=True,
        ),
        sa.Column("source_snapshot_ref", sa.Text(), nullable=True),
        sa.Column(
            "classification_policy_version",
            sa.String(length=255),
            nullable=False,
        ),
        sa.Column("confidence", sa.Numeric(5, 4), nullable=True),
        sa.Column("observation_origin", sa.String(length=30), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.now(),
            nullable=False,
        ),
        sa.CheckConstraint(
            "observed_status IN ('active', 'inactive', 'closed', 'unknown')",
            name="ck_job_status_observations_status",
        ),
        sa.CheckConstraint(
            "evidence_type IN ('source_api', 'page_marker', 'http_state', "
            "'partner_feed', 'manual_review', 'imported_metadata')",
            name="ck_job_status_observations_evidence_type",
        ),
        sa.CheckConstraint(
            "observation_origin IN ('realtime', 'partner', 'manual', 'backfill')",
            name="ck_job_status_observations_origin",
        ),
        sa.CheckConstraint(
            "confidence IS NULL OR (confidence >= 0 AND confidence <= 1)",
            name="ck_job_status_observations_confidence",
        ),
        sa.CheckConstraint(
            "evidence_payload IS NULL OR octet_length(evidence_payload::text) <= 8192",
            name="ck_job_status_observations_evidence_payload_size",
        ),
        sa.ForeignKeyConstraint(
            ["workspace_id"],
            ["workspaces.workspace_id"],
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["raw_posting_id"],
            ["raw_job_postings.raw_posting_id"],
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("observation_id"),
        sa.UniqueConstraint(
            "workspace_id",
            "refresh_attempt_id",
            name="uq_job_status_observations_refresh_attempt",
        ),
    )
    op.create_index(
        "ix_job_status_observations_workspace_id",
        "job_status_observations",
        ["workspace_id"],
    )
    op.create_index(
        "ix_job_status_observations_posting_observed",
        "job_status_observations",
        ["workspace_id", "raw_posting_id", "observed_at"],
    )
    op.create_index(
        "ix_job_status_observations_status_observed",
        "job_status_observations",
        ["workspace_id", "observed_status", "observed_at"],
    )

    op.create_table(
        "job_status_refresh_states",
        sa.Column("workspace_id", sa.String(), nullable=False),
        sa.Column("raw_posting_id", sa.String(), nullable=False),
        sa.Column("refreshability", sa.String(length=30), nullable=False),
        sa.Column("normalized_source_url", sa.Text(), nullable=True),
        sa.Column("status", sa.String(length=20), nullable=False),
        sa.Column("next_refresh_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("last_attempt_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("last_success_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("last_http_status", sa.Integer(), nullable=True),
        sa.Column("consecutive_failures", sa.Integer(), nullable=False),
        sa.Column("last_error_code", sa.String(length=100), nullable=True),
        sa.Column("pending_status", sa.String(length=20), nullable=True),
        sa.Column("pending_status_count", sa.Integer(), nullable=False),
        sa.Column(
            "pending_status_first_seen_at",
            sa.DateTime(timezone=True),
            nullable=True,
        ),
        sa.Column("etag", sa.Text(), nullable=True),
        sa.Column("last_modified", sa.Text(), nullable=True),
        sa.Column("locked_by", sa.String(length=200), nullable=True),
        sa.Column("locked_until", sa.DateTime(timezone=True), nullable=True),
        sa.Column("attempt_count", sa.Integer(), nullable=False),
        sa.Column("refresh_attempt_id", sa.String(length=100), nullable=True),
        sa.Column("disabled_reason", sa.Text(), nullable=True),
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
        sa.CheckConstraint(
            "refreshability IN ('eligible', 'unrefreshable', 'paused', 'disabled')",
            name="ck_job_status_refresh_states_refreshability",
        ),
        sa.CheckConstraint(
            "status IN ('pending', 'running', 'waiting', 'suspended')",
            name="ck_job_status_refresh_states_status",
        ),
        sa.CheckConstraint(
            "attempt_count >= 0 AND consecutive_failures >= 0 "
            "AND pending_status_count >= 0",
            name="ck_job_status_refresh_states_counts",
        ),
        sa.CheckConstraint(
            "pending_status IS NULL OR "
            "pending_status IN ('active', 'inactive', 'closed', 'unknown')",
            name="ck_job_status_refresh_states_pending_status",
        ),
        sa.CheckConstraint(
            "last_http_status IS NULL OR "
            "(last_http_status >= 100 AND last_http_status <= 599)",
            name="ck_job_status_refresh_states_http_status",
        ),
        sa.CheckConstraint(
            "(locked_by IS NULL AND locked_until IS NULL) OR "
            "(locked_by IS NOT NULL AND locked_until IS NOT NULL)",
            name="ck_job_status_refresh_states_lease_pair",
        ),
        sa.CheckConstraint(
            "(status = 'running' AND locked_by IS NOT NULL "
            "AND locked_until IS NOT NULL AND refresh_attempt_id IS NOT NULL) "
            "OR (status <> 'running' AND locked_by IS NULL "
            "AND locked_until IS NULL)",
            name="ck_job_status_refresh_states_running_lease",
        ),
        sa.CheckConstraint(
            "refreshability <> 'eligible' OR normalized_source_url IS NOT NULL",
            name="ck_job_status_refresh_states_eligible_identity",
        ),
        sa.CheckConstraint(
            "(pending_status IS NULL AND pending_status_count = 0 "
            "AND pending_status_first_seen_at IS NULL) OR "
            "(pending_status IS NOT NULL AND pending_status_count > 0 "
            "AND pending_status_first_seen_at IS NOT NULL)",
            name="ck_job_status_refresh_states_pending_confirmation",
        ),
        sa.ForeignKeyConstraint(
            ["workspace_id"],
            ["workspaces.workspace_id"],
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["raw_posting_id"],
            ["raw_job_postings.raw_posting_id"],
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("raw_posting_id"),
        sa.UniqueConstraint(
            "workspace_id",
            "raw_posting_id",
            name="uq_job_status_refresh_states_posting",
        ),
    )
    op.create_index(
        "ix_job_status_refresh_states_workspace_id",
        "job_status_refresh_states",
        ["workspace_id"],
    )
    op.create_index(
        "ix_job_status_refresh_states_due",
        "job_status_refresh_states",
        ["status", "next_refresh_at", "locked_until"],
    )

    op.create_table(
        "job_content_corpus_snapshots",
        sa.Column("workspace_id", sa.String(), nullable=False),
        sa.Column("corpus_snapshot_id", sa.String(), nullable=False),
        sa.Column("corpus_scope", sa.String(length=50), nullable=False),
        sa.Column(
            "filter_definition",
            postgresql.JSONB(astext_type=sa.Text()),
            nullable=False,
        ),
        sa.Column("filter_digest", sa.String(length=64), nullable=False),
        sa.Column("record_count", sa.Integer(), nullable=False),
        sa.Column(
            "minimum_source_time",
            sa.DateTime(timezone=True),
            nullable=True,
        ),
        sa.Column(
            "maximum_source_time",
            sa.DateTime(timezone=True),
            nullable=True,
        ),
        sa.Column(
            "detector_policy_version",
            sa.String(length=100),
            nullable=False,
        ),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.now(),
            nullable=False,
        ),
        sa.CheckConstraint(
            "record_count >= 0",
            name="ck_job_content_corpus_snapshots_record_count",
        ),
        sa.ForeignKeyConstraint(
            ["workspace_id"],
            ["workspaces.workspace_id"],
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("corpus_snapshot_id"),
        sa.UniqueConstraint(
            "workspace_id",
            "filter_digest",
            "detector_policy_version",
            name="uq_job_content_corpus_snapshots_filter_policy",
        ),
    )
    op.create_index(
        "ix_job_content_corpus_snapshots_workspace_id",
        "job_content_corpus_snapshots",
        ["workspace_id"],
    )

    op.create_table(
        "job_content_corpus_members",
        sa.Column("workspace_id", sa.String(), nullable=False),
        sa.Column("corpus_snapshot_id", sa.String(), nullable=False),
        sa.Column("raw_posting_id", sa.String(), nullable=False),
        sa.Column("cleaned_content_hash", sa.String(length=64), nullable=False),
        sa.Column("projection_hash", sa.String(length=64), nullable=False),
        sa.ForeignKeyConstraint(
            ["workspace_id"],
            ["workspaces.workspace_id"],
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["corpus_snapshot_id"],
            ["job_content_corpus_snapshots.corpus_snapshot_id"],
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["raw_posting_id"],
            ["raw_job_postings.raw_posting_id"],
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("corpus_snapshot_id", "raw_posting_id"),
    )
    op.create_index(
        "ix_job_content_corpus_members_workspace_id",
        "job_content_corpus_members",
        ["workspace_id"],
    )
    op.create_index(
        "ix_job_content_corpus_members_posting",
        "job_content_corpus_members",
        ["workspace_id", "raw_posting_id", "corpus_snapshot_id"],
    )

    op.create_table(
        "job_content_relations",
        sa.Column("workspace_id", sa.String(), nullable=False),
        sa.Column("relation_id", sa.String(), nullable=False),
        sa.Column("left_raw_posting_id", sa.String(), nullable=False),
        sa.Column("right_raw_posting_id", sa.String(), nullable=False),
        sa.Column("relation_type", sa.String(length=50), nullable=False),
        sa.Column("relation_direction", sa.String(length=30), nullable=False),
        sa.Column("candidate_source_raw_posting_id", sa.String(), nullable=True),
        sa.Column("lineage_root_id", sa.String(), nullable=True),
        sa.Column("exact_hash_match", sa.Boolean(), nullable=False),
        sa.Column("copied_span_ratio", sa.Numeric(5, 4), nullable=False),
        sa.Column("ngram_jaccard", sa.Numeric(5, 4), nullable=False),
        sa.Column("semantic_similarity", sa.Numeric(5, 4), nullable=True),
        sa.Column("template_overlap_ratio", sa.Numeric(5, 4), nullable=False),
        sa.Column("metadata_consistency", sa.Numeric(5, 4), nullable=False),
        sa.Column("chronology_confidence", sa.Numeric(5, 4), nullable=False),
        sa.Column(
            "directional_derivation_risk_score",
            sa.Numeric(5, 2),
            nullable=True,
        ),
        sa.Column(
            "left_evidence_segment_ids",
            postgresql.JSONB(astext_type=sa.Text()),
            nullable=False,
        ),
        sa.Column(
            "right_evidence_segment_ids",
            postgresql.JSONB(astext_type=sa.Text()),
            nullable=False,
        ),
        sa.Column("corpus_snapshot_id", sa.String(), nullable=False),
        sa.Column("candidate_recall_mode", sa.String(length=40), nullable=False),
        sa.Column("detector_version", sa.String(length=100), nullable=False),
        sa.Column(
            "embedding_model_version",
            sa.String(length=200),
            nullable=True,
        ),
        sa.Column("decision_source", sa.String(length=30), nullable=False),
        sa.Column("review_status", sa.String(length=30), nullable=False),
        sa.Column("reviewer_id", sa.String(), nullable=True),
        sa.Column("reviewed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("review_reason", sa.Text(), nullable=True),
        sa.Column("assessed_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.now(),
            nullable=False,
        ),
        sa.CheckConstraint(
            "left_raw_posting_id < right_raw_posting_id",
            name="ck_job_content_relations_ordered_pair",
        ),
        sa.CheckConstraint(
            "relation_type IN ('UNIQUE_WITHIN_CORPUS', "
            "'EXACT_CONTENT_DUPLICATE', 'SAME_POSTING_REPOST', 'REVISION_OF', "
            "'TEMPLATE_SIMILAR_TO', 'CONTENT_DERIVED_FROM_CANDIDATE', "
            "'UNRELATED', 'INCONCLUSIVE')",
            name="ck_job_content_relations_type",
        ),
        sa.CheckConstraint(
            "relation_direction IN ('left_to_right', 'right_to_left', 'undirected')",
            name="ck_job_content_relations_direction",
        ),
        sa.CheckConstraint(
            "candidate_recall_mode IN ('lexical_only', 'lexical_and_embedding')",
            name="ck_job_content_relations_recall_mode",
        ),
        sa.CheckConstraint(
            "review_status IN ('candidate', 'auto_supported', 'human_supported', "
            "'disputed', 'rejected')",
            name="ck_job_content_relations_review_status",
        ),
        sa.CheckConstraint(
            "decision_source IN ('rule', 'llm_candidate', 'human')",
            name="ck_job_content_relations_decision_source",
        ),
        sa.CheckConstraint(
            "copied_span_ratio >= 0 AND copied_span_ratio <= 1 "
            "AND ngram_jaccard >= 0 AND ngram_jaccard <= 1 "
            "AND template_overlap_ratio >= 0 AND template_overlap_ratio <= 1 "
            "AND metadata_consistency >= 0 AND metadata_consistency <= 1 "
            "AND chronology_confidence >= 0 AND chronology_confidence <= 1",
            name="ck_job_content_relations_metrics",
        ),
        sa.CheckConstraint(
            "semantic_similarity IS NULL OR "
            "(semantic_similarity >= 0 AND semantic_similarity <= 1)",
            name="ck_job_content_relations_semantic_similarity",
        ),
        sa.CheckConstraint(
            "directional_derivation_risk_score IS NULL OR "
            "(directional_derivation_risk_score >= 0 "
            "AND directional_derivation_risk_score <= 100)",
            name="ck_job_content_relations_risk_score",
        ),
        sa.ForeignKeyConstraint(
            ["workspace_id"],
            ["workspaces.workspace_id"],
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["left_raw_posting_id"],
            ["raw_job_postings.raw_posting_id"],
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["right_raw_posting_id"],
            ["raw_job_postings.raw_posting_id"],
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["candidate_source_raw_posting_id"],
            ["raw_job_postings.raw_posting_id"],
            ondelete="SET NULL",
        ),
        sa.ForeignKeyConstraint(
            ["lineage_root_id"],
            ["raw_job_postings.raw_posting_id"],
            ondelete="SET NULL",
        ),
        sa.ForeignKeyConstraint(
            ["corpus_snapshot_id"],
            ["job_content_corpus_snapshots.corpus_snapshot_id"],
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["reviewer_id"],
            ["users.user_id"],
            ondelete="SET NULL",
        ),
        sa.PrimaryKeyConstraint("relation_id"),
        sa.UniqueConstraint(
            "workspace_id",
            "left_raw_posting_id",
            "right_raw_posting_id",
            "detector_version",
            "corpus_snapshot_id",
            name="uq_job_content_relations_pair_detector_corpus",
        ),
    )
    op.create_index(
        "ix_job_content_relations_workspace_id",
        "job_content_relations",
        ["workspace_id"],
    )
    op.create_index(
        "ix_job_content_relations_left_assessed",
        "job_content_relations",
        ["workspace_id", "left_raw_posting_id", "assessed_at"],
    )
    op.create_index(
        "ix_job_content_relations_right_assessed",
        "job_content_relations",
        ["workspace_id", "right_raw_posting_id", "assessed_at"],
    )

    op.create_table(
        "job_embedding_projection_states",
        sa.Column("workspace_id", sa.String(), nullable=False),
        sa.Column("projection_state_id", sa.String(), nullable=False),
        sa.Column("raw_posting_id", sa.String(), nullable=False),
        sa.Column("projection_hash", sa.String(length=64), nullable=False),
        sa.Column("projection_version", sa.String(length=100), nullable=False),
        sa.Column("embedding_model", sa.String(length=200), nullable=False),
        sa.Column("embedding_dimension", sa.Integer(), nullable=False),
        sa.Column("qdrant_collection", sa.String(length=200), nullable=False),
        sa.Column("qdrant_point_id", sa.String(length=100), nullable=False),
        sa.Column("projection_status", sa.String(length=20), nullable=False),
        sa.Column("indexed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("last_error_code", sa.String(length=100), nullable=True),
        sa.Column("retry_count", sa.Integer(), nullable=False),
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
        sa.CheckConstraint(
            "projection_status IN ('pending', 'indexed', 'failed')",
            name="ck_job_embedding_projection_states_status",
        ),
        sa.CheckConstraint(
            "embedding_dimension > 0 AND retry_count >= 0",
            name="ck_job_embedding_projection_states_dimensions_retry",
        ),
        sa.ForeignKeyConstraint(
            ["workspace_id"],
            ["workspaces.workspace_id"],
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["raw_posting_id"],
            ["raw_job_postings.raw_posting_id"],
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("projection_state_id"),
        sa.UniqueConstraint(
            "workspace_id",
            "raw_posting_id",
            "projection_version",
            "embedding_model",
            "embedding_dimension",
            name="uq_job_embedding_projection_states_projection",
        ),
    )
    op.create_index(
        "ix_job_embedding_projection_states_workspace_id",
        "job_embedding_projection_states",
        ["workspace_id"],
    )
    op.create_index(
        "ix_job_embedding_projection_states_status",
        "job_embedding_projection_states",
        ["workspace_id", "projection_status", "created_at"],
    )

    for constraint_name in (
        "ck_job_quality_evaluations_score_status",
        "ck_job_quality_evaluations_data_score",
        "ck_job_quality_evaluations_content_score",
        "ck_job_quality_evaluations_evidence_score",
        "ck_job_quality_evaluations_total_score",
    ):
        op.drop_constraint(
            constraint_name,
            "job_quality_evaluations",
            type_="check",
        )

    op.alter_column(
        "job_quality_evaluations",
        "jd_quality_score",
        new_column_name="jd_snapshot_quality_score",
        existing_type=sa.Numeric(5, 2),
        existing_nullable=False,
    )
    for column_name in (
        "data_record_score",
        "content_quality_score",
        "extraction_evidence_score",
        "jd_snapshot_quality_score",
    ):
        op.alter_column(
            "job_quality_evaluations",
            column_name,
            existing_type=sa.Numeric(5, 2),
            nullable=True,
        )
    op.add_column(
        "job_quality_evaluations",
        sa.Column("status_observation_id", sa.String(), nullable=True),
    )
    op.add_column(
        "job_quality_evaluations",
        sa.Column("corpus_snapshot_id", sa.String(), nullable=True),
    )
    op.add_column(
        "job_quality_evaluations",
        sa.Column("score_policy_version", sa.String(length=100), nullable=True),
    )
    op.add_column(
        "job_quality_evaluations",
        sa.Column("score_as_of", sa.DateTime(timezone=True), nullable=True),
    )
    op.add_column(
        "job_quality_evaluations",
        sa.Column("valid_until", sa.DateTime(timezone=True), nullable=True),
    )
    op.add_column(
        "job_quality_evaluations",
        sa.Column("temporal_score", sa.Numeric(5, 2), nullable=True),
    )
    op.add_column(
        "job_quality_evaluations",
        sa.Column("content_independence_score", sa.Numeric(5, 2), nullable=True),
    )
    op.add_column(
        "job_quality_evaluations",
        sa.Column("jd_overall_score", sa.Numeric(5, 2), nullable=True),
    )
    op.create_foreign_key(
        "fk_job_quality_evaluations_status_observation_id",
        "job_quality_evaluations",
        "job_status_observations",
        ["status_observation_id"],
        ["observation_id"],
        ondelete="SET NULL",
    )
    op.create_foreign_key(
        "fk_job_quality_evaluations_corpus_snapshot_id",
        "job_quality_evaluations",
        "job_content_corpus_snapshots",
        ["corpus_snapshot_id"],
        ["corpus_snapshot_id"],
        ondelete="SET NULL",
    )
    op.create_check_constraint(
        "ck_job_quality_evaluations_score_status",
        "job_quality_evaluations",
        "score_status IN ('scored', 'partial', 'not_assessed', 'expired')",
    )
    op.create_check_constraint(
        "ck_job_quality_evaluations_data_score",
        "job_quality_evaluations",
        "data_record_score IS NULL OR "
        "(data_record_score >= 0 AND data_record_score <= 100)",
    )
    op.create_check_constraint(
        "ck_job_quality_evaluations_content_score",
        "job_quality_evaluations",
        "content_quality_score IS NULL OR "
        "(content_quality_score >= 0 AND content_quality_score <= 100)",
    )
    op.create_check_constraint(
        "ck_job_quality_evaluations_evidence_score",
        "job_quality_evaluations",
        "extraction_evidence_score IS NULL OR "
        "(extraction_evidence_score >= 0 "
        "AND extraction_evidence_score <= 100)",
    )
    op.create_check_constraint(
        "ck_job_quality_evaluations_temporal_score",
        "job_quality_evaluations",
        "temporal_score IS NULL OR (temporal_score >= 0 AND temporal_score <= 100)",
    )
    op.create_check_constraint(
        "ck_job_quality_evaluations_independence_score",
        "job_quality_evaluations",
        "content_independence_score IS NULL OR "
        "(content_independence_score >= 0 "
        "AND content_independence_score <= 100)",
    )
    op.create_check_constraint(
        "ck_job_quality_evaluations_snapshot_score",
        "job_quality_evaluations",
        "jd_snapshot_quality_score IS NULL OR "
        "(jd_snapshot_quality_score >= 0 "
        "AND jd_snapshot_quality_score <= 100)",
    )
    op.create_check_constraint(
        "ck_job_quality_evaluations_overall_score",
        "job_quality_evaluations",
        "jd_overall_score IS NULL OR "
        "(jd_overall_score >= 0 AND jd_overall_score <= 100)",
    )
    op.create_check_constraint(
        "ck_job_quality_evaluations_validity_window",
        "job_quality_evaluations",
        "valid_until IS NULL OR "
        "(score_as_of IS NOT NULL AND "
        "((score_status = 'expired' AND valid_until <= score_as_of) OR "
        "(score_status <> 'expired' AND valid_until > score_as_of)))",
    )
    op.create_check_constraint(
        "ck_job_quality_evaluations_status_scores",
        "job_quality_evaluations",
        "score_scope != 'as_of_comprehensive' OR "
        "(score_policy_version IS NOT NULL AND score_as_of IS NOT NULL AND "
        "((score_status = 'scored' AND data_record_score IS NOT NULL "
        "AND content_quality_score IS NOT NULL "
        "AND extraction_evidence_score IS NOT NULL "
        "AND temporal_score IS NOT NULL "
        "AND content_independence_score IS NOT NULL "
        "AND jd_snapshot_quality_score IS NOT NULL "
        "AND jd_overall_score IS NOT NULL) OR "
        "(score_status = 'partial' AND data_record_score IS NOT NULL "
        "AND content_quality_score IS NOT NULL "
        "AND extraction_evidence_score IS NOT NULL "
        "AND (temporal_score IS NULL OR content_independence_score IS NULL) "
        "AND jd_snapshot_quality_score IS NOT NULL "
        "AND jd_overall_score IS NULL) OR "
        "(score_status = 'not_assessed' "
        "AND (data_record_score IS NULL OR content_quality_score IS NULL "
        "OR extraction_evidence_score IS NULL) "
        "AND jd_overall_score IS NULL) OR "
        "(score_status = 'expired' AND data_record_score IS NOT NULL "
        "AND content_quality_score IS NOT NULL "
        "AND extraction_evidence_score IS NOT NULL "
        "AND temporal_score IS NOT NULL "
        "AND content_independence_score IS NOT NULL "
        "AND jd_snapshot_quality_score IS NOT NULL "
        "AND jd_overall_score IS NULL)))",
    )
    op.create_index(
        "ix_job_quality_evaluations_valid_until",
        "job_quality_evaluations",
        ["workspace_id", "valid_until", "created_at"],
    )


def downgrade() -> None:
    op.execute(
        "DELETE FROM job_quality_evaluations WHERE score_scope = 'as_of_comprehensive'"
    )
    op.drop_index(
        "ix_job_quality_evaluations_valid_until",
        table_name="job_quality_evaluations",
    )
    for constraint_name in (
        "ck_job_quality_evaluations_status_scores",
        "ck_job_quality_evaluations_validity_window",
        "ck_job_quality_evaluations_overall_score",
        "ck_job_quality_evaluations_snapshot_score",
        "ck_job_quality_evaluations_independence_score",
        "ck_job_quality_evaluations_temporal_score",
        "ck_job_quality_evaluations_evidence_score",
        "ck_job_quality_evaluations_content_score",
        "ck_job_quality_evaluations_data_score",
        "ck_job_quality_evaluations_score_status",
    ):
        op.drop_constraint(
            constraint_name,
            "job_quality_evaluations",
            type_="check",
        )
    op.drop_constraint(
        "fk_job_quality_evaluations_corpus_snapshot_id",
        "job_quality_evaluations",
        type_="foreignkey",
    )
    op.drop_constraint(
        "fk_job_quality_evaluations_status_observation_id",
        "job_quality_evaluations",
        type_="foreignkey",
    )
    for column_name in (
        "jd_overall_score",
        "content_independence_score",
        "temporal_score",
        "valid_until",
        "score_as_of",
        "score_policy_version",
        "corpus_snapshot_id",
        "status_observation_id",
    ):
        op.drop_column("job_quality_evaluations", column_name)
    op.alter_column(
        "job_quality_evaluations",
        "jd_snapshot_quality_score",
        new_column_name="jd_quality_score",
        existing_type=sa.Numeric(5, 2),
        existing_nullable=True,
    )
    for column_name in (
        "data_record_score",
        "content_quality_score",
        "extraction_evidence_score",
        "jd_quality_score",
    ):
        op.alter_column(
            "job_quality_evaluations",
            column_name,
            existing_type=sa.Numeric(5, 2),
            nullable=False,
        )
    op.create_check_constraint(
        "ck_job_quality_evaluations_score_status",
        "job_quality_evaluations",
        "score_status IN ('scored')",
    )
    op.create_check_constraint(
        "ck_job_quality_evaluations_data_score",
        "job_quality_evaluations",
        "data_record_score >= 0 AND data_record_score <= 100",
    )
    op.create_check_constraint(
        "ck_job_quality_evaluations_content_score",
        "job_quality_evaluations",
        "content_quality_score >= 0 AND content_quality_score <= 100",
    )
    op.create_check_constraint(
        "ck_job_quality_evaluations_evidence_score",
        "job_quality_evaluations",
        "extraction_evidence_score >= 0 AND extraction_evidence_score <= 100",
    )
    op.create_check_constraint(
        "ck_job_quality_evaluations_total_score",
        "job_quality_evaluations",
        "jd_quality_score >= 0 AND jd_quality_score <= 100",
    )
    op.drop_index(
        "ix_job_embedding_projection_states_status",
        table_name="job_embedding_projection_states",
    )
    op.drop_index(
        "ix_job_embedding_projection_states_workspace_id",
        table_name="job_embedding_projection_states",
    )
    op.drop_table("job_embedding_projection_states")
    op.drop_index(
        "ix_job_content_relations_right_assessed",
        table_name="job_content_relations",
    )
    op.drop_index(
        "ix_job_content_relations_left_assessed",
        table_name="job_content_relations",
    )
    op.drop_index(
        "ix_job_content_relations_workspace_id",
        table_name="job_content_relations",
    )
    op.drop_table("job_content_relations")
    op.drop_index(
        "ix_job_content_corpus_members_posting",
        table_name="job_content_corpus_members",
    )
    op.drop_index(
        "ix_job_content_corpus_members_workspace_id",
        table_name="job_content_corpus_members",
    )
    op.drop_table("job_content_corpus_members")
    op.drop_index(
        "ix_job_content_corpus_snapshots_workspace_id",
        table_name="job_content_corpus_snapshots",
    )
    op.drop_table("job_content_corpus_snapshots")
    op.drop_index(
        "ix_job_status_refresh_states_due",
        table_name="job_status_refresh_states",
    )
    op.drop_index(
        "ix_job_status_refresh_states_workspace_id",
        table_name="job_status_refresh_states",
    )
    op.drop_table("job_status_refresh_states")
    op.drop_index(
        "ix_job_status_observations_status_observed",
        table_name="job_status_observations",
    )
    op.drop_index(
        "ix_job_status_observations_posting_observed",
        table_name="job_status_observations",
    )
    op.drop_index(
        "ix_job_status_observations_workspace_id",
        table_name="job_status_observations",
    )
    op.drop_table("job_status_observations")
