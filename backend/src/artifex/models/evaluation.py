from __future__ import annotations

from datetime import datetime
from enum import StrEnum

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    DateTime,
    ForeignKeyConstraint,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
    func,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column, relationship

from artifex.models.base import Base, WorkspaceScoped


class EvaluationType(StrEnum):
    JD_PARSING = "jd_parsing"
    RESUME_EXTRACTION = "resume_extraction"
    MATCHING = "matching"
    GRAPH_SCHEMA = "graph_schema"
    EVOLUTION = "evolution"


class EvaluationDatasetStatus(StrEnum):
    READY = "ready"
    ARCHIVED = "archived"


class EvaluationRunStatus(StrEnum):
    PENDING = "pending"
    RUNNING = "running"
    SUCCEEDED = "succeeded"
    FAILED = "failed"
    CANCELLED = "cancelled"


_EVALUATION_TYPES = ", ".join(repr(item.value) for item in EvaluationType)
_DATASET_STATUSES = ", ".join(repr(item.value) for item in EvaluationDatasetStatus)
_RUN_STATUSES = ", ".join(repr(item.value) for item in EvaluationRunStatus)


class EvaluationDataset(WorkspaceScoped, Base):
    __tablename__ = "evaluation_datasets"
    __table_args__ = (
        UniqueConstraint(
            "workspace_id",
            "dataset_id",
            name="uq_evaluation_datasets_workspace_dataset",
        ),
        UniqueConstraint(
            "workspace_id",
            "evaluation_type",
            "dataset_name",
            "dataset_version",
            "content_sha256",
            name="uq_evaluation_datasets_identity",
        ),
        CheckConstraint(
            f"evaluation_type IN ({_EVALUATION_TYPES})",
            name="ck_evaluation_datasets_type",
        ),
        CheckConstraint(
            f"status IN ({_DATASET_STATUSES})",
            name="ck_evaluation_datasets_status",
        ),
        CheckConstraint(
            "sample_count > 0",
            name="ck_evaluation_datasets_sample_count",
        ),
        CheckConstraint(
            "char_length(content_sha256) = 64",
            name="ck_evaluation_datasets_content_sha256",
        ),
        Index(
            "ix_evaluation_datasets_type_created",
            "workspace_id",
            "evaluation_type",
            "created_at",
        ),
    )

    dataset_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    dataset_name: Mapped[str] = mapped_column(String(300), nullable=False)
    evaluation_type: Mapped[str] = mapped_column(String(40), nullable=False)
    dataset_version: Mapped[str] = mapped_column(String(100), nullable=False)
    prediction_model_version: Mapped[str] = mapped_column(String(200), nullable=False)
    description: Mapped[str | None] = mapped_column(Text)
    sample_count: Mapped[int] = mapped_column(Integer, nullable=False)
    status: Mapped[str] = mapped_column(
        String(20),
        nullable=False,
        default=EvaluationDatasetStatus.READY.value,
        server_default=text("'ready'"),
    )
    content_sha256: Mapped[str] = mapped_column(String(64), nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )

    cases: Mapped[list[EvaluationCase]] = relationship(
        back_populates="dataset",
        cascade="all, delete-orphan",
        order_by="EvaluationCase.external_case_id.asc()",
    )
    runs: Mapped[list[EvaluationRun]] = relationship(back_populates="dataset")


class EvaluationCase(WorkspaceScoped, Base):
    __tablename__ = "evaluation_cases"
    __table_args__ = (
        UniqueConstraint(
            "workspace_id",
            "case_id",
            name="uq_evaluation_cases_workspace_case",
        ),
        UniqueConstraint(
            "workspace_id",
            "dataset_id",
            "external_case_id",
            name="uq_evaluation_cases_dataset_external",
        ),
        ForeignKeyConstraint(
            ["workspace_id", "dataset_id"],
            [
                "evaluation_datasets.workspace_id",
                "evaluation_datasets.dataset_id",
            ],
            name="fk_evaluation_cases_workspace_dataset",
            ondelete="CASCADE",
        ),
        Index(
            "ix_evaluation_cases_dataset",
            "workspace_id",
            "dataset_id",
            "external_case_id",
        ),
    )

    case_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    dataset_id: Mapped[str] = mapped_column(String(64), nullable=False)
    external_case_id: Mapped[str] = mapped_column(String(100), nullable=False)
    input_summary: Mapped[str] = mapped_column(String(1000), nullable=False)
    expected: Mapped[dict] = mapped_column(JSONB, nullable=False)
    actual: Mapped[dict] = mapped_column(JSONB, nullable=False)
    case_metadata: Mapped[dict] = mapped_column(
        "metadata",
        JSONB,
        nullable=False,
        default=dict,
        server_default=text("'{}'::jsonb"),
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )

    dataset: Mapped[EvaluationDataset] = relationship(back_populates="cases")


