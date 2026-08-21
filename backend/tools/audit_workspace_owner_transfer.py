"""Verify Workspace ownership cannot be stranded on a disabled account."""

from _audit_regressions import run_regression_audit


CHECKS = (
    "tests/unit/test_identity.py::test_workspace_ownership_cannot_transfer_to_disabled_user",
    "tests/unit/test_identity.py::test_workspace_ownership_transfer_updates_both_roles_under_locks",
)


if __name__ == "__main__":
    raise SystemExit(run_regression_audit("workspace_owner_transfer", CHECKS))
