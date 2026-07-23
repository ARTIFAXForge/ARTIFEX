"""Information extraction components."""

from artifex.extraction.job_posting import (
    EXTRACTOR_VERSION,
    FieldCode,
    PROMPT_VERSION,
    SCHEMA_VERSION,
    ExtractedSkill,
    JobExtractionError,
    JobExtractionOutcome,
    JobExtractionResult,
    JobLevel,
    JobPostingExtractor,
    RequirementType,
    SkillCategory,
    SupportedText,
    build_extraction_fingerprint,
)

__all__ = [
    "EXTRACTOR_VERSION",
    "FieldCode",
    "PROMPT_VERSION",
    "SCHEMA_VERSION",
    "ExtractedSkill",
    "JobExtractionError",
    "JobExtractionOutcome",
    "JobExtractionResult",
    "JobLevel",
    "JobPostingExtractor",
    "RequirementType",
    "SkillCategory",
    "SupportedText",
    "build_extraction_fingerprint",
]
