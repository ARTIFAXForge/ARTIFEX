"""create evidence-first dynamic knowledge fact tables"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op


revision: str = "20260819_0046"
down_revision: str | Sequence[str] | None = "20260819_0045"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def _workspace() -> sa.Column:
    return sa.Column(
        "workspace_id",
        sa.String(),
        sa.ForeignKey("workspaces.workspace_id", ondelete="RESTRICT"),
        nullable=False,
    )


def upgrade() -> None:
    op.create_table(
        "dynamic_knowledge_entities",
        _workspace(),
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
        sa.UniqueConstraint(
            "workspace_id", "canonical_name", "entity_type",
            name="uq_dynamic_knowledge_entities_name_type",
        ),
        sa.CheckConstraint(
            "knowledge_class IN ('foundational', 'dynamic')",
            name="ck_dynamic_knowledge_entities_class",
        ),
        sa.CheckConstraint(
            "confidence >= 0 AND confidence <= 1 AND trust_score >= 0 AND trust_score <= 1 "
            "AND freshness_score >= 0 AND freshness_score <= 1 "
            "AND quality_score >= 0 AND quality_score <= 1",
            name="ck_dynamic_knowledge_entities_scores",
        ),
    )

    op.create_table(
        "dynamic_knowledge_relations",
        _workspace(),
        sa.Column("relation_id", sa.String(120), primary_key=True),
        sa.Column(
            "source_entity_id", sa.String(120),
            sa.ForeignKey("dynamic_knowledge_entities.entity_id", ondelete="RESTRICT"),
            nullable=False,
        ),
        sa.Column(
            "target_entity_id", sa.String(120),
            sa.ForeignKey("dynamic_knowledge_entities.entity_id", ondelete="RESTRICT"),
            nullable=False,
        ),
        sa.Column(
            "relation_type", sa.String(50), nullable=False,
        ),
        sa.Column(
            "version_id", sa.String(120),
            sa.ForeignKey("dynamic_knowledge_versions.version_id", ondelete="RESTRICT"),
            nullable=False,
        ),
        sa.Column("confidence", sa.Numeric(5, 4), nullable=False),
        sa.Column("evidence_text", sa.Text(), nullable=False),
        sa.Column("valid_from", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("valid_to", sa.DateTime(timezone=True)),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.UniqueConstraint(
            "workspace_id", "source_entity_id", "target_entity_id", "relation_type", "version_id",
            name="uq_dynamic_knowledge_relations_version_edge",
        ),
        sa.CheckConstraint(
            "confidence >= 0 AND confidence <= 1",
            name="ck_dynamic_knowledge_relations_confidence",
        ),
        sa.CheckConstraint("length(trim(evidence_text)) > 0", name="ck_dynamic_knowledge_relations_evidence"),
    )
    op.create_index(
        "ix_dynamic_knowledge_relations_source_entity",
        "dynamic_knowledge_relations",
        ["workspace_id", "source_entity_id"],
    )
    op.create_index(
        "ix_dynamic_knowledge_relations_target_entity",
        "dynamic_knowledge_relations",
        ["workspace_id", "target_entity_id"],
    )
    op.create_index(
        "ix_dynamic_knowledge_relations_version",
        "dynamic_knowledge_relations",
        ["workspace_id", "version_id"],
    )

    op.create_table(
        "dynamic_knowledge_entity_evidence",
        _workspace(),
        sa.Column("evidence_id", sa.String(120), primary_key=True),
        sa.Column(
            "entity_id", sa.String(120),
            sa.ForeignKey("dynamic_knowledge_entities.entity_id", ondelete="RESTRICT"),
        ),
        sa.Column(
            "relation_id", sa.String(120),
            sa.ForeignKey("dynamic_knowledge_relations.relation_id", ondelete="RESTRICT"),
        ),
        sa.Column(
            "version_id", sa.String(120),
            sa.ForeignKey("dynamic_knowledge_versions.version_id", ondelete="RESTRICT"),
            nullable=False,
        ),
        sa.Column("evidence_text", sa.Text(), nullable=False),
        sa.Column("source_url", sa.Text(), nullable=False),
        sa.Column("content_hash", sa.String(64), nullable=False),
        sa.Column("extraction_model", sa.String(200), nullable=False),
        sa.Column("prompt_version", sa.String(100), nullable=False),
        sa.Column("schema_version", sa.String(100), nullable=False),
        sa.Column("locator_json", sa.JSON(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.CheckConstraint(
            "(entity_id IS NOT NULL AND relation_id IS NULL) OR "
            "(entity_id IS NULL AND relation_id IS NOT NULL)",
            name="ck_dynamic_knowledge_evidence_one_subject",
        ),
        sa.CheckConstraint("length(trim(evidence_text)) > 0", name="ck_dynamic_knowledge_evidence_text"),
    )
    op.create_index(
        "ix_dynamic_knowledge_entity_evidence_entity",
        "dynamic_knowledge_entity_evidence",
        ["workspace_id", "entity_id"],
    )
    op.create_index(
        "ix_dynamic_knowledge_entity_evidence_relation",
        "dynamic_knowledge_entity_evidence",
        ["workspace_id", "relation_id"],
    )
    op.create_index(
        "ix_dynamic_knowledge_entity_evidence_version",
        "dynamic_knowledge_entity_evidence",
        ["workspace_id", "version_id"],
    )


def downgrade() -> None:
    op.drop_table("dynamic_knowledge_entity_evidence")
    op.drop_index(
        "ix_dynamic_knowledge_relations_version",
        table_name="dynamic_knowledge_relations",
    )
    op.drop_index(
        "ix_dynamic_knowledge_relations_target_entity",
        table_name="dynamic_knowledge_relations",
    )
    op.drop_index(
        "ix_dynamic_knowledge_relations_source_entity",
        table_name="dynamic_knowledge_relations",
    )
    op.drop_table("dynamic_knowledge_relations")
    op.drop_table("dynamic_knowledge_entities")
