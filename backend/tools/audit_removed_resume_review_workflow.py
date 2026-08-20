"""Verify the removed resume-skill review workflow has no dead write path."""

from __future__ import annotations

import ast
import json
from pathlib import Path


BACKEND_ROOT = Path(__file__).resolve().parents[1]
SOURCE_ROOT = BACKEND_ROOT / "src" / "artifex"
REMOVED_REPOSITORY_METHODS = {
    "add_skill",
    "add_skill_aliases",
    "count_candidate_occurrences",
    "get_review_candidate_for_update",
    "list_candidate_evidence",
    "list_review_candidates",
    "reject_review_candidate_occurrences",
    "resolve_review_candidate_occurrences",
    "upsert_review_candidate",
}


def _class_methods(path: Path, class_name: str) -> set[str]:
    tree = ast.parse(path.read_text(encoding="utf-8"))
    for node in tree.body:
        if isinstance(node, ast.ClassDef) and node.name == class_name:
            return {
                child.name
                for child in node.body
                if isinstance(child, (ast.FunctionDef, ast.AsyncFunctionDef))
            }
    raise AssertionError(f"class {class_name} not found in {path}")


def main() -> int:
    legacy_service = SOURCE_ROOT / "ontology" / "resume_skill_review.py"
    if legacy_service.exists():
        raise AssertionError("removed resume-skill review service still exists")

    repository_methods = _class_methods(
        SOURCE_ROOT / "storage" / "postgres" / "resumes.py",
        "ResumeRepository",
    )
    stale_repository_methods = sorted(
        REMOVED_REPOSITORY_METHODS.intersection(repository_methods)
    )
    if stale_repository_methods:
        raise AssertionError(
            "removed resume-skill review repository methods remain: "
            + ", ".join(stale_repository_methods)
        )

    audit_methods = _class_methods(
        SOURCE_ROOT / "storage" / "postgres" / "audit.py",
        "AuditLogRepository",
    )
    if "record_resume_skill_candidate_review" in audit_methods:
        raise AssertionError("removed resume-skill review audit writer remains")

    print(json.dumps({
        "legacy_service_modules": 0,
        "legacy_repository_methods": 0,
        "legacy_audit_writers": 0,
    }, indent=2, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
