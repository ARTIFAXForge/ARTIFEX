"""Verify owner bootstrap shares the account-creation email lock."""

from _audit_regressions import run_regression_audit


CHECKS = (
    "tests/unit/test_identity.py::test_complete_bootstrap_locks_email_before_account_lookup",
)


if __name__ == "__main__":
    raise SystemExit(run_regression_audit("bootstrap_email_lock", CHECKS))
