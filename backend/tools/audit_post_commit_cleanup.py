"""Verify external cleanup runs only after the request transaction commits."""

from _audit_regressions import run_regression_audit


CHECKS = (
    "tests/unit/test_post_commit.py",
    "tests/unit/test_identity.py::test_bootstrap_credentials_are_deleted_only_after_database_commit",
    "tests/unit/test_resumes.py::test_resume_delete_locks_active_record_before_removing_file",
)


if __name__ == "__main__":
    raise SystemExit(run_regression_audit("post_commit_cleanup", CHECKS))
