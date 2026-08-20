"""Verify unarchiving a cancelled Resume requeues its parse lifecycle."""

from _audit_regressions import run_regression_audit


CHECKS = (
    "tests/unit/test_resumes.py::test_resume_unarchive_requeues_cancelled_parse_run",
    "tests/unit/test_resumes.py::test_resume_archive_completes_cancelled_parse_run",
    "tests/unit/test_resumes.py::test_resume_delete_locks_active_record_before_removing_file",
)


if __name__ == "__main__":
    raise SystemExit(run_regression_audit("resume_unarchive_requeue", CHECKS))
