"""Verify the reserved default Workspace cannot be soft-deleted."""

from _audit_regressions import run_regression_audit


CHECKS = (
    "tests/unit/test_identity.py::test_default_workspace_cannot_be_deleted",
)


if __name__ == "__main__":
    raise SystemExit(run_regression_audit("default_workspace_protection", CHECKS))
