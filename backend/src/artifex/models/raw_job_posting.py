from __future__ import annotations

from datetime import datetime

from sqlalchemy import (
    DateTime,
    ForeignKey,
    Index,
    String,
    Text,
    UniqueConstraint,
    func,
    text,
)
from sqlalchemy.orm import Mapped, mapped_column

from artifex.models.base import WorkspaceScoped
from artifex.models.data_source import Base


class RawJobPosting(WorkspaceScoped, Base):
    __tablename__ = "raw_job_postings"
    __table_args__ = (
        UniqueConstraint(
            "source_id", "external_id", name="uq_raw_job_postings_source_external"
        ),
        Index(
            "ix_raw_job_postings_workspace_published_source",
            "workspace_id",
            "published_at",
            "source_id",
            "content_hash",
        ),
        # 招聘帖趋势的采集时间口径与 published_at 覆盖率都按 collected_at 划窗口。
        # 上面那条索引只覆盖 published_at，缺了这条时按采集时间取数就是全表扫。
        Index(
            "ix_raw_job_postings_workspace_collected",
            "workspace_id",
            "collected_at",
            "source_id",
        ),
        # role-growth 的窗口过滤打在 COALESCE(published_at, collected_at) 上。
        # COALESCE 对普通 b-tree 不可用，所以这里必须是表达式索引，而且表达式要和
        # DashboardRepository._role_growth_event_time 一字不差。
        Index(
            "ix_raw_job_postings_workspace_event_time",
            "workspace_id",
            text("COALESCE(published_at, collected_at)"),
            "source_id",
        ),
    )

    raw_posting_id: Mapped[str] = mapped_column(String, primary_key=True)
    source_id: Mapped[str] = mapped_column(
        ForeignKey("data_sources.source_id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    )
    external_id: Mapped[str] = mapped_column(Text, nullable=False)
    title: Mapped[str] = mapped_column(String(300), nullable=False)
    company: Mapped[str | None] = mapped_column(String(300))
    location: Mapped[str | None] = mapped_column(String(200))
    raw_text: Mapped[str] = mapped_column(Text, nullable=False)
    source_url: Mapped[str | None] = mapped_column(Text)
    content_hash: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    published_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    collected_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
    processing_status: Mapped[str] = mapped_column(
        String(30), nullable=False, default="pending"
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        server_default=func.now(),
        onupdate=func.now(),
    )


__all__ = ["RawJobPosting"]
