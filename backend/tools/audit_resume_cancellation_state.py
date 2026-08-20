"""Verify archive-triggered resume cancellation persists a complete terminal state."""

from _audit_regressions import run_regression_audit


CHECKS = (
    "tests/unit/test_resumes.py::test_resume_archive_completes_cancelled_parse_run",
    "tests/unit/test_resumes.py::test_resume_claim_ownership_rejects_missing_or_stale_runs",
)


if __name__ == "__main__":
    raise SystemExit(run_regression_audit("resume_cancellation_state", CHECKS))
