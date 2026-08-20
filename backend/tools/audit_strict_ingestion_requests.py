"""Verify ingestion requests reject ignored fields through one strict base."""

from _audit_regressions import run_regression_audit


CHECKS = (
    "tests/unit/test_data_sources.py::test_create_data_source_request_rejects_unknown_fields",
    "tests/unit/test_imports.py::test_import_requests_reject_unknown_fields",
    "tests/unit/test_contracts.py::test_ingestion_request_schemas_forbid_unknown_fields",
    "tests/unit/test_contracts.py::test_strict_request_model_has_one_backend_definition",
)


if __name__ == "__main__":
    raise SystemExit(run_regression_audit("strict_ingestion_requests", CHECKS))
