"""add PostgreSQL lexical projection for dynamic knowledge evidence"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import TSVECTOR


revision: str = "20260824_0066"
down_revision: str | Sequence[str] | None = "20260824_0065"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "dynamic_knowledge_entity_evidence",
        sa.Column(
            "search_text",
            sa.Text(),
            sa.Computed(
                "coalesce(evidence_text, '') || ' ' || coalesce(source_url, '')",
                persisted=True,
            ),
            nullable=False,
        ),
    )
    op.add_column(
        "dynamic_knowledge_entity_evidence",
        sa.Column(
            "search_vector",
            TSVECTOR(),
            # PostgreSQL generated columns cannot reference another generated
            # column. Keep this expression in sync with ``search_text`` while
            # expanding the source expression directly here.
            sa.Computed(
                "to_tsvector('simple', coalesce(evidence_text, '') || ' ' || coalesce(source_url, ''))",
                persisted=True,
            ),
            nullable=False,
        ),
    )
    op.create_index(
        "ix_dynamic_knowledge_entity_evidence_search_vector",
        "dynamic_knowledge_entity_evidence",
        ["search_vector"],
        postgresql_using="gin",
    )


def downgrade() -> None:
    op.drop_index(
        "ix_dynamic_knowledge_entity_evidence_search_vector",
        table_name="dynamic_knowledge_entity_evidence",
    )
    op.drop_column("dynamic_knowledge_entity_evidence", "search_vector")
    op.drop_column("dynamic_knowledge_entity_evidence", "search_text")
