"""Verify handled backend errors are documented consistently in OpenAPI."""

from _audit_regressions import run_regression_audit


CHECKS = (
    "tests/unit/test_contracts.py::test_runtime_and_static_domain_response_statuses_match",
    "tests/unit/test_contracts.py::test_handled_domain_errors_are_declared_in_both_openapi_documents",
)


if __name__ == "__main__":
    raise SystemExit(run_regression_audit("openapi_error_responses", CHECKS))
