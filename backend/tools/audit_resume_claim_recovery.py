"""Verify Resume workers can reclaim every expired or missing lease."""

from _audit_regressions import run_regression_audit


CHECKS = (
    "tests/unit/test_resumes.py::test_resume_claim_query_recovers_missing_or_expired_lease",
)


if __name__ == "__main__":
    raise SystemExit(run_regression_audit("resume_claim_recovery", CHECKS))
