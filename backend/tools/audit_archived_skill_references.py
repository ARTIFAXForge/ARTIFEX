"""Verify new job versions cannot reference archived catalog skills."""

from _audit_regressions import run_regression_audit


CHECKS = (
    "tests/unit/test_job_service.py::test_service_create_rejects_archived_skill_before_writing",
    "tests/unit/test_job_service.py::test_repository_reference_checks_short_circuit_and_query_active_ids",
    "tests/unit/test_extraction_revisions.py::test_relational_projection_rejects_archived_catalog_skill",
)


if __name__ == "__main__":
    raise SystemExit(run_regression_audit("archived_skill_references", CHECKS))
