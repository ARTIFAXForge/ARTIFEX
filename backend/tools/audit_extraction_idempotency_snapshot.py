"""Verify extraction idempotency replays the original response snapshot."""

from _audit_regressions import run_regression_audit


CHECKS = (
    "tests/unit/test_extraction_revisions.py::test_idempotency_replay_returns_original_job_version_snapshot",
    "tests/unit/test_extraction_revisions.py::test_idempotency_record_persists_job_version_snapshot",
)


if __name__ == "__main__":
    raise SystemExit(run_regression_audit("extraction_idempotency_snapshot", CHECKS))
