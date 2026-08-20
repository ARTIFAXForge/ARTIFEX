"""Verify backend runtime invariants do not depend on removable assertions."""

from __future__ import annotations

import ast
import json
from pathlib import Path

from _audit_regressions import run_regression_audit


BACKEND_ROOT = Path(__file__).resolve().parents[1]
SOURCE_ROOT = BACKEND_ROOT / "src" / "artifex"
CHECKS = (
    "tests/unit/test_resumes.py::test_resume_claim_ownership_rejects_missing_or_stale_runs",
    "tests/unit/test_resumes.py::test_resume_worker_auto_creates_out_of_catalog_skill",
    "tests/unit/test_neo4j_migrations.py::test_load_neo4j_migrations_requires_up_and_down_pair",
    "tests/unit/test_neo4j_migrations.py::test_checked_in_migrations_cover_constraints_and_field_code_upgrade",
    "tests/unit/test_field_relabel.py::test_field_relabel_persists_final_batch_failure",
)


def verify_production_asserts_are_absent() -> None:
    hits: list[str] = []
    for path in SOURCE_ROOT.rglob("*.py"):
        tree = ast.parse(path.read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            if isinstance(node, ast.Assert):
                hits.append(f"{path.relative_to(BACKEND_ROOT)}:{node.lineno}")
    if hits:
        raise AssertionError(
            "runtime invariants still rely on optimized-away asserts: "
            + ", ".join(hits)
        )
    print(json.dumps({"production_asserts": 0}, indent=2, sort_keys=True))


if __name__ == "__main__":
    verify_production_asserts_are_absent()
    raise SystemExit(run_regression_audit("production_asserts", CHECKS))
