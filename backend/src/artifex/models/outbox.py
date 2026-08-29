from __future__ import annotations

from datetime import datetime
from enum import StrEnum
from typing import Any
from uuid import uuid4

from sqlalchemy import (
    CheckConstraint,
    DateTime,
    Index,
    Integer,
    String,
    Text,
    func,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from artifex.models.base import WorkspaceScoped
from artifex.models.data_source import Base


class OutboxStatus(StrEnum):
    PENDING = "pending"
    PROCESSED = "processed"
    FAILED = "failed"


# 一条删除补偿事件最多携带多少个对象键。补偿 worker 会拒收超限事件（超限事件
# 永远处理不掉，文件就永久泄漏），所以入队侧必须按同一个上限分片，两端不能各写一份。
RESUME_FILE_DELETION_MAX_OBJECT_KEYS = 1000


class OutboxEventType(StrEnum):
    EXTRACTION_REVISION_CHANGED = "extraction.revision.changed"
    JOB_PUBLISHED = "job.published"
    JOB_QUALITY_SCORING_REQUESTED = "job.quality.scoring.requested"
    JOB_ARCHIVED = "job.archived"
    JOB_RETRIEVAL_UPDATED = "job.retrieval.updated"
    JOB_RETRIEVAL_DELETED = "job.retrieval.deleted"
    SKILL_PUBLISHED = "skill.published"
    SKILL_ARCHIVED = "skill.archived"
    SKILL_MERGED = "skill.merged"
    SKILL_RESOLUTION_REQUESTED = "skill.resolution.requested"
    SKILL_RETRIEVAL_UPDATED = "skill.retrieval.updated"
    SKILL_RETRIEVAL_DELETED = "skill.retrieval.deleted"
    AGENT_RUN_WAKEUP = "agent.run.wakeup"
    KNOWLEDGE_UPDATED = "knowledge.updated"
    KNOWLEDGE_DELETED = "knowledge.deleted"
    GRAPHRAG_EXPORT_REQUIRED = "graphrag.export.required"
    SOURCE_PROFILE_ACTIVATED = "source.profile.activated@1"
    SOURCE_DISCOVERY_COMPLETED = "source.discovery.completed@1"
    SOURCE_DEGRADED = "source.degraded@1"
    SOURCE_REPROFILE_REQUESTED = "source.reprofile.requested@1"
    JOB_CANDIDATE_DISCOVERED = "job.candidate.discovered@1"
    JOB_LOCATOR_CREATED = "job.locator.created@1"
    JOB_LOCATOR_UPDATED = "job.locator.updated@1"
    JOB_LOCATOR_UNRESOLVED = "job.locator.unresolved@1"
    RESUME_FILE_DELETION_REQUESTED = "resume.file.deletion.requested@1"


class OutboxEvent(WorkspaceScoped, Base):
    __tablename__ = "outbox_events"
    __table_args__ = (
        CheckConstraint(
            "status IN ('pending', 'processed', 'failed')",
            name="ck_outbox_events_status",
        ),
        CheckConstraint(
            "retry_count >= 0",
            name="ck_outbox_events_retry_count",
        ),
        CheckConstraint(
            "attempt_count >= 0",
            name="ck_outbox_events_attempt_count",
        ),
        CheckConstraint(
            "(locked_by IS NULL) = (locked_until IS NULL)",
            name="ck_outbox_events_lease_pair",
        ),
        Index(
            "ix_outbox_events_pending",
            "status",
            "locked_until",
            "available_at",
            "created_at",
            postgresql_where=text("status = 'pending'"),
        ),
        Index(
            "ix_outbox_events_aggregate",
            "workspace_id",
            "aggregate_type",
            "aggregate_id",
            "status",
            "created_at",
            "event_id",
        ),
    )

    event_id: Mapped[str] = mapped_column(
        String,
        primary_key=True,
        default=lambda: f"evt_{uuid4().hex}",
    )
    event_type: Mapped[str] = mapped_column(String(100), nullable=False)
    aggregate_type: Mapped[str] = mapped_column(String(50), nullable=False)
    aggregate_id: Mapped[str] = mapped_column(String, nullable=False)
    payload: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False)
    status: Mapped[str] = mapped_column(
        String(20),
        nullable=False,
        default=OutboxStatus.PENDING.value,
        server_default=OutboxStatus.PENDING.value,
    )
    retry_count: Mapped[int] = mapped_column(
        Integer,
        nullable=False,
        default=0,
        server_default="0",
    )
    locked_by: Mapped[str | None] = mapped_column(String(200))
    locked_until: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    attempt_count: Mapped[int] = mapped_column(
        Integer,
        nullable=False,
        default=0,
        server_default="0",
    )
    available_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        server_default=func.now(),
    )
    processed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    last_error: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        server_default=func.now(),
    )


__all__ = ["OutboxEvent", "OutboxEventType", "OutboxStatus"]
