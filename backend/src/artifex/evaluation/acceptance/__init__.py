"""XH-202621 acceptance pipeline: production inference runner plus frozen scoring.

``runner`` drives the production extractors over the frozen acceptance inputs and
writes resumable prediction files; ``scoring`` grades one phase of such a run
against the frozen expectations.  ``service`` and ``worker`` expose the pair as
workspace-scoped evaluation runs behind the API.
"""

from artifex.evaluation.acceptance.runner import (
    DEFAULT_DATASET_DIR,
    DEFAULT_FIELD_CATALOG,
    PHASES,
    AcceptanceModelNotAllowedError,
    AcceptancePhaseProgress,
    AcceptanceRunOptions,
    ProgressCallback,
    read_matching_resume_case_ids,
    resolve_acceptance_profile,
    run_acceptance,
)
from artifex.evaluation.acceptance.scoring import (
    PHASE_METRICS,
    AcceptancePhaseScore,
    score_acceptance_phase,
)


__all__ = [
    "DEFAULT_DATASET_DIR",
    "DEFAULT_FIELD_CATALOG",
    "PHASES",
    "PHASE_METRICS",
    "AcceptanceModelNotAllowedError",
    "AcceptancePhaseProgress",
    "AcceptancePhaseScore",
    "AcceptanceRunOptions",
    "ProgressCallback",
    "read_matching_resume_case_ids",
    "resolve_acceptance_profile",
    "run_acceptance",
    "score_acceptance_phase",
]
