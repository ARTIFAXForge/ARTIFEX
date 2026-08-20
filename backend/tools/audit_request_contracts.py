"""Verify strict field requests and runtime/static operation identifiers."""

from _audit_regressions import run_regression_audit


CHECKS = (
    "tests/unit/test_fields.py::test_field_mutation_requests_reject_unknown_keys",
    "tests/unit/test_contracts.py::test_runtime_operation_ids_match_static_contract",
)


if __name__ == "__main__":
    raise SystemExit(run_regression_audit("request_contracts", CHECKS))
