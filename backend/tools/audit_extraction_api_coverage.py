"""Verify extraction HTTP adapters keep their state and error contracts covered."""

from _audit_regressions import run_regression_audit


CHECKS = (
    "tests/unit/test_extraction_api.py::test_get_current_extraction_returns_etag_and_snapshot",
    "tests/unit/test_extraction_api.py::test_update_extraction_requires_valid_if_match_without_calling_service",
    "tests/unit/test_extraction_api.py::test_update_extraction_forwards_identity_and_returns_etag",
    "tests/unit/test_extraction_api.py::test_update_extraction_maps_domain_errors",
    "tests/unit/test_extraction_api.py::test_restore_extraction_forwards_reason_and_returns_etag",
    "tests/unit/test_extraction_api.py::test_restore_extraction_requires_valid_if_match_without_calling_service",
    "tests/unit/test_extraction_api.py::test_restore_extraction_maps_domain_errors",
    "tests/unit/test_extraction_api.py::test_list_and_get_revision_map_missing_resources",
)


if __name__ == "__main__":
    raise SystemExit(run_regression_audit("extraction_api_coverage", CHECKS))
