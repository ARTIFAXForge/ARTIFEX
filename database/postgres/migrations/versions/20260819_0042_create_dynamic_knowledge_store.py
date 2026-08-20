"""create authoritative dynamic knowledge store"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op


revision: str = "20260819_0042"
down_revision: str | Sequence[str] | None = "20260819_0041"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def _workspace(name: str) -> sa.Column:
    return sa.Column(
        "workspace_id",
        sa.String(),
        sa.ForeignKey("workspaces.workspace_id", ondelete="RESTRICT"),
        nullable=False,
    )


def _timestamps() -> tuple[sa.Column, sa.Column]:
    return (
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
    )


def upgrade() -> None:
    op.create_table(
        "knowledge_sources",
        _workspace("knowledge_sources"),
        sa.Column("source_id", sa.String(100), primary_key=True),
        sa.Column("name", sa.String(200), nullable=False),
        sa.Column("domains", sa.JSON(), nullable=False),
        sa.Column("source_type", sa.String(50), nullable=False),
        sa.Column("trust_score", sa.Numeric(5, 4), nullable=False),
        sa.Column("knowledge_domains", sa.JSON(), nullable=False),
        sa.Column("status", sa.String(20), nullable=False, server_default="active"),
        *_timestamps(),
        sa.UniqueConstraint("workspace_id", "source_id", name="uq_knowledge_sources_workspace_source"),
        sa.CheckConstraint("trust_score >= 0 AND trust_score <= 1", name="ck_knowledge_sources_trust_score"),
        sa.CheckConstraint("status IN ('active', 'inactive')", name="ck_knowledge_sources_status"),
    )
    op.create_table(
        "knowledge_documents",
        _workspace("knowledge_documents"),
        sa.Column("document_id", sa.String(120), primary_key=True),
        sa.Column("source_id", sa.String(100), nullable=False),
        sa.Column("url", sa.Text(), nullable=False),
        sa.Column("canonical_url", sa.Text(), nullable=False),
        sa.Column("title", sa.String(500), nullable=False),
        sa.Column("content_hash", sa.String(64), nullable=False),
        sa.Column("content_location", sa.Text()),
        sa.Column("published_at", sa.DateTime(timezone=True)),
        sa.Column("updated_at", sa.DateTime(timezone=True)),
        sa.Column("first_seen_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("fetched_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("status", sa.String(20), nullable=False, server_default="active"),
        sa.Column("metadata_json", sa.JSON(), nullable=False),
        sa.UniqueConstraint("workspace_id", "canonical_url", name="uq_knowledge_documents_workspace_url"),
        sa.CheckConstraint("status IN ('active', 'superseded', 'review', 'deleted', 'failed')", name="ck_knowledge_documents_status"),
    )
    op.create_index("ix_knowledge_documents_content_hash", "knowledge_documents", ["workspace_id", "content_hash"])
    op.create_table(
        "knowledge_versions",
        _workspace("knowledge_versions"),
        sa.Column("version_id", sa.String(120), primary_key=True),
        sa.Column("document_id", sa.String(120), nullable=False),
        sa.Column("version_no", sa.Integer(), nullable=False),
        sa.Column("content_hash", sa.String(64), nullable=False),
        sa.Column("quality_score", sa.Numeric(5, 4), nullable=False),
        sa.Column("extraction_model", sa.String(200)),
        sa.Column("prompt_version", sa.String(100)),
        sa.Column("schema_version", sa.String(100), nullable=False),
        sa.Column("valid_from", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("valid_to", sa.DateTime(timezone=True)),
        sa.Column("status", sa.String(20), nullable=False, server_default="active"),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.UniqueConstraint("workspace_id", "document_id", "version_no", name="uq_knowledge_versions_document_version"),
        sa.CheckConstraint("quality_score >= 0 AND quality_score <= 1", name="ck_knowledge_versions_quality_score"),
        sa.CheckConstraint("status IN ('active', 'superseded', 'review', 'deleted', 'failed')", name="ck_knowledge_versions_status"),
    )
    op.create_index("ix_knowledge_versions_document_id", "knowledge_versions", ["document_id"])
    op.create_table(
        "knowledge_entities",
        _workspace("knowledge_entities"),
        sa.Column("entity_id", sa.String(120), primary_key=True),
        sa.Column("canonical_name", sa.String(300), nullable=False),
        sa.Column("entity_type", sa.String(50), nullable=False),
        sa.Column("knowledge_class", sa.String(20), nullable=False, server_default="dynamic"),
        sa.Column("description", sa.Text()),
        sa.Column("aliases", sa.JSON(), nullable=False),
        sa.Column("confidence", sa.Numeric(5, 4), nullable=False),
        sa.Column("trust_score", sa.Numeric(5, 4), nullable=False),
        sa.Column("freshness_score", sa.Numeric(5, 4), nullable=False),
        sa.Column("quality_score", sa.Numeric(5, 4), nullable=False),
        sa.Column("first_seen_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("last_seen_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("status", sa.String(20), nullable=False, server_default="active"),
        sa.Column("metadata_json", sa.JSON(), nullable=False),
        sa.UniqueConstraint("workspace_id", "canonical_name", "entity_type", name="uq_knowledge_entities_name_type"),
        sa.CheckConstraint("knowledge_class IN ('foundational', 'dynamic')", name="ck_knowledge_entities_class"),
        sa.CheckConstraint("confidence >= 0 AND confidence <= 1 AND trust_score >= 0 AND trust_score <= 1 AND freshness_score >= 0 AND freshness_score <= 1 AND quality_score >= 0 AND quality_score <= 1", name="ck_knowledge_entities_scores"),
    )
    op.create_table(
        "knowledge_relations",
        _workspace("knowledge_relations"),
        sa.Column("relation_id", sa.String(120), primary_key=True),
        sa.Column("source_entity_id", sa.String(120), nullable=False),
        sa.Column("target_entity_id", sa.String(120), nullable=False),
        sa.Column("relation_type", sa.String(50), nullable=False),
        sa.Column("version_id", sa.String(120), nullable=False),
        sa.Column("confidence", sa.Numeric(5, 4), nullable=False),
        sa.Column("evidence_text", sa.Text(), nullable=False),
        sa.Column("valid_from", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("valid_to", sa.DateTime(timezone=True)),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.UniqueConstraint("workspace_id", "source_entity_id", "target_entity_id", "relation_type", "version_id", name="uq_knowledge_relations_version_edge"),
        sa.CheckConstraint("confidence >= 0 AND confidence <= 1", name="ck_knowledge_relations_confidence"),
    )
    for name, table, columns in (
        ("ix_knowledge_relations_source_entity", "knowledge_relations", ["source_entity_id"]),
        ("ix_knowledge_relations_target_entity", "knowledge_relations", ["target_entity_id"]),
        ("ix_knowledge_relations_version", "knowledge_relations", ["version_id"]),
    ):
        op.create_index(name, table, columns)
    op.create_table(
        "knowledge_entity_evidence",
        _workspace("knowledge_entity_evidence"),
        sa.Column("evidence_id", sa.String(120), primary_key=True),
        sa.Column("entity_id", sa.String(120), nullable=False),
        sa.Column("version_id", sa.String(120), nullable=False),
        sa.Column("evidence_text", sa.Text(), nullable=False),
        sa.Column("source_url", sa.Text(), nullable=False),
        sa.Column("content_hash", sa.String(64), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
    )
    op.create_index("ix_knowledge_entity_evidence_entity", "knowledge_entity_evidence", ["entity_id"])
    op.create_index("ix_knowledge_entity_evidence_version", "knowledge_entity_evidence", ["version_id"])
    op.create_table(
        "knowledge_extraction_cache",
        _workspace("knowledge_extraction_cache"),
        sa.Column("cache_id", sa.String(120), primary_key=True),
        sa.Column("content_hash", sa.String(64), nullable=False),
        sa.Column("model", sa.String(200), nullable=False),
        sa.Column("prompt_version", sa.String(100), nullable=False),
        sa.Column("schema_version", sa.String(100), nullable=False),
        sa.Column("extraction_payload", sa.JSON(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.UniqueConstraint("workspace_id", "content_hash", "model", "prompt_version", "schema_version", name="uq_knowledge_extraction_cache_fingerprint"),
    )
    op.create_table(
        "knowledge_skill_candidates",
        _workspace("knowledge_skill_candidates"),
        sa.Column("candidate_id", sa.String(120), primary_key=True),
        sa.Column("normalized_name", sa.String(300), nullable=False),
        sa.Column("entity_id", sa.String(120)),
        sa.Column("first_seen_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("mention_count", sa.Integer(), nullable=False, server_default="1"),
        sa.Column("corroboration_score", sa.Numeric(5, 4), nullable=False, server_default="0"),
        sa.Column("status", sa.String(20), nullable=False, server_default="new"),
        sa.UniqueConstraint("workspace_id", "normalized_name", name="uq_knowledge_skill_candidates_name"),
        sa.CheckConstraint("status IN ('new', 'verified', 'rejected', 'merged')", name="ck_knowledge_skill_candidates_status"),
        sa.CheckConstraint("corroboration_score >= 0 AND corroboration_score <= 1", name="ck_knowledge_skill_candidates_corroboration"),
    )
    op.create_table(
        "knowledge_ingestion_jobs",
        _workspace("knowledge_ingestion_jobs"),
        sa.Column("job_id", sa.String(120), primary_key=True),
        sa.Column("status", sa.String(20), nullable=False, server_default="pending"),
        sa.Column("started_at", sa.DateTime(timezone=True)),
        sa.Column("finished_at", sa.DateTime(timezone=True)),
        sa.Column("metrics", sa.JSON(), nullable=False),
        sa.Column("error_message", sa.Text()),
        sa.CheckConstraint("status IN ('pending', 'running', 'succeeded', 'failed')", name="ck_knowledge_ingestion_jobs_status"),
    )


def downgrade() -> None:
    for table in (
        "knowledge_ingestion_jobs",
        "knowledge_skill_candidates",
        "knowledge_extraction_cache",
        "knowledge_entity_evidence",
        "knowledge_relations",
        "knowledge_entities",
        "knowledge_versions",
        "knowledge_documents",
        "knowledge_sources",
    ):
        op.drop_table(table)
