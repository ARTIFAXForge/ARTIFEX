"""Verify matching validates referenced rows before writes and returns job titles."""

from _audit_regressions import run_regression_audit


CHECKS = (
    "tests/unit/test_matching_service.py::test_create_match_rejects_missing_job_before_persisting",
    "tests/unit/test_matching_service.py::test_create_match_rejects_missing_resume_before_persisting",
    "tests/unit/test_matching_service.py::test_list_matches_uses_job_version_name_as_title",
)


if __name__ == "__main__":
    raise SystemExit(run_regression_audit("matching_references", CHECKS))
