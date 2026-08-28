"""add incremental JD content candidate index

Revision ID: 20260828_0078
Revises: 20260827_0077
Create Date: 2026-08-28

The one-time data migration builds the initial projection corpus in bounded
batches. Normal ingestion maintains one projection row per JD afterwards, so
candidate recall never needs to rebuild or scan the whole workspace corpus.
"""

from __future__ import annotations

import json
import re
import unicodedata
from collections.abc import Sequence
from datetime import datetime
from hashlib import sha256

import sqlalchemy as sa
from alembic import op

revision: str = "20260828_0078"
down_revision: str | Sequence[str] | None = "20260827_0077"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


_PROJECTION_VERSION = "jd-content-projection-v1"
_BATCH_SIZE = 500
_SPACE_AND_PUNCTUATION_RE = re.compile(r"[^0-9a-z\u3400-\u9fff]+")
_CONTACT_RE = re.compile(
    r"(?:https?://\S+|www\.\S+|[\w.+-]+@[\w.-]+|(?:电话|手机|微信|邮箱|地址)"
    r"[:：]?\s*\S+)",
    re.IGNORECASE,
)
_TEMPLATE_RE = re.compile(
    r"(?:公司简介|关于我们|企业文化|福利待遇|员工福利|免责声明|申请方式|"
    r"投递方式|联系方式|更多职位|其他岗位|五险一金|节日福利|带薪年假|"
    r"完成领导安排的其他工作|服从公司安排)",
    re.IGNORECASE,
)


