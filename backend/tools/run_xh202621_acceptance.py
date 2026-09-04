"""Run the XH-202621 acceptance inputs through production extractors.

Thin CLI shell.  The runner itself lives in
:mod:`artifex.evaluation.acceptance.runner` so the evaluation worker can drive
the same code in-process; this file keeps the historical command line and the
names other tools and tests import from here.
"""

from __future__ import annotations

import sys

from artifex.evaluation.acceptance.runner import (
    DEFAULT_FIELD_CATALOG,
    PHASES,
    RAW_DIR_NAME,
    REPOSITORY_ROOT,
    STATE_DIR_NAME,
    AcceptanceRunOptions,
    CategoryMapper,
    PhaseStateWriter,
    TaxonomyProjector,
    _MATCH_LEVEL_BY_COUNT,
    _MATCH_SCORE_BY_COUNT,
    _adapt_job_prediction,
    _adapt_resume_prediction,
    _apply_extra_skill_aliases,
    _configure_utf8_stdout,
    _matching_prediction,
    _parser,
    _positive_resume_skills,
    _prepare_job_input,
    _prepare_resume_input,
    _read_jsonl,
    _sanitized_profile,
    main,
    options_from_namespace,
    run,
    run_acceptance,
)


__all__ = [
    "DEFAULT_FIELD_CATALOG",
    "PHASES",
    "RAW_DIR_NAME",
    "REPOSITORY_ROOT",
    "STATE_DIR_NAME",
    "AcceptanceRunOptions",
    "CategoryMapper",
    "PhaseStateWriter",
    "TaxonomyProjector",
    "_MATCH_LEVEL_BY_COUNT",
    "_MATCH_SCORE_BY_COUNT",
    "_adapt_job_prediction",
    "_adapt_resume_prediction",
    "_apply_extra_skill_aliases",
    "_configure_utf8_stdout",
    "_matching_prediction",
    "_parser",
    "_positive_resume_skills",
    "_prepare_job_input",
    "_prepare_resume_input",
    "_read_jsonl",
    "_sanitized_profile",
    "main",
    "options_from_namespace",
    "run",
    "run_acceptance",
    "sys",
]


if __name__ == "__main__":
    raise SystemExit(main())
