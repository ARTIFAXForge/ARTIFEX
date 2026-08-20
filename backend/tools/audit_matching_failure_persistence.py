"""Verify failed matching calculations survive request exception rollback."""

from _audit_regressions import run_regression_audit


CHECKS = (
    "tests/unit/test_matching_service.py::test_create_match_commits_failed_record_before_reraising",
    "tests/unit/test_matching_service.py::test_get_match_detail_exposes_persisted_failure_message",
    "tests/unit/test_contracts.py::test_matching_component_schemas_match_runtime_contract",
)


if __name__ == "__main__":
    raise SystemExit(run_regression_audit("matching_failure_persistence", CHECKS))
