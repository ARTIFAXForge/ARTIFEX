"""Verify matching only consumes active resumes with successful parsing."""

from _audit_regressions import run_regression_audit


CHECKS = (
    "tests/unit/test_matching_service.py::test_create_match_rejects_resume_without_succeeded_parse",
    "tests/unit/test_matching_service.py::test_create_match_rejects_archived_resume_before_persisting",
)


if __name__ == "__main__":
    raise SystemExit(run_regression_audit("matching_resume_readiness", CHECKS))
