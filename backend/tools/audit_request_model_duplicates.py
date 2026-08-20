"""Verify API request models reuse the shared strict base."""

from _audit_regressions import run_regression_audit


CHECKS = (
    "tests/unit/test_contracts.py::test_api_request_models_share_strict_base",
)


if __name__ == "__main__":
    raise SystemExit(run_regression_audit("request_model_duplicates", CHECKS))
