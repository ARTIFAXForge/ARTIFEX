"""scope JD content-reuse relations to cross-source comparisons

Revision ID: 20260828_0080
Revises: 20260828_0079
Create Date: 2026-08-28

Same-source duplicates, reposts, and revisions belong to deterministic
deduplication governance. They must not be persisted as cross-source content
reuse risk. Existing same-source relation rows are derived data and are removed;
source postings and quality evaluations remain untouched.
"""

from __future__ import annotations

from collections.abc import Sequence

from alembic import op

revision: str = "20260828_0080"
down_revision: str | Sequence[str] | None = "20260828_0079"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


_TRIGGER_NAME = "trg_job_content_relations_cross_source"
_FUNCTION_NAME = "enforce_job_content_relation_cross_source"


def upgrade() -> None:
    op.execute(
        """
        DELETE FROM job_content_relations AS relation
        USING raw_job_postings AS left_posting,
              raw_job_postings AS right_posting
        WHERE left_posting.raw_posting_id = relation.left_raw_posting_id
          AND right_posting.raw_posting_id = relation.right_raw_posting_id
          AND left_posting.source_id = right_posting.source_id
        """
    )
    op.execute(
        f"""
        CREATE FUNCTION {_FUNCTION_NAME}()
        RETURNS trigger
        LANGUAGE plpgsql
        AS $$
        DECLARE
            left_source_id text;
            right_source_id text;
        BEGIN
            SELECT source_id INTO left_source_id
            FROM raw_job_postings
            WHERE raw_posting_id = NEW.left_raw_posting_id;

            SELECT source_id INTO right_source_id
            FROM raw_job_postings
            WHERE raw_posting_id = NEW.right_raw_posting_id;

            IF left_source_id = right_source_id THEN
                RAISE EXCEPTION
                    'job_content_relations only supports cross-source pairs'
                    USING ERRCODE = '23514';
            END IF;
            RETURN NEW;
        END;
        $$
        """
    )
    op.execute(
        f"""
        CREATE TRIGGER {_TRIGGER_NAME}
        BEFORE INSERT OR UPDATE OF left_raw_posting_id, right_raw_posting_id
        ON job_content_relations
        FOR EACH ROW
        EXECUTE FUNCTION {_FUNCTION_NAME}()
        """
    )


def downgrade() -> None:
    op.execute(
        f"DROP TRIGGER IF EXISTS {_TRIGGER_NAME} ON job_content_relations"
    )
    op.execute(f"DROP FUNCTION IF EXISTS {_FUNCTION_NAME}()")
    # Removed rows are derived detector output and can be regenerated from the
    # immutable raw/cleaned postings. Downgrade intentionally does not invent
    # or restore obsolete same-source risk relations.
