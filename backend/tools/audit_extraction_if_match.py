"""Verify extraction If-Match parsing rejects malformed entity tags."""

from _audit_regressions import run_regression_audit


CHECKS = (
    "tests/unit/test_extraction_api.py::test_parse_if_match_accepts_complete_revision_tags",
    "tests/unit/test_extraction_api.py::test_parse_if_match_rejects_malformed_or_ambiguous_tags",
    "tests/unit/test_extraction_api.py::test_static_if_match_pattern_rejects_unbalanced_tags",
)


if __name__ == "__main__":
    raise SystemExit(run_regression_audit("extraction_if_match", CHECKS))
