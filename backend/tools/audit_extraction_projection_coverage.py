"""Verify extraction revision and relational projection success paths are covered."""

from _audit_regressions import run_regression_audit


CHECKS = (
    "tests/unit/test_extraction_revisions.py::test_relational_projection_persists_complete_job_version_snapshot",
    "tests/unit/test_extraction_revisions.py::test_relational_projection_creates_missing_ai_skill",
    "tests/unit/test_extraction_revisions.py::test_relational_projection_rejects_missing_human_skill_before_writing",
    "tests/unit/test_extraction_revisions.py::test_create_human_revision_persists_revision_projection_and_side_effects",
)


if __name__ == "__main__":
    raise SystemExit(run_regression_audit("extraction_projection_coverage", CHECKS))
