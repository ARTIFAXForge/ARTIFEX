"""Versioned prompt templates used by ARTIFEX LLM workflows."""

from artifex.llm.prompts.job_posting_extraction import (
    JOB_POSTING_EXTRACTION_INSTRUCTIONS,
    JOB_POSTING_EXTRACTION_PROMPT_VERSION,
    JOB_POSTING_EXTRACTION_REGENERATION_INSTRUCTIONS,
    render_job_posting_extraction_prompt,
)
from artifex.llm.prompts.job_quality_evaluation import (
    JOB_CONTENT_QUALITY_INSTRUCTIONS,
    JOB_EXTRACTION_QUALITY_INSTRUCTIONS,
    JOB_QUALITY_EVALUATION_PROMPT_VERSION,
    render_job_content_quality_prompt,
    render_job_extraction_quality_prompt,
)
from artifex.llm.prompts.job_status_classification import (
    JOB_STATUS_CLASSIFICATION_INSTRUCTIONS,
    JOB_STATUS_CLASSIFICATION_PROMPT_VERSION,
    render_job_status_classification_prompt,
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
from artifex.llm.prompts.dynamic_knowledge import (
    DYNAMIC_KNOWLEDGE_EXTRACTION_INSTRUCTIONS,
    DYNAMIC_KNOWLEDGE_EXTRACTION_PROMPT_VERSION,
    render_dynamic_knowledge_extraction_prompt,
)
from artifex.llm.prompts.knowledge_discovery import (
    KNOWLEDGE_QUERY_PLANNING_INSTRUCTIONS,
    KNOWLEDGE_TASK_INTERPRETATION_INSTRUCTIONS,
    render_query_planning_prompt,
    render_task_interpretation_prompt,
)

__all__ = [
    "JOB_POSTING_EXTRACTION_INSTRUCTIONS",
    "JOB_POSTING_EXTRACTION_PROMPT_VERSION",
    "JOB_POSTING_EXTRACTION_REGENERATION_INSTRUCTIONS",
    "render_job_posting_extraction_prompt",
    "JOB_CONTENT_QUALITY_INSTRUCTIONS",
    "JOB_EXTRACTION_QUALITY_INSTRUCTIONS",
    "JOB_QUALITY_EVALUATION_PROMPT_VERSION",
    "render_job_content_quality_prompt",
    "render_job_extraction_quality_prompt",
    "JOB_STATUS_CLASSIFICATION_INSTRUCTIONS",
    "JOB_STATUS_CLASSIFICATION_PROMPT_VERSION",
    "render_job_status_classification_prompt",
    "SKILL_PAIR_REVIEW_INSTRUCTIONS",
    "SKILL_PAIR_REVIEW_PROMPT_VERSION",
    "render_skill_pair_review_prompt",
    "RESUME_EXTRACTION_INSTRUCTIONS",
    "RESUME_EXTRACTION_PROMPT_VERSION",
    "render_resume_extraction_prompt",
    "DYNAMIC_KNOWLEDGE_EXTRACTION_INSTRUCTIONS",
    "DYNAMIC_KNOWLEDGE_EXTRACTION_PROMPT_VERSION",
    "render_dynamic_knowledge_extraction_prompt",
    "KNOWLEDGE_QUERY_PLANNING_INSTRUCTIONS",
    "KNOWLEDGE_TASK_INTERPRETATION_INSTRUCTIONS",
    "render_query_planning_prompt",
    "render_task_interpretation_prompt",
]
