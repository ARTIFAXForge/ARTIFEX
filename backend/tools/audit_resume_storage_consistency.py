"""Verify failed resume metadata writes cannot leave orphaned files."""

from _audit_regressions import run_regression_audit


CHECKS = (
    "tests/unit/test_resumes.py::test_service_removes_saved_resume_when_database_write_fails",
    "tests/unit/test_resumes.py::test_service_accepts_valid_text_resume_and_creates_pending_run",
)


if __name__ == "__main__":
    raise SystemExit(run_regression_audit("resume_storage_consistency", CHECKS))
