"""Verify manual matching rejects duplicate canonical skill identities."""

from _audit_regressions import run_regression_audit


CHECKS = (
    "tests/unit/test_matching_service.py::test_create_match_rejects_duplicate_canonical_manual_skill_before_persisting",
    "tests/unit/test_matching_service.py::test_create_match_endpoint_maps_duplicate_manual_skill_to_bad_request",
    "tests/unit/test_matching_service.py::test_create_match_resolves_manual_skill_by_normalized_name",
)


if __name__ == "__main__":
    raise SystemExit(run_regression_audit("matching_duplicate_skills", CHECKS))
