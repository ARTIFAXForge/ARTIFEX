"""Verify extraction validation fails before any relational writes occur."""

from _audit_regressions import run_regression_audit


CHECKS = (
    "tests/unit/test_extraction_revisions.py::test_relational_projection_rejects_archived_catalog_skill",
    "tests/unit/test_extraction_revisions.py::test_relational_projection_rejects_archived_occupation_field",
    "tests/unit/test_extraction_revisions.py::test_revision_rejects_unknown_job_version_before_writing",
)


if __name__ == "__main__":
    raise SystemExit(run_regression_audit("extraction_validation_atomicity", CHECKS))
