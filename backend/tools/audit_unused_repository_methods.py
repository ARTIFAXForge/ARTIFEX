"""Verify superseded repository entry points do not remain in the backend."""

from __future__ import annotations

import ast
import json
from pathlib import Path


BACKEND_ROOT = Path(__file__).resolve().parents[1]
TARGETS = {
    Path("src/artifex/storage/postgres/resumes.py"): {
        "get_skill_by_normalized_name",
        "resolve_skill",
    },
    Path("src/artifex/storage/postgres/matching.py"): {
        "get_recommendations_by_match_id",
        "get_learning_path_by_match_id",
    },
    Path("src/artifex/storage/postgres/raw_job_postings.py"): {
        "update_processing_status",
    },
}


def _definitions() -> list[str]:
    hits: list[str] = []
    for relative_path, names in TARGETS.items():
        path = BACKEND_ROOT / relative_path
        tree = ast.parse(path.read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and (
                node.name in names
            ):
                hits.append(f"{relative_path}:{node.lineno}:{node.name}")
    return hits


def _call_sites() -> list[str]:
    names = set().union(*TARGETS.values())
    hits: list[str] = []
    for root_name in ("src", "tests", "tools"):
        for path in (BACKEND_ROOT / root_name).rglob("*.py"):
            if path == Path(__file__):
                continue
            tree = ast.parse(path.read_text(encoding="utf-8"))
            for node in ast.walk(tree):
                if (
                    isinstance(node, ast.Call)
                    and isinstance(node.func, ast.Attribute)
                    and node.func.attr in names
                ):
                    relative_path = path.relative_to(BACKEND_ROOT)
                    hits.append(f"{relative_path}:{node.lineno}:{node.func.attr}")
    return hits


if __name__ == "__main__":
    definitions = _definitions()
    call_sites = _call_sites()
    result = {
        "audit": "unused_repository_methods",
        "definitions": definitions,
        "call_sites": call_sites,
        "passed": not definitions and not call_sites,
    }
    print(json.dumps(result, ensure_ascii=False, indent=2, sort_keys=True))
    raise SystemExit(0 if result["passed"] else 1)
