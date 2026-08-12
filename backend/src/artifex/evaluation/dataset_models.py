from __future__ import annotations

from datetime import datetime
from enum import StrEnum
from typing import Any

from pydantic import BaseModel, ConfigDict, Field


class _StrictModel(BaseModel):
    model_config = ConfigDict(extra="forbid")


class DatasetType(StrEnum):
    UNCLASSIFIED = "unclassified"
    GOLD_CANDIDATE = "gold_candidate"
    SILVER_A = "silver_a"
    SILVER_B = "silver_b"
    SILVER_C = "silver_c"
    DEV_CANDIDATE = "dev_candidate"
    TEST_CANDIDATE = "test_candidate"
    GOLD = "gold"
    DEV = "dev"
    TEST = "test"
    REJECTED = "rejected"


class DatasetReviewStatus(StrEnum):
    UNREVIEWED = "unreviewed"
    APPROVED = "approved"
    MODIFIED = "modified"
    UNCERTAIN = "uncertain"
    REJECTED = "rejected"


class DatasetExtractionStatus(StrEnum):
    PENDING = "pending"
    SUCCEEDED = "succeeded"
    FAILED = "failed"
    VALIDATION_FAILED = "validation_failed"


class HardCaseReason(StrEnum):
    RAW_JD_EMPTY = "raw_jd_empty"
    EXTRACTION_FAILED = "extraction_failed"
    VALIDATION_FAILED = "validation_failed"
    MISSING_ANNOTATION = "missing_annotation"
    SCHEMA_INVALID = "schema_invalid"
    EVIDENCE_NOT_FOUND = "evidence_not_found"
    CONTEXT_INVALID = "context_invalid"
    LOW_QUALITY_SCORE = "low_quality_score"
    LOW_OVERALL_CONFIDENCE = "low_overall_confidence"
    LOW_REPEAT_CONSISTENCY = "low_repeat_consistency"
    EXTRACTOR_WARNINGS_PRESENT = "extractor_warnings_present"
    SKILL_COUNT_ABNORMALLY_HIGH = "skill_count_abnormally_high"
    VERY_LONG_JOB_POSTING = "very_long_job_posting"
    LONG_JOB_POSTING = "long_job_posting"
    MANY_SKILLS = "many_skills"
    MANY_RESPONSIBILITIES = "many_responsibilities"
    MIXED_QUALITY_DUPLICATE_CLUSTER = "mixed_quality_duplicate_cluster"
    UNKNOWN_QUALITY_ISSUE = "unknown_quality_issue"


class HardCaseLevel(StrEnum):
    LOW = "low"
    MEDIUM = "medium"
    HIGH = "high"


class HardCaseAction(StrEnum):
    AUTO_FIX = "auto_fix"
    RETRY_LLM = "retry_llm"
    HUMAN_REVIEW = "human_review"
    REJECT = "reject"
    DEFER = "defer"


class ValidationReport(_StrictModel):
    schema_valid: bool = False
    schema_errors: list[str] = Field(default_factory=list)
    evidence_valid: bool = False
    evidence_count: int = 0
    matched_count: int = 0
    unmatched_count: int = 0
    invalid_paths: list[str] = Field(default_factory=list)
    business_warnings: list[str] = Field(default_factory=list)


class QualityReport(_StrictModel):
    score: float = Field(default=0, ge=0, le=1)
    difficulty: str = "unknown"
    risk_reasons: list[str] = Field(default_factory=list)


class ReviewRecord(_StrictModel):
    review_status: DatasetReviewStatus = DatasetReviewStatus.UNREVIEWED
    reviewer: str | None = None
    reviewed_at: datetime | None = None
    review_notes: str | None = None
    reviewed_annotation: dict[str, Any] | None = None
    annotation_diff: dict[str, Any] | None = None


class DatasetRecord(_StrictModel):
    record_id: str
    raw_job_id: str
    source: str | None = None
    external_id: str | None = None
    title: str
    company: str | None = None
    location: str | None = None
    industry: str | None = None
    raw_text: str
    cleaning_result: dict[str, Any]
    content_hash: str
    field_catalog: list[dict[str, str | None]] = Field(default_factory=list)

    extraction_run_id: str | None = None
    schema_version: str | None = None
    prompt_version: str | None = None
    model_name: str | None = None
    model_provider: str | None = None
    extractor_version: str | None = None
    extraction_fingerprint: str | None = None
    extracted_at: datetime | None = None
    latency_ms: int | None = None
    input_tokens: int | None = None
    output_tokens: int | None = None
    cache_read_tokens: int | None = None
    cache_write_tokens: int | None = None
    prompt_cache_hit_tokens: int | None = None
    prompt_cache_miss_tokens: int | None = None
    usage_details: dict[str, int] = Field(default_factory=dict)
    reused_history: bool = False

    extraction_status: DatasetExtractionStatus = DatasetExtractionStatus.PENDING
    attempts: int = 0
    error_type: str | None = None
    error_message: str | None = None
    raw_model_output: dict[str, Any] | None = None
    annotation: dict[str, Any] | None = None
    field_relabel_version: str | None = None
    field_relabel_model_name: str | None = None
    field_relabel_model_provider: str | None = None
    field_relabel_at: datetime | None = None
    field_relabel_latency_ms: int | None = None
    field_relabel_input_tokens: int | None = None
    field_relabel_output_tokens: int | None = None
    field_relabel_cache_read_tokens: int | None = None
    field_relabel_cache_write_tokens: int | None = None
    field_relabel_usage_details: dict[str, int] = Field(default_factory=dict)
    consistency_runs: list[dict[str, Any]] = Field(default_factory=list)
    consistency_score: float | None = Field(default=None, ge=0, le=1)
    consistency_warnings: list[str] = Field(default_factory=list)

    validation: ValidationReport = Field(default_factory=ValidationReport)
    quality: QualityReport = Field(default_factory=QualityReport)
    near_duplicate_cluster: str | None = None
    dataset_type: DatasetType = DatasetType.UNCLASSIFIED
    hard_case_reasons: list[HardCaseReason] = Field(default_factory=list)
    hard_case_level: HardCaseLevel | None = None
    recommended_action: HardCaseAction | None = None
    assigned_reviewer: str | None = None
    secondary_reviewer: str | None = None
    review_batch: str | None = None
    review: ReviewRecord = Field(default_factory=ReviewRecord)


class ReviewSubmission(_StrictModel):
    record_id: str
    review_status: DatasetReviewStatus
    reviewer: str | None = None
    reviewed_at: datetime | None = None
    review_notes: str | None = None
    reviewed_annotation: dict[str, Any] | None = None


__all__ = [
    "DatasetRecord",
    "DatasetExtractionStatus",
    "DatasetReviewStatus",
    "DatasetType",
    "HardCaseAction",
    "HardCaseLevel",
    "HardCaseReason",
    "QualityReport",
    "ReviewRecord",
    "ReviewSubmission",
    "ValidationReport",
]