class EvaluationRun(WorkspaceScoped, Base):
    __tablename__ = "evaluation_runs"
    __table_args__ = (
        UniqueConstraint(
            "workspace_id",
            "run_id",
            name="uq_evaluation_runs_workspace_run",
        ),
        ForeignKeyConstraint(
            ["workspace_id", "dataset_id"],
            [
                "evaluation_datasets.workspace_id",
                "evaluation_datasets.dataset_id",
            ],
            name="fk_evaluation_runs_workspace_dataset",
            ondelete="RESTRICT",
        ),
        CheckConstraint(
            f"evaluation_type IN ({_EVALUATION_TYPES})",
            name="ck_evaluation_runs_type",
        ),
        CheckConstraint(
            f"status IN ({_RUN_STATUSES})",
            name="ck_evaluation_runs_status",
        ),
        CheckConstraint(
            "sample_count >= 0",
            name="ck_evaluation_runs_sample_count",
        ),
        Index(
            "ix_evaluation_runs_type_finished",
            "workspace_id",
            "evaluation_type",
            "finished_at",
            "created_at",
        ),
        Index(
            "ix_evaluation_runs_dataset_created",
            "workspace_id",
            "dataset_id",
            "created_at",
        ),
    )

    run_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    dataset_id: Mapped[str] = mapped_column(String(64), nullable=False)
    evaluation_type: Mapped[str] = mapped_column(String(40), nullable=False)
    model_version: Mapped[str] = mapped_column(String(200), nullable=False)
    status: Mapped[str] = mapped_column(
        String(20),
        nullable=False,
        default=EvaluationRunStatus.PENDING.value,
        server_default=text("'pending'"),
    )
    metrics: Mapped[dict[str, float]] = mapped_column(
        JSONB,
        nullable=False,
        default=dict,
        server_default=text("'{}'::jsonb"),
    )
    thresholds: Mapped[dict[str, float]] = mapped_column(
        JSONB,
        nullable=False,
        default=dict,
        server_default=text("'{}'::jsonb"),
    )
    primary_metric: Mapped[str] = mapped_column(String(100), nullable=False)
    metric_policy_version: Mapped[str] = mapped_column(String(100), nullable=False)
    sample_count: Mapped[int] = mapped_column(
        Integer, nullable=False, default=0, server_default=text("0")
    )
    passed: Mapped[bool | None] = mapped_column(Boolean)
    notes: Mapped[str | None] = mapped_column(Text)
    error_message: Mapped[str | None] = mapped_column(Text)
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )

    dataset: Mapped[EvaluationDataset] = relationship(back_populates="runs")
    failures: Mapped[list[EvaluationFailure]] = relationship(
        back_populates="run",
        cascade="all, delete-orphan",
        order_by="EvaluationFailure.created_at.asc()",
    )


class EvaluationFailure(WorkspaceScoped, Base):
    __tablename__ = "evaluation_failures"
    __table_args__ = (
        UniqueConstraint(
            "workspace_id",
            "failure_id",
            name="uq_evaluation_failures_workspace_failure",
        ),
        ForeignKeyConstraint(
            ["workspace_id", "run_id"],
            ["evaluation_runs.workspace_id", "evaluation_runs.run_id"],
            name="fk_evaluation_failures_workspace_run",
            ondelete="CASCADE",
        ),
        ForeignKeyConstraint(
            ["workspace_id", "case_id"],
            ["evaluation_cases.workspace_id", "evaluation_cases.case_id"],
            name="fk_evaluation_failures_workspace_case",
            ondelete="RESTRICT",
        ),
        Index(
            "ix_evaluation_failures_run_created",
            "workspace_id",
            "run_id",
            "created_at",
        ),
    )

    failure_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    run_id: Mapped[str] = mapped_column(String(64), nullable=False)
    case_id: Mapped[str] = mapped_column(String(64), nullable=False)
    input_summary: Mapped[str] = mapped_column(String(1000), nullable=False)
    expected: Mapped[dict] = mapped_column(JSONB, nullable=False)
    actual: Mapped[dict] = mapped_column(JSONB, nullable=False)
    error_type: Mapped[str] = mapped_column(String(100), nullable=False)
    note: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )

    run: Mapped[EvaluationRun] = relationship(back_populates="failures")


__all__ = [
    "EvaluationCase",
    "EvaluationDataset",
    "EvaluationDatasetStatus",
    "EvaluationFailure",
    "EvaluationRun",
    "EvaluationRunStatus",
    "EvaluationType",
]
