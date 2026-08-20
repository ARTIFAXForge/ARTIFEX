"""Verify the reviewer Agent switch survives permission and login serialization."""

from _audit_regressions import run_regression_audit


CHECKS = (
    "tests/unit/test_identity.py::test_reviewer_agent_permission_is_workspace_configurable",
    "tests/unit/test_identity.py::test_current_user_workspace_exposes_reviewer_agent_flag",
    "tests/unit/test_contracts.py::test_current_user_workspace_access_exposes_reviewer_agent_flag",
)


if __name__ == "__main__":
    raise SystemExit(run_regression_audit("reviewer_agent_flag", CHECKS))
