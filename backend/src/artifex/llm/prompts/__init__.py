"""Versioned prompt templates used by ARTIFEX LLM workflows."""

from artifex.llm.prompts.job_posting_extraction import (
    JOB_POSTING_EXTRACTION_INSTRUCTIONS,
    JOB_POSTING_EXTRACTION_PROMPT_VERSION,
    render_job_posting_extraction_prompt,
)
from artifex.llm.prompts.job_quality_evaluation import (
    JOB_QUALITY_EVALUATION_INSTRUCTIONS,
    JOB_QUALITY_EVALUATION_PROMPT_VERSION,
    render_job_quality_evaluation_prompt,
)
from artifex.llm.prompts.skill_pair_review import (
    SKILL_PAIR_REVIEW_INSTRUCTIONS,
    SKILL_PAIR_REVIEW_PROMPT_VERSION,
    render_skill_pair_review_prompt,
)
from artifex.llm.prompts.resume_extraction import (
    RESUME_EXTRACTION_INSTRUCTIONS,
    RESUME_EXTRACTION_PROMPT_VERSION,
    render_resume_extraction_prompt,
)

__all__ = [
    "JOB_POSTING_EXTRACTION_INSTRUCTIONS",
    "JOB_POSTING_EXTRACTION_PROMPT_VERSION",
    "render_job_posting_extraction_prompt",
    "JOB_QUALITY_EVALUATION_INSTRUCTIONS",
    "JOB_QUALITY_EVALUATION_PROMPT_VERSION",
    "render_job_quality_evaluation_prompt",
    "SKILL_PAIR_REVIEW_INSTRUCTIONS",
    "SKILL_PAIR_REVIEW_PROMPT_VERSION",
    "render_skill_pair_review_prompt",
    "RESUME_EXTRACTION_INSTRUCTIONS",
    "RESUME_EXTRACTION_PROMPT_VERSION",
    "render_resume_extraction_prompt",
]
