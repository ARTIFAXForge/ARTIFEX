"""Align ORM declarations with the authoritative database schema.

Revision ID: 20260826_0074
Revises: 20260826_0073
Create Date: 2026-08-26
"""

from __future__ import annotations

from collections.abc import Sequence

from alembic import op


revision: str = "20260826_0074"
down_revision: str | Sequence[str] | None = "20260826_0073"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


_MISSING_INDEXES: tuple[tuple[str, str, tuple[str, ...]], ...] = (
    (
        "ix_dynamic_knowledge_documents_workspace_id",
        "dynamic_knowledge_documents",
        ("workspace_id",),
    ),
    (
        "ix_dynamic_knowledge_entities_workspace_id",
        "dynamic_knowledge_entities",
        ("workspace_id",),
    ),
    (
        "ix_dynamic_knowledge_entity_evidence_workspace_id",
        "dynamic_knowledge_entity_evidence",
        ("workspace_id",),
    ),
    (
        "ix_dynamic_knowledge_extraction_cache_workspace_id",
        "dynamic_knowledge_extraction_cache",
        ("workspace_id",),
    ),
    (
        "ix_dynamic_knowledge_ingestion_jobs_document_id",
        "dynamic_knowledge_ingestion_jobs",
        ("document_id",),
    ),
    (
        "ix_dynamic_knowledge_ingestion_jobs_version_id",
        "dynamic_knowledge_ingestion_jobs",
        ("version_id",),
    ),
    (
        "ix_dynamic_knowledge_ingestion_jobs_workspace_id",
        "dynamic_knowledge_ingestion_jobs",
        ("workspace_id",),
    ),
    (
        "ix_dynamic_knowledge_relations_workspace_id",
        "dynamic_knowledge_relations",
        ("workspace_id",),
    ),
    (
        "ix_dynamic_knowledge_versions_workspace_id",
        "dynamic_knowledge_versions",
        ("workspace_id",),
    ),
    (
        "ix_emerging_role_candidates_workspace_id",
        "emerging_role_candidates",
        ("workspace_id",),
    ),
    (
        "ix_emerging_role_discovery_runs_workspace_id",
        "emerging_role_discovery_runs",
        ("workspace_id",),
    ),
    (
        "ix_emerging_role_members_workspace_id",
        "emerging_role_members",
        ("workspace_id",),
    ),
    (
        "ix_emerging_role_skills_workspace_id",
        "emerging_role_skills",
        ("workspace_id",),
    ),
    (
        "ix_extraction_revision_idempotency_workspace_id",
        "extraction_revision_idempotency",
        ("workspace_id",),
    ),
    (
        "ix_extraction_revisions_workspace_id",
        "extraction_revisions",
        ("workspace_id",),
    ),
    (
        "ix_graph_projection_states_workspace_id",
        "graph_projection_states",
        ("workspace_id",),
    ),
    (
        "ix_job_evolution_changes_evolution_id",
        "job_evolution_changes",
        ("evolution_id",),
    ),
    (
        "ix_job_evolution_changes_skill_id",
        "job_evolution_changes",
        ("skill_id",),
    ),
    (
        "ix_job_evolution_changes_workspace_id",
        "job_evolution_changes",
        ("workspace_id",),
    ),
    (
        "ix_job_evolution_runs_job_id",
        "job_evolution_runs",
        ("job_id",),
    ),
    (
        "ix_job_evolution_runs_workspace_id",
        "job_evolution_runs",
        ("workspace_id",),
    ),
    (
        "ix_knowledge_skill_candidates_workspace_id",
        "knowledge_skill_candidates",
        ("workspace_id",),
    ),
    (
        "ix_knowledge_sources_workspace_id",
        "knowledge_sources",
        ("workspace_id",),
    ),
)

_INDEX_RENAMES: tuple[tuple[str, str], ...] = (
    ("ix_learning_path_steps_workspace", "ix_learning_path_steps_workspace_id"),
    ("ix_match_results_workspace", "ix_match_results_workspace_id"),
    ("ix_recommendation_items_workspace", "ix_recommendation_items_workspace_id"),
)


def _rename_index(old_name: str, new_name: str) -> None:
    op.execute(f'ALTER INDEX "{old_name}" RENAME TO "{new_name}"')


def upgrade() -> None:
    for index_name, table_name, columns in _MISSING_INDEXES:
        op.create_index(index_name, table_name, columns)

    # These indexes already have the intended columns. Rename them instead of
    # rebuilding them solely to align SQLAlchemy's naming convention.
    for old_name, new_name in _INDEX_RENAMES:
        _rename_index(old_name, new_name)


def downgrade() -> None:
    for old_name, new_name in reversed(_INDEX_RENAMES):
        _rename_index(new_name, old_name)

    for index_name, table_name, _columns in reversed(_MISSING_INDEXES):
        op.drop_index(index_name, table_name=table_name)
