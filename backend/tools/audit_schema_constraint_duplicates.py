"""Verify common API string constraints are not reimplemented per module."""

from _audit_regressions import run_regression_audit


CHECKS = (
    "tests/unit/test_contracts.py::test_shared_api_string_constraints_have_one_definition",
)


if __name__ == "__main__":
    raise SystemExit(run_regression_audit("schema_constraint_duplicates", CHECKS))
