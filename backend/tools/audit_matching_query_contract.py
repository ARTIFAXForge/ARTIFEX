"""Verify matching query routes, responses, examples, and static contract agree."""

from _audit_regressions import run_regression_audit


CHECKS = (
    "tests/unit/test_contracts.py::test_static_openapi_covers_runtime_matching_operations_and_responses",
    "tests/unit/test_contracts.py::test_matching_examples_match_runtime_response_models",
)


if __name__ == "__main__":
    raise SystemExit(run_regression_audit("matching_query_contract", CHECKS))
