"""Verify shared Agent authorization helpers preserve every former call site."""

from __future__ import annotations

import ast
import json
from pathlib import Path

from _audit_regressions import run_regression_audit


BACKEND_ROOT = Path(__file__).resolve().parents[1]
SOURCE_ROOT = BACKEND_ROOT / "src" / "artifex"
CHECKS = (
    "tests/unit/test_agent_authorization.py",
    "tests/unit/test_matching_service.py",
    "tests/unit/test_recommendation_service.py",
    "tests/unit/test_job_service.py",
)
REMOVED_PRIVATE_HELPERS = {
    "_permissions_for_role",
    "_positive_timestamp_revision",
}
REMOVED_JOB_SKILL_SCHEMAS = {
    "CreateSkillRequest",
    "SkillDetail",
    "SkillListResponse",
    "SkillPage",
    "SkillSummary",
}


def verify_duplicate_definitions_are_absent() -> None:
    private_hits: list[str] = []
    for path in (SOURCE_ROOT / "agent").rglob("*.py"):
        tree = ast.parse(path.read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and (
                node.name in REMOVED_PRIVATE_HELPERS
            ):
                private_hits.append(f"{path.relative_to(BACKEND_ROOT)}:{node.lineno}")
    if private_hits:
        raise AssertionError("duplicate Agent helpers remain: " + ", ".join(private_hits))

    job_schema_path = SOURCE_ROOT / "api" / "schemas" / "job.py"
    job_schema = ast.parse(job_schema_path.read_text(encoding="utf-8"))
    stale_classes = {
        node.name
        for node in job_schema.body
        if isinstance(node, ast.ClassDef) and node.name in REMOVED_JOB_SKILL_SCHEMAS
    }
    if stale_classes:
        raise AssertionError(
            "job schema still duplicates skill schemas: "
            + ", ".join(sorted(stale_classes))
        )
    print(json.dumps({
        "duplicate_private_helpers": 0,
        "stale_job_skill_schemas": 0,
    }, indent=2, sort_keys=True))


if __name__ == "__main__":
    verify_duplicate_definitions_are_absent()
    raise SystemExit(run_regression_audit("duplicate_implementations", CHECKS))
