"""Verify Workspace PATCH requests contain a real non-null change."""

from _audit_regressions import run_regression_audit


CHECKS = (
    "tests/unit/test_identity.py::test_update_workspace_request_requires_non_null_change",
    "tests/unit/test_contracts.py::test_workspace_update_contract_requires_non_null_change",
)


if __name__ == "__main__":
    raise SystemExit(run_regression_audit("workspace_update_request", CHECKS))
