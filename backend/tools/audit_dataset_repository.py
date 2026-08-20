"""Verify offline dataset reads reject invalid limits and exclude duplicates."""

from _audit_regressions import run_regression_audit


CHECKS = ("tests/unit/test_dataset_repository.py",)


if __name__ == "__main__":
    raise SystemExit(run_regression_audit("dataset_repository", CHECKS))