def upgrade() -> None:
    op.create_table(
        "job_content_lexical_index_states",
        sa.Column("workspace_id", sa.String(), nullable=False),
        sa.Column("lexical_index_state_id", sa.String(), nullable=False),
        sa.Column("projection_version", sa.String(length=100), nullable=False),
        sa.Column(
            "index_revision",
            sa.BigInteger(),
            nullable=False,
            server_default=sa.text("0"),
        ),
        sa.Column(
            "record_count",
            sa.Integer(),
            nullable=False,
            server_default=sa.text("0"),
        ),
        sa.Column("minimum_source_time", sa.DateTime(timezone=True)),
        sa.Column("maximum_source_time", sa.DateTime(timezone=True)),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.func.now(),
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.func.now(),
        ),
        sa.CheckConstraint(
            "index_revision >= 0 AND record_count >= 0",
            name="ck_job_content_lexical_index_states_counts",
        ),
        sa.ForeignKeyConstraint(
            ["workspace_id"],
            ["workspaces.workspace_id"],
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("lexical_index_state_id"),
        sa.UniqueConstraint(
            "workspace_id",
            "projection_version",
            name="uq_job_content_lexical_index_states_version",
        ),
    )
    op.create_index(
        "ix_job_content_lexical_index_states_workspace_id",
        "job_content_lexical_index_states",
        ["workspace_id"],
    )

    op.create_table(
        "job_content_lexical_projections",
        sa.Column("workspace_id", sa.String(), nullable=False),
        sa.Column("lexical_projection_id", sa.String(), nullable=False),
        sa.Column("raw_posting_id", sa.String(), nullable=False),
        sa.Column("cleaned_content_hash", sa.String(length=64), nullable=False),
        sa.Column("projection_hash", sa.String(length=64), nullable=False),
        sa.Column("projection_version", sa.String(length=100), nullable=False),
        sa.Column("projection_text", sa.Text(), nullable=False),
        sa.Column("index_revision", sa.BigInteger(), nullable=False),
        sa.Column("indexed_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.func.now(),
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.func.now(),
        ),
        sa.CheckConstraint(
            "index_revision > 0",
            name="ck_job_content_lexical_projections_revision",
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
        sa.PrimaryKeyConstraint("lexical_projection_id"),
        sa.UniqueConstraint(
            "workspace_id",
            "raw_posting_id",
            "projection_version",
            name="uq_job_content_lexical_projections_posting_version",
        ),
    )
    op.create_index(
        "ix_job_content_lexical_projections_workspace_id",
        "job_content_lexical_projections",
        ["workspace_id"],
    )
    op.create_index(
        "ix_job_content_lexical_projections_lookup",
        "job_content_lexical_projections",
        ["workspace_id", "projection_version", "index_revision"],
    )
    op.create_index(
        "ix_job_content_lexical_projections_projection_hash",
        "job_content_lexical_projections",
        ["workspace_id", "projection_version", "projection_hash"],
    )
    op.create_index(
        "ix_job_content_lexical_projections_content_hash",
        "job_content_lexical_projections",
        ["workspace_id", "projection_version", "cleaned_content_hash"],
    )

    _backfill_projections()

    # pg_trgm was introduced by revision 20260822_0051. btree_gist lets the
    # KNN trigram index keep Workspace and projection version in the same scan.
    op.execute("CREATE EXTENSION IF NOT EXISTS pg_trgm WITH SCHEMA public")
    op.execute("CREATE EXTENSION IF NOT EXISTS btree_gist WITH SCHEMA public")
    op.create_index(
        "ix_job_content_lexical_projections_trgm_gist",
        "job_content_lexical_projections",
        ["workspace_id", "projection_version", "projection_text"],
        postgresql_using="gist",
        postgresql_ops={
            "projection_text": "public.gist_trgm_ops(siglen=64)"
        },
    )
    op.execute("ANALYZE job_content_lexical_projections")


def downgrade() -> None:
    op.drop_index(
        "ix_job_content_lexical_projections_trgm_gist",
        table_name="job_content_lexical_projections",
    )
    op.drop_index(
        "ix_job_content_lexical_projections_content_hash",
        table_name="job_content_lexical_projections",
    )
    op.drop_index(
        "ix_job_content_lexical_projections_projection_hash",
        table_name="job_content_lexical_projections",
    )
    op.drop_index(
        "ix_job_content_lexical_projections_lookup",
        table_name="job_content_lexical_projections",
    )
    op.drop_index(
        "ix_job_content_lexical_projections_workspace_id",
        table_name="job_content_lexical_projections",
    )
    op.drop_table("job_content_lexical_projections")
    op.drop_index(
        "ix_job_content_lexical_index_states_workspace_id",
        table_name="job_content_lexical_index_states",
    )
    op.drop_table("job_content_lexical_index_states")


def _backfill_projections() -> None:
    bind = op.get_bind()
    workspace_ids = tuple(
        bind.execute(
            sa.text(
                "SELECT DISTINCT workspace_id "
                "FROM cleaned_job_postings ORDER BY workspace_id"
            )
        ).scalars()
    )
    projection_table = sa.table(
        "job_content_lexical_projections",
        sa.column("workspace_id", sa.String()),
        sa.column("lexical_projection_id", sa.String()),
        sa.column("raw_posting_id", sa.String()),
        sa.column("cleaned_content_hash", sa.String()),
        sa.column("projection_hash", sa.String()),
        sa.column("projection_version", sa.String()),
        sa.column("projection_text", sa.Text()),
        sa.column("index_revision", sa.BigInteger()),
        sa.column("indexed_at", sa.DateTime(timezone=True)),
    )
    state_table = sa.table(
        "job_content_lexical_index_states",
        sa.column("workspace_id", sa.String()),
        sa.column("lexical_index_state_id", sa.String()),
        sa.column("projection_version", sa.String()),
        sa.column("index_revision", sa.BigInteger()),
        sa.column("record_count", sa.Integer()),
        sa.column("minimum_source_time", sa.DateTime(timezone=True)),
        sa.column("maximum_source_time", sa.DateTime(timezone=True)),
    )
    for workspace_id in workspace_ids:
        last_raw_posting_id = ""
        revision_no = 0
        minimum_source_time: datetime | None = None
        maximum_source_time: datetime | None = None
        while True:
            rows = bind.execute(
                sa.text(
                    """
                    SELECT c.raw_posting_id,
                           c.content_hash,
                           c.cleaning_result,
                           c.created_at,
                           r.published_at,
                           r.collected_at
                    FROM cleaned_job_postings AS c
                    JOIN raw_job_postings AS r
                      ON r.raw_posting_id = c.raw_posting_id
                     AND r.workspace_id = c.workspace_id
                    WHERE c.workspace_id = :workspace_id
                      AND c.raw_posting_id > :last_raw_posting_id
                    ORDER BY c.raw_posting_id
                    LIMIT :batch_size
                    """
                ),
                {
                    "workspace_id": workspace_id,
                    "last_raw_posting_id": last_raw_posting_id,
                    "batch_size": _BATCH_SIZE,
                },
            ).mappings().all()
            if not rows:
                break
            values: list[dict[str, object]] = []
            for row in rows:
                revision_no += 1
                raw_posting_id = str(row["raw_posting_id"])
                projection_text = _projection_text(row["cleaning_result"])
                identity = (
                    f"{workspace_id}\x1f{raw_posting_id}"
                    f"\x1f{_PROJECTION_VERSION}"
                )
                values.append(
                    {
                        "workspace_id": workspace_id,
                        "lexical_projection_id": (
                            f"jdlex_{sha256(identity.encode()).hexdigest()[:24]}"
                        ),
                        "raw_posting_id": raw_posting_id,
                        "cleaned_content_hash": row["content_hash"],
                        "projection_hash": sha256(
                            projection_text.encode("utf-8")
                        ).hexdigest(),
                        "projection_version": _PROJECTION_VERSION,
                        "projection_text": projection_text,
                        "index_revision": revision_no,
                        "indexed_at": row["created_at"],
                    }
                )
                source_times = tuple(
                    value
                    for value in (row["published_at"], row["collected_at"])
                    if isinstance(value, datetime)
                )
                if source_times:
                    incoming_min = min(source_times)
                    incoming_max = max(source_times)
                    minimum_source_time = (
                        incoming_min
                        if minimum_source_time is None
                        else min(minimum_source_time, incoming_min)
                    )
                    maximum_source_time = (
                        incoming_max
                        if maximum_source_time is None
                        else max(maximum_source_time, incoming_max)
                    )
                last_raw_posting_id = raw_posting_id
            bind.execute(projection_table.insert(), values)
        if revision_no:
            state_identity = f"{workspace_id}\x1f{_PROJECTION_VERSION}"
            bind.execute(
                state_table.insert(),
                {
                    "workspace_id": workspace_id,
                    "lexical_index_state_id": (
                        "jdlexstate_"
                        f"{sha256(state_identity.encode()).hexdigest()[:24]}"
                    ),
                    "projection_version": _PROJECTION_VERSION,
                    "index_revision": revision_no,
                    "record_count": revision_no,
                    "minimum_source_time": minimum_source_time,
                    "maximum_source_time": maximum_source_time,
                },
            )


def _projection_text(value: object) -> str:
    payload = json.loads(value) if isinstance(value, str) else value
    if not isinstance(payload, dict):
        return ""
    normalized_segments: list[str] = []
    segments = payload.get("segments")
    if not isinstance(segments, list):
        return ""
    for segment in segments:
        if not isinstance(segment, dict) or segment.get("kind") == "title":
            continue
        text = segment.get("text")
        if not isinstance(text, str):
            continue
        normalized = _normalize_content(text)
        if not normalized:
            continue
        if _TEMPLATE_RE.search(text) or _CONTACT_RE.search(text):
            continue
        normalized_segments.append(normalized)
    return "\n".join(normalized_segments)


def _normalize_content(value: str) -> str:
    normalized = unicodedata.normalize("NFKC", value).casefold()
    normalized = _CONTACT_RE.sub(" ", normalized)
    return _SPACE_AND_PUNCTUATION_RE.sub("", normalized)
