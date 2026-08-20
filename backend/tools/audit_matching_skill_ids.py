"""Verify manual matching skill IDs are active catalog references."""

from _audit_regressions import run_regression_audit


CHECKS = (
    "tests/unit/test_matching_service.py::test_create_match_rejects_unknown_or_archived_manual_skill_id_before_persisting",
    "tests/unit/test_matching_service.py::test_create_match_batches_extra_skill_name_lookup",
)


if __name__ == "__main__":
    raise SystemExit(run_regression_audit("matching_skill_ids", CHECKS))
