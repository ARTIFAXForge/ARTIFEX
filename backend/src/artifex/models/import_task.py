from __future__ import annotations

from datetime import datetime
from decimal import Decimal
from enum import StrEnum
from typing import Any

from sqlalchemy import (
    BigInteger,
    CheckConstraint,
    DateTime,
    ForeignKey,
    Integer,
    Index,
    JSON,
    Numeric,
    String,
    Text,
    UniqueConstraint,
    text,
    func,
)
from sqlalchemy.orm import Mapped, mapped_column

from artifex.models.base import WorkspaceScoped
from artifex.models.data_source import Base
from artifex.models.raw_job_posting import RawJobPosting as RawJobPosting


class TaskStatus(StrEnum):
    PENDING = "pending"
    RUNNING = "running"
    SUCCEEDED = "succeeded"
    FAILED = "failed"
    CANCELLED = "cancelled"


class ImportItemStatus(StrEnum):
    ACCEPTED = "accepted"
    REJECTED = "rejected"
    PROCESSING = "processing"
    SUCCEEDED = "succeeded"
    FAILED = "failed"


class ImportTask(WorkspaceScoped, Base):
    __tablename__ = "import_tasks"
    __table_args__ = (
        CheckConstraint(
            "status IN ('pending', 'running', 'succeeded', 'failed', 'cancelled')",
            name="ck_import_tasks_status",
        ),
        CheckConstraint(
            "progress >= 0 AND progress <= 1",
            name="ck_import_tasks_progress",
        ),
        CheckConstraint(
            "accepted_count >= 0 AND rejected_count >= 0 "
            "AND processed_count >= 0 AND failed_count >= 0",
            name="ck_import_tasks_counts",
        ),
        CheckConstraint(
            "attempt_count >= 0",
            name="ck_import_tasks_attempt_count",
        ),
        CheckConstraint(
            "(locked_by IS NULL) = (locked_until IS NULL)",
            name="ck_import_tasks_lease_pair",
        ),
        Index(
            "ix_import_tasks_status_created_at",
            "status",
            "created_at",
        ),
        Index(
            "ix_import_tasks_status_locked_until_created_at",
            "status",
            "locked_until",
            "created_at",
        ),
    )

    task_id: Mapped[str] = mapped_column(String, primary_key=True)
    source_id: Mapped[str] = mapped_column(
        ForeignKey("data_sources.source_id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    )
    status: Mapped[str] = mapped_column(String(20), nullable=False)
    accepted_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    rejected_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    processed_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    failed_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    progress: Mapped[Decimal] = mapped_column(
        Numeric(5, 4), nullable=False, default=Decimal("0")
    )
    message: Mapped[str | None] = mapped_column(Text)
    locked_by: Mapped[str | None] = mapped_column(String(200))
    locked_until: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    attempt_count: Mapped[int] = mapped_column(
        Integer,
        nullable=False,
        default=0,
        server_default=text("0"),
    )
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        server_default=func.now(),
        onupdate=func.now(),
    )


class CleanedJobPosting(WorkspaceScoped, Base):
    __tablename__ = "cleaned_job_postings"
    __table_args__ = (
        UniqueConstraint("raw_posting_id", name="uq_cleaned_job_postings_raw_posting"),
        CheckConstraint(
            "(canonical_raw_posting_id IS NULL AND dedup_status = 'canonical') OR "
            "(canonical_raw_posting_id IS NOT NULL AND "
            "dedup_status = 'duplicate_content')",
            name="ck_cleaned_job_postings_dedup_status",
        ),
        Index(
            "uq_cleaned_job_postings_canonical_content_hash",
            "workspace_id",
            "content_hash",
            unique=True,
            postgresql_where=text("canonical_raw_posting_id IS NULL"),
        ),
    )

    cleaned_posting_id: Mapped[str] = mapped_column(String, primary_key=True)
    raw_posting_id: Mapped[str] = mapped_column(
        ForeignKey("raw_job_postings.raw_posting_id", ondelete="CASCADE"),
        nullable=False,
    )
    content_hash: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    canonical_raw_posting_id: Mapped[str | None] = mapped_column(
        ForeignKey("raw_job_postings.raw_posting_id", ondelete="RESTRICT")
    )
    dedup_status: Mapped[str] = mapped_column(
        String(30), nullable=False, default="canonical"
    )
    cleaning_result: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        server_default=func.now(),
        onupdate=func.now(),
    )


class ImportTaskItem(WorkspaceScoped, Base):
    __tablename__ = "import_task_items"
    __table_args__ = (
        UniqueConstraint(
            "task_id", "external_id", name="uq_import_task_items_task_external"
        ),
        Index(
            "ix_import_task_items_task_status_locked_until",
            "task_id",
            "status",
            "locked_until",
            "item_id",
        ),
        CheckConstraint(
            "attempt_count >= 0",
            name="ck_import_task_items_attempt_count",
        ),
        CheckConstraint(
            "(locked_by IS NULL) = (locked_until IS NULL)",
            name="ck_import_task_items_lease_pair",
        ),
    )

    item_id: Mapped[int] = mapped_column(
        BigInteger, primary_key=True, autoincrement=True
    )
    task_id: Mapped[str] = mapped_column(
        ForeignKey("import_tasks.task_id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    raw_posting_id: Mapped[str | None] = mapped_column(
        ForeignKey("raw_job_postings.raw_posting_id", ondelete="SET NULL"), index=True
    )
    external_id: Mapped[str] = mapped_column(Text, nullable=False)
    status: Mapped[str] = mapped_column(String(20), nullable=False)
    error_code: Mapped[str | None] = mapped_column(String(100))
    error_message: Mapped[str | None] = mapped_column(Text)
    locked_by: Mapped[str | None] = mapped_column(String(200))
    locked_until: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    attempt_count: Mapped[int] = mapped_column(
        Integer,
        nullable=False,
        default=0,
        server_default=text("0"),
    )
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        server_default=func.now(),
        onupdate=func.now(),
    )
