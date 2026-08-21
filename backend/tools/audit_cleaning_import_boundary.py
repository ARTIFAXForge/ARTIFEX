"""Verify importing cleaning code does not implicitly load project environment."""

from _audit_regressions import run_regression_audit


CHECKS = (
    "tests/unit/test_package_import.py::test_cleaning_import_does_not_implicitly_load_dotenv",
)


if __name__ == "__main__":
    raise SystemExit(run_regression_audit("cleaning_import_boundary", CHECKS))
