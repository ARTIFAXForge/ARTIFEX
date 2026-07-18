"""Versioned prompt templates used by ARTIFEX LLM workflows."""

from artifex.llm.prompts.job_posting_extraction import (
    JOB_POSTING_EXTRACTION_INSTRUCTIONS,
    JOB_POSTING_EXTRACTION_PROMPT_VERSION,
    render_job_posting_extraction_prompt,
)

__all__ = [
    "JOB_POSTING_EXTRACTION_INSTRUCTIONS",
    "JOB_POSTING_EXTRACTION_PROMPT_VERSION",
    "render_job_posting_extraction_prompt",
]
